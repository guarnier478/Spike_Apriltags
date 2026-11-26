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
    """Validate both SPIKE/OpenMV mission-tag pairs when present."""
    values = {}
    for filepath in filepaths:
        for variable in parse_config_file(filepath):
            if variable.name in (
                "TAG_ALVO", "LISTA_DE_TAGS",
                "TAG_RECENTER", "LISTA_DE_RECENTER",
            ):
                try:
                    values[variable.name] = ast.literal_eval(variable.value_str)
                except (SyntaxError, ValueError) as exc:
                    raise ValueError(
                        "Valor inválido para '{}': {}".format(variable.name, exc)
                    )

    pairs = (
        ("TAG_ALVO", "LISTA_DE_TAGS"),
        ("TAG_RECENTER", "LISTA_DE_RECENTER"),
    )
    for openmv_name, spike_name in pairs:
        if openmv_name not in values or spike_name not in values:
            raise ValueError(
                "Validação falhou: variáveis '{}' e '{}' devem estar presentes.".format(
                    openmv_name, spike_name
                )
            )
        spike_list = values[spike_name]
        if not isinstance(spike_list, list) or not spike_list:
            raise ValueError(
                "Validação falhou: '{}' deve ser uma lista não vazia.".format(
                    spike_name
                )
            )
        if values[openmv_name] != spike_list[0]:
            raise ValueError(
                "Arquivos dessincronizados: {} ({}) difere de {}[0] ({}).".format(
                    openmv_name, values[openmv_name], spike_name, spike_list[0]
                )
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

        validation_paths = list(prepared.keys())
        for original_path in list(prepared.keys()):
            base_dir = os.path.dirname(original_path)
            for canonical_name in ("legacy201.py", "Openmv450.py"):
                sibling = os.path.join(base_dir, canonical_name)
                if os.path.isfile(sibling) and sibling not in validation_paths:
                    validation_paths.append(sibling)

        # A validação ocorre sobre o conjunto final (arquivos preparados +
        # arquivos irmãos não modificados), antes de substituir qualquer original.
        staged_values = {}
        for validation_path in validation_paths:
            source_path = prepared.get(validation_path, validation_path)
            for variable in parse_config_file(source_path):
                if variable.name in (
                    "TAG_ALVO", "LISTA_DE_TAGS",
                    "TAG_RECENTER", "LISTA_DE_RECENTER",
                ):
                    staged_values[variable.name] = ast.literal_eval(variable.value_str)

        required = ("TAG_ALVO", "LISTA_DE_TAGS", "TAG_RECENTER", "LISTA_DE_RECENTER")
        if all(name in staged_values for name in required):
            # Reutiliza a mesma regra aplicada na validação explícita.
            for openmv_name, spike_name in (
                ("TAG_ALVO", "LISTA_DE_TAGS"),
                ("TAG_RECENTER", "LISTA_DE_RECENTER"),
            ):
                spike_list = staged_values[spike_name]
                if not isinstance(spike_list, list) or not spike_list:
                    raise ValueError(
                        "Validação falhou: '{}' deve ser uma lista não vazia.".format(
                            spike_name
                        )
                    )
                if staged_values[openmv_name] != spike_list[0]:
                    raise ValueError(
                        "Arquivos dessincronizados: {} ({}) difere de {}[0] ({}).".format(
                            openmv_name, staged_values[openmv_name],
                            spike_name, spike_list[0]
                        )
                    )
        else:
            missing = [name for name in required if name not in staged_values]
            raise ValueError(
                "Não foi possível validar a sincronização dos firmwares. "
                "Variáveis ausentes: {}".format(", ".join(missing))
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
