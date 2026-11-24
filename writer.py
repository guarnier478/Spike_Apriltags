import ast
import os
import re
import shutil
import tempfile

from parser import parse_config_file


def write_file(filepath, updates):
    """
    Replaces variable assignments in the configuration block with updated values,
    preserving all other lines, comments, and spacing.
    """
    with open(filepath, 'r', encoding='utf-8') as f:
        content = f.read()

    lines = content.splitlines(keepends=True)
    in_config = False
    new_lines = []
    i = 0
    n = len(lines)

    while i < n:
        line_str = lines[i].strip()
        if "CONFIGURAÇÃO DO EXPERIMENTO" in line_str:
            in_config = True
            new_lines.append(lines[i])
            if i + 1 < n and lines[i+1].strip().startswith("# ==="):
                new_lines.append(lines[i+1])
                i += 1
            i += 1
            continue
        if in_config and line_str.startswith("# ==="):
            in_config = False
            new_lines.append(lines[i])
            i += 1
            continue

        if in_config:
            match = re.match(r'^([a-zA-Z_][a-zA-Z0-9_]*)\s*=\s*(.+)$', line_str)
            if match:
                var_name = match.group(1)
                if var_name in updates:
                    indent = re.match(r'^(\s*)', lines[i]).group(1)
                    new_val_str = updates[var_name]
                    new_lines.append(f"{indent}{var_name} = {new_val_str}\n")
                    i += 1
                    continue

        new_lines.append(lines[i])
        i += 1

    return "".join(new_lines)


def convert_value_to_py_str(new_value, original_val_str):
    """Formats values back to appropriate python literal strings."""
    orig = original_val_str.strip()
    if orig.startswith('[') and orig.endswith(']'):
        return f"[{new_value}]"
    elif orig.startswith('"') and orig.endswith('"'):
        return f'"{new_value}"'
    elif orig.startswith("'") and orig.endswith("'"):
        return f"'{new_value}'"
    elif isinstance(new_value, bool):
        return "True" if new_value else "False"
    else:
        return str(new_value)


def save_changes_safely(filepath, updates):
    """
    Compatível com o configurator.py atual.
    Faz backup, escreve o arquivo e restaura em caso de erro.
    """

    backup_path = filepath + ".bak"

    try:
        shutil.copy2(filepath, backup_path)

        new_content = write_file(filepath, updates)

        with open(filepath, "w", encoding="utf-8") as f:
            f.write(new_content)

    except Exception:
        if os.path.exists(backup_path):
            shutil.copy2(backup_path, filepath)
        raise


def validate_synchronization(filepaths):
    """
    Validates that TAG_ALVO in Openmv450.py equals the first value in LISTA_DE_TAGS inside legacy201.py.
    Raises ValueError if they are out of sync or cannot be parsed.
    """
    tag_alvo = None
    lista_de_tags = None

    for filepath in filepaths:
        vars_found = parse_config_file(filepath)
        for v in vars_found:
            if v.name == 'TAG_ALVO':
                try:
                    tag_alvo = ast.literal_eval(v.value_str)
                except Exception:
                    tag_alvo = v.value_str
            elif v.name == 'LISTA_DE_TAGS':
                try:
                    lista_de_tags = ast.literal_eval(v.value_str)
                except Exception:
                    lista_de_tags = v.value_str

    if tag_alvo is None:
        raise ValueError("Validação falhou: variável 'TAG_ALVO' não encontrada nos arquivos.")
    if lista_de_tags is None:
        raise ValueError("Validação falhou: variável 'LISTA_DE_TAGS' não encontrada nos arquivos.")

    if not isinstance(lista_de_tags, list):
        raise ValueError("Validação falhou: variável 'LISTA_DE_TAGS' deve ser uma lista.")
    if not lista_de_tags:
        raise ValueError("Validação falhou: variável 'LISTA_DE_TAGS' não pode estar vazia.")

    first_tag = lista_de_tags[0]
    is_sync = tag_alvo == first_tag

    if not is_sync:
        raise ValueError(
            f"Arquivos dessincronizados.\n"
            f"TAG_ALVO ({tag_alvo}) difere do valor em LISTA_DE_TAGS[0] ({first_tag})."
        )


def prepare_file(filepath, updates):
    """Validate and prepare a replacement without modifying the original."""
    if not os.path.isfile(filepath):
        raise ValueError("Arquivo inexistente: {}".format(filepath))

    prepared = write_file(filepath, updates)
    if not isinstance(prepared, str) or not prepared:
        raise ValueError("Arquivo preparado vazio: {}".format(filepath))

    for required_name in ("TAG_ALVO", "LISTA_DE_TAGS"):
        if required_name in updates:
            pattern = r"(?m)^[ ]*{}[ ]*=[ ]*".format(re.escape(required_name))
            if not re.search(pattern, prepared):
                raise ValueError(
                    "Configuração '{}' não foi preservada em {}".format(
                        required_name, filepath
                    )
                )

    fd, prepared_path = tempfile.mkstemp(
        prefix=".config-", suffix=".py", dir=os.path.dirname(os.path.abspath(filepath))
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(prepared)
    except Exception:
        if os.path.exists(prepared_path):
            os.unlink(prepared_path)
        raise
    return prepared_path


def validate_prepared_files(prepared_paths):
    """Perform the same parser-level validation used for installed files."""
    for prepared_path in prepared_paths:
        vars_found = parse_config_file(prepared_path)
        if not vars_found:
            raise ValueError(
                "Nenhuma configuração válida encontrada em {}".format(prepared_path)
            )

        for variable in vars_found:
            try:
                ast.literal_eval(variable.value_str)
            except (SyntaxError, ValueError):
                raise ValueError(
                    "Valor inválido para '{}' em {}".format(
                        variable.name, prepared_path
                    )
                )


def save_changes_transactionally(file_updates):
    """
    Prepare, validate and replace all firmware files as one transaction.
    Original files are restored if replacement fails.
    """
    prepared = {}
    backups = {}

    try:
        for filepath in file_updates:
            if not os.path.isfile(filepath):
                raise ValueError("Arquivo inexistente: {}".format(filepath))
            prepared[filepath] = prepare_file(filepath, file_updates[filepath])

        validate_prepared_files(list(prepared.values()))

        tag_alvo = None
        lista_de_tags = None

        validation_paths = list(prepared.keys())
        for original_path in list(prepared.keys()):
            base_dir = os.path.dirname(original_path)
            for canonical_name in ("legacy201.py", "Openmv450.py"):
                sibling = os.path.join(base_dir, canonical_name)
                if os.path.isfile(sibling) and sibling not in validation_paths:
                    validation_paths.append(sibling)

        for validation_path in validation_paths:
            for variable in parse_config_file(validation_path):
                if variable.name == 'TAG_ALVO':
                    tag_alvo = ast.literal_eval(variable.value_str)
                elif variable.name == 'LISTA_DE_TAGS':
                    lista_de_tags = ast.literal_eval(variable.value_str)

        for prepared_path in prepared.values():
            for variable in parse_config_file(prepared_path):
                if variable.name == 'TAG_ALVO':
                    tag_alvo = ast.literal_eval(variable.value_str)
                elif variable.name == 'LISTA_DE_TAGS':
                    lista_de_tags = ast.literal_eval(variable.value_str)

        if tag_alvo is not None and lista_de_tags is not None:
            if not isinstance(lista_de_tags, list) or not lista_de_tags:
                raise ValueError(
                    "Validação falhou: LISTA_DE_TAGS deve ser uma lista não vazia."
                )
            if tag_alvo != lista_de_tags[0]:
                raise ValueError(
                    "Arquivos dessincronizados: TAG_ALVO ({}) difere de "
                    "LISTA_DE_TAGS[0] ({}).".format(tag_alvo, lista_de_tags[0])
                )

        for filepath, prepared_path in list(prepared.items()):
            fd, backup_path = tempfile.mkstemp(
                prefix=".backup-", suffix=".py",
                dir=os.path.dirname(os.path.abspath(filepath))
            )
            os.close(fd)
            shutil.copy2(filepath, backup_path)
            backups[filepath] = backup_path

            os.replace(prepared_path, filepath)
            prepared.pop(filepath)

        return

    except Exception:
        for filepath, backup_path in reversed(list(backups.items())):
            if os.path.exists(backup_path):
                shutil.copy2(backup_path, filepath)
        raise
    finally:
        for prepared_path in list(prepared.values()):
            if os.path.exists(prepared_path):
                os.unlink(prepared_path)
        for backup_path in backups.values():
            if os.path.exists(backup_path):
                os.unlink(backup_path)
