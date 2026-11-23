import ast
import os
import re
import shutil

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
