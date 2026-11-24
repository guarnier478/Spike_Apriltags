import os
import re

from models import VariableInfo


def parse_config_file(filepath):
    """
    Parses variables and metadata comments within the configuration block:
    # CONFIGURAÇÃO DO EXPERIMENTO
    ...
    # ==========================================================
    """
    if not os.path.exists(filepath):
        raise FileNotFoundError("Arquivo de firmware não encontrado: {}".format(filepath))

    with open(filepath, 'r', encoding='utf-8') as f:
        lines = f.readlines()

    variables = []
    i = 0
    n = len(lines)
    in_config = False

    while i < n:
        line = lines[i].strip()
        if "CONFIGURAÇÃO DO EXPERIMENTO" in line:
            in_config = True
            if i + 1 < n and lines[i+1].strip().startswith("# ==="):
                i += 1
            i += 1
            continue
        if in_config and line.startswith("# ==="):
            in_config = False
            i += 1
            continue

        if in_config:
            # Match variable assignment: NAME = VALUE
            match = re.match(r'^([a-zA-Z_][a-zA-Z0-9_]*)\s*=\s*(.+)$', line)
            if match:
                var_name = match.group(1)
                var_value_str = match.group(2).strip()

                # Parse subsequent comment lines for metadata
                metadata = {}
                description_lines = []
                in_description = False

                start_line = i
                end_line = i

                j = i + 1
                while j < n:
                    next_line = lines[j].strip()
                    if next_line.startswith("# @"):
                        meta_match = re.match(r'^#\s*@([a-zA-Z_][a-zA-Z0-9_]*):\s*(.*)$', next_line)
                        if meta_match:
                            key = meta_match.group(1)
                            val = meta_match.group(2).strip()
                            if key == 'description':
                                in_description = True
                            else:
                                in_description = False
                                metadata[key] = val
                        j += 1
                        end_line = j - 1
                    elif in_description and next_line.startswith("#"):
                        desc_content = next_line[1:].strip()
                        description_lines.append(desc_content)
                        j += 1
                        end_line = j - 1
                    elif next_line.startswith("#") and not next_line.startswith("# @"):
                        if in_description:
                            desc_content = next_line[1:].strip()
                            description_lines.append(desc_content)
                            j += 1
                            end_line = j - 1
                        else:
                            break
                    else:
                        break

                metadata['description'] = "\n".join(description_lines)
                variables.append(VariableInfo(
                    name=var_name,
                    value_str=var_value_str,
                    metadata=metadata,
                    filepath=filepath,
                    start_line=start_line,
                    end_line=end_line
                ))
                i = j
                continue
        i += 1

    return variables
