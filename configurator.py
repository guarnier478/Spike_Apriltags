import os
import sys

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QListWidget, QStackedWidget, QScrollArea, QFrame, QTextBrowser,
    QRadioButton, QButtonGroup, QSpinBox, QDoubleSpinBox, QCheckBox, QLineEdit,
    QMessageBox, QFileDialog
)
from PySide6.QtCore import Qt, Signal, QObject, QEvent
from PySide6.QtGui import QFont

from parser import parse_config_file
from writer import (
    convert_value_to_py_str,
    save_changes_transactionally,
)


CANONICAL_FIRMWARE_FILES = ("legacy201.py", "Openmv450.py")


def normalize_choice_value(value):
    """Remove list brackets repeatedly without creating nested lists."""
    normalized = str(value).strip()
    while normalized.startswith('[') and normalized.endswith(']'):
        normalized = normalized[1:-1].strip()
    return normalized


def resolve_firmware_files(script_dir, candidates=None, selected_folder=None):
    """Resolve exactly the two canonical firmware files."""
    script_dir = os.path.abspath(script_dir)

    if selected_folder:
        search_dir = os.path.abspath(selected_folder)
        missing = [
            name for name in CANONICAL_FIRMWARE_FILES
            if not os.path.isfile(os.path.join(search_dir, name))
        ]
        if missing:
            return None, missing
        return [
            os.path.join(search_dir, name)
            for name in CANONICAL_FIRMWARE_FILES
        ], []

    for search_dir in (os.getcwd(), os.path.abspath(script_dir)):
        candidates_found = [
            os.path.join(search_dir, name)
            for name in CANONICAL_FIRMWARE_FILES
            if os.path.isfile(os.path.join(search_dir, name))
        ]
        if len(candidates_found) == len(CANONICAL_FIRMWARE_FILES):
            return candidates_found, []

    missing = []
    for search_dir in (os.getcwd(), os.path.abspath(script_dir)):
        for name in CANONICAL_FIRMWARE_FILES:
            if os.path.isfile(os.path.join(search_dir, name)):
                continue
            if name not in missing:
                missing.append(name)
    if len(missing) == 0:
        missing = list(CANONICAL_FIRMWARE_FILES)
    return None, missing

# ==========================================================
# CUSTOM WIDGETS
# ==========================================================

class ParameterEventFilter(QObject):
    def __init__(self, param_widget):
        super().__init__(param_widget)
        self.param_widget = param_widget

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.MouseButtonPress, QEvent.FocusIn):
            self.param_widget.emit_focused()
        return super().eventFilter(obj, event)


class ParameterWidget(QFrame):
    focused = Signal(object)

    def __init__(self, var_info, parent=None):
        super().__init__(parent)
        self.var_info = var_info
        self.name = var_info.name
        self.metadata = var_info.metadata
        self.original_val_str = var_info.value_str
        self.type = var_info.type
        self.options = var_info.options

        self.setFrameShape(QFrame.StyledPanel)
        self.setFrameShadow(QFrame.Raised)
        self.setStyleSheet("""
            ParameterWidget {
                background-color: #2b2b2b;
                border: 1px solid #3c3f41;
                border-radius: 6px;
                padding: 10px;
                margin-bottom: 8px;
            }
            ParameterWidget:hover {
                border: 1px solid #4b6eaf;
            }
        """)

        layout = QVBoxLayout()
        self.setLayout(layout)

        # Header: Label + Variable Name
        header_layout = QHBoxLayout()
        label_text = self.metadata.get('label', self.name)
        self.label_widget = QLabel(f"<b>{label_text}</b>")
        self.label_widget.setStyleSheet("color: #bbbbbb; font-size: 13px;")
        
        self.name_widget = QLabel(f"({self.name})")
        self.name_widget.setStyleSheet("color: #777777; font-size: 11px;")
        
        header_layout.addWidget(self.label_widget)
        header_layout.addWidget(self.name_widget)
        header_layout.addStretch()
        
        if self.metadata.get('unit'):
            unit_label = QLabel(self.metadata['unit'])
            unit_label.setStyleSheet("color: #888888; font-size: 11px;")
            header_layout.addWidget(unit_label)
            
        layout.addLayout(header_layout)

        # Control mapping based on type metadata
        self.control = None

        if self.type == 'integer':
            sb = QSpinBox()
            v_min = int(self.metadata.get('min', 0))
            v_max = int(self.metadata.get('max', 9999))
            if self.name == 'TAG_REAL_SIZE_CM':
                v_min = 1
            sb.setRange(v_min, v_max)
            try:
                sb.setValue(int(self.original_val_str))
            except (ValueError, TypeError):
                raise ValueError(
                    "Valor inteiro inválido para '{}' em {}: {}".format(
                        self.name, os.path.basename(var_info.filepath),
                        self.original_val_str
                    )
                )
            #sb.setStyleSheet("QSpinBox { background-color: #3c3f41; color: #bbbbbb; padding: 4px; border-radius: 4px; }")
            layout.addWidget(sb)
            self.control = sb

        elif self.type == 'float':
            dsb = QDoubleSpinBox()
            v_min = float(self.metadata.get('min', 0.0))
            v_max = float(self.metadata.get('max', 9999.0))
            if self.name == 'TAG_REAL_SIZE_CM':
                v_min = 0.1
            dsb.setRange(v_min, v_max)
            dsb.setDecimals(3)
            try:
                dsb.setValue(float(self.original_val_str))
            except (ValueError, TypeError):
                raise ValueError(
                    "Valor decimal inválido para '{}' em {}: {}".format(
                        self.name, os.path.basename(var_info.filepath),
                        self.original_val_str
                    )
                )
            #sb.setStyleSheet("QDoubleSpinBox { background-color: #3c3f41; color: #bbbbbb; padding: 4px; border-radius: 4px; }")
            layout.addWidget(dsb)
            self.control = dsb

        elif self.type == 'boolean':
            cb = QCheckBox("Ativado")
            is_true = self.original_val_str.strip().lower() == 'true'
            cb.setChecked(is_true)
            cb.setStyleSheet("QCheckBox { color: #bbbbbb; }")
            layout.addWidget(cb)
            self.control = cb

        elif self.type == 'choice':
            choice_layout = QHBoxLayout()
            self.button_group = QButtonGroup(self)
            
            options_list = [opt.strip() for opt in self.options.split(',') if opt.strip()]
            current_clean_val = self.original_val_str.replace('[', '').replace(']', '').strip()

            for idx, opt in enumerate(options_list):
                rb = QRadioButton(opt)
                rb.setStyleSheet("QRadioButton { color: #bbbbbb; margin-right: 10px; }")
                choice_layout.addWidget(rb)
                self.button_group.addButton(rb, idx)
                
                if opt == current_clean_val:
                    rb.setChecked(True)

            if self.button_group.checkedButton() is None:
                raise ValueError(
                    "Valor '{}' não pertence às opções configuradas para '{}' em {}.".format(
                        current_clean_val, self.name,
                        os.path.basename(var_info.filepath)
                    )
                )

            container_widget = QWidget()
            container_widget.setLayout(choice_layout)
            layout.addWidget(container_widget)
            self.control = self.button_group

        else:
            le = QLineEdit()
            clean_str = self.original_val_str.strip()
            if (clean_str.startswith('"') and clean_str.endswith('"')) or (clean_str.startswith("'") and clean_str.endswith("'")):
                clean_str = clean_str[1:-1]
            le.setText(clean_str)
            le.setStyleSheet("QLineEdit { background-color: #3c3f41; color: #bbbbbb; padding: 4px; border-radius: 4px; }")
            layout.addWidget(le)
            self.control = le

        self.ef = ParameterEventFilter(self)
        if isinstance(self.control, QButtonGroup):
            for btn in self.control.buttons():
                btn.installEventFilter(self.ef)
        elif self.control:
            self.control.installEventFilter(self.ef)

    def emit_focused(self):
        self.focused.emit(self)

    def get_value(self):
        if isinstance(self.control, QButtonGroup):
            checked_button = self.control.checkedButton()
            if checked_button:
                chosen_val = checked_button.text()
                if '[' in self.original_val_str and ']' in self.original_val_str:
                    return f"[{chosen_val}]"
                return chosen_val
            return self.original_val_str

        if isinstance(self.control, QCheckBox):
            return "True" if self.control.isChecked() else "False"
        elif isinstance(self.control, QLineEdit):
            return f'"{self.control.text()}"'
        
        if hasattr(self.control, "value") and callable(getattr(self.control, "value")):
            return self.control.value()
            
        return self.original_val_str


# ==========================================================
# MAIN EXPERIMENT CONFIGURATOR WINDOW
# ==========================================================

class ExperimentConfigurator(QMainWindow):
    def __init__(self, target_files):
        super().__init__()
        self.target_files = target_files
        self.param_widgets = []
        self.init_ui()

    def init_ui(self):
        self.setWindowTitle("Configurador de Experimentos Avançados")
        self.resize(1050, 700)
        self.setStyleSheet("QMainWindow { background-color: #1e1e1e; }")

        main_widget = QWidget()
        self.setCentralWidget(main_widget)
        main_layout = QHBoxLayout()
        main_widget.setLayout(main_layout)

        left_pane = QVBoxLayout()
        left_pane.addWidget(QLabel("<b style='color:#888888;'>CATEGORIAS</b>"))
        
        self.group_list = QListWidget()
        self.group_list.setFixedWidth(220)
        self.group_list.setStyleSheet("""
            QListWidget {
                background-color: #252526;
                border: 1px solid #3c3f41;
                border-radius: 4px;
                color: #bbbbbb;
                padding: 5px;
            }
            QListWidget::item {
                padding: 10px;
                border-radius: 4px;
                margin-bottom: 2px;
            }
            QListWidget::item:hover {
                background-color: #2a2d2e;
            }
            QListWidget::item:selected {
                background-color: #0f3c6d;
                color: #ffffff;
            }
        """)
        self.group_list.currentRowChanged.connect(self.switch_group)
        left_pane.addWidget(self.group_list)
        main_layout.addLayout(left_pane)

        center_pane = QVBoxLayout()
        center_pane.addWidget(QLabel("<b style='color:#888888;'>PARÂMETROS DO EXPERIMENTO</b>"))

        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setStyleSheet("QScrollArea { border: none; background-color: transparent; }")
        
        self.stacked_widget = QStackedWidget()
        self.stacked_widget.setStyleSheet("QStackedWidget { background-color: #1e1e1e; }")
        self.scroll_area.setWidget(self.stacked_widget)
        
        center_pane.addWidget(self.scroll_area)

        action_layout = QHBoxLayout()
        self.btn_apply = QPushButton("Aplicar Alterações")
        self.btn_apply.setStyleSheet("""
            QPushButton {
                background-color: #0e639c;
                color: white;
                font-weight: bold;
                padding: 10px 20px;
                border: none;
                border-radius: 4px;
            }
            QPushButton:hover { background-color: #1177bb; }
            QPushButton:pressed { background-color: #0c5180; }
        """)
        self.btn_apply.clicked.connect(self.apply_changes)
        
        action_layout.addStretch()
        action_layout.addWidget(self.btn_apply)
        center_pane.addLayout(action_layout)
        
        main_layout.addLayout(center_pane, stretch=3)

        right_pane = QVBoxLayout()
        right_pane.addWidget(QLabel("<b style='color:#888888;'>DOCUMENTAÇÃO / DETALHES</b>"))
        
        self.doc_browser = QTextBrowser()
        self.doc_browser.setFixedWidth(300)
        self.doc_browser.setStyleSheet("""
            QTextBrowser {
                background-color: #252526;
                border: 1px solid #3c3f41;
                border-radius: 4px;
                color: #cccccc;
                padding: 12px;
                font-size: 12px;
                line-height: 140%;
            }
        """)
        self.doc_browser.setHtml("<p style='color:#666666;'>Selecione ou clique em qualquer parâmetro para exibir as notas de engenharia aqui.</p>")
        right_pane.addWidget(self.doc_browser)
        
        main_layout.addLayout(right_pane)

        self.reload_configuration()

    def switch_group(self, row):
        if row >= 0:
            self.stacked_widget.setCurrentIndex(row)

    def reload_configuration(self):
        self.param_widgets.clear()
        while self.stacked_widget.count():
            page = self.stacked_widget.widget(0)
            self.stacked_widget.removeWidget(page)
            page.deleteLater()
        self.group_list.clear()

        all_vars = []
        for f in self.target_files:
            all_vars.extend(parse_config_file(f))

        self.groups_map = {}
        for v in all_vars:
            # Oculta visualmente a variável TAG_ALVO duplicada da OpenMV
            g_name = v.group
            if g_name not in self.groups_map:
                self.groups_map[g_name] = []
            self.groups_map[g_name].append(v)

        for g_idx, (g_name, vars_list) in enumerate(self.groups_map.items()):
            self.group_list.addItem(g_name)
            
            group_page = QWidget()
            group_page_layout = QVBoxLayout()
            group_page_layout.setAlignment(Qt.AlignTop)
            group_page.setLayout(group_page_layout)
            
            for v in vars_list:
                pw = ParameterWidget(v)
                pw.focused.connect(self.display_documentation)
                
                if v.name == 'TAG_ALVO':
                    pw.hide()
                    
                group_page_layout.addWidget(pw)
                self.param_widgets.append(pw)
                
            self.stacked_widget.addWidget(group_page)

        if self.group_list.count() > 0:
            self.group_list.setCurrentRow(0)

    def display_documentation(self, param_widget):
        v = param_widget.var_info
        html = f"<h3>{v.label}</h3>"
        html += f"<p style='color:#569cd6; font-family:monospace;'><b>Variável:</b> {v.name}</p>"
        html += f"<p style='color:#86c486;'><b>Arquivo:</b> {os.path.basename(v.filepath)}</p>"
        html += "<hr style='border: 1px solid #3c3f41;'>"
        
        if v.description:
            desc_html = v.description.replace('\n', '<br>')
            html += f"<p style='margin-bottom:12px;'>{desc_html}</p>"
        else:
            html += "<p style='color:#666666; font-style:italic;'>Nenhuma descrição de engenharia fornecida para este parâmetro.</p>"

        html += "<table width='100%' style='color:#bbbbbb; border-collapse:collapse; margin-top:15px; font-size:11px;'>"
        html += f"<tr><td width='40%'><b>Tipo:</b></td><td>{v.type}</td></tr>"
        if v.min: html += f"<tr><td><b>Mínimo:</b></td><td>{v.min}</td></tr>"
        if v.max: html += f"<tr><td><b>Máximo:</b></td><td>{v.max}</td></tr>"
        if v.unit: html += f"<tr><td><b>Unidade:</b></td><td>{v.unit}</td></tr>"
        if v.sync: html += f"<tr><td><b>Sincronia:</b></td><td>Equivalente ao firmware da câmera ({v.sync})</td></tr>"
        html += "</table>"

        self.doc_browser.setHtml(html)

    def apply_changes(self):
        file_updates = {}
        chosen_tag_value = None

        # Recupera o valor escolhido para TAG_ALVO/LISTA_DE_TAGS.
        for pw in self.param_widgets:
            if pw.name == 'LISTA_DE_TAGS':
                chosen_tag_value = normalize_choice_value(pw.get_value())
                break

        for pw in self.param_widgets:
            f = pw.var_info.filepath
            if f not in file_updates:
                file_updates[f] = {}

            current_value = pw.get_value()
            if pw.name == 'TAG_ALVO' and chosen_tag_value is not None:
                current_value = int(chosen_tag_value)
            elif pw.name == 'LISTA_DE_TAGS' and chosen_tag_value is not None:
                current_value = "[{}]".format(chosen_tag_value)

            original_value = pw.original_val_str.strip()
            original_normalized = original_value
            if pw.name in ('TAG_ALVO', 'LISTA_DE_TAGS') and chosen_tag_value is not None:
                if pw.name == 'TAG_ALVO':
                    original_normalized = str(int(original_value))
                else:
                    original_normalized = "[{}]".format(
                        normalize_choice_value(original_value)
                    )

            if str(current_value).strip() == str(original_normalized).strip():
                continue

            if pw.name == 'TAG_ALVO' and chosen_tag_value is not None:
                file_updates[f][pw.name] = int(chosen_tag_value) # Força tipo INT puro no arquivo da câmera
            elif pw.name == 'LISTA_DE_TAGS' and chosen_tag_value is not None:
                file_updates[f][pw.name] = "[{}]".format(chosen_tag_value)
            elif pw.name == 'LISTA_DE_RECENTER':
                file_updates[f][pw.name] = "[{}]".format(
                    normalize_choice_value(pw.get_value())
                )
            else:
                file_updates[f][pw.name] = convert_value_to_py_str(
                    current_value, pw.original_val_str
                )

        # Injeta a sincronização apenas quando o usuário alterou o alvo.
        for f in self.target_files:
            if f not in file_updates:
                file_updates[f] = {}
            for pw in self.param_widgets:
                if pw.name == 'LISTA_DE_TAGS':
                    if pw.get_value() != pw.original_val_str:
                        if os.path.basename(f) == 'Openmv450.py':
                            file_updates[f]['TAG_ALVO'] = int(chosen_tag_value)
                        elif os.path.basename(f) == 'legacy201.py':
                            file_updates[f]['LISTA_DE_TAGS'] = "[{}]".format(chosen_tag_value)
                    break

        error_msgs = []
        file_updates = {f: updates for f, updates in file_updates.items() if updates}
        if not file_updates:
            QMessageBox.information(
                self, "Nenhuma alteração", "Nenhum parâmetro foi alterado."
            )
            return

        try:
            save_changes_transactionally(file_updates)
        except Exception as e:
            error_msgs.append("Erro de transação: {}".format(str(e)))

        if error_msgs:
            QMessageBox.critical(
                self, 
                "Falha ao Salvar", 
                "Ocorreram erros críticos durante a atualização dos scripts:\n\n" + "\n".join(error_msgs)
            )
        else:
            QMessageBox.information(
                self, 
                "Sucesso", 
                "Configurações gravadas com sucesso nos scripts do experimento!\n"
                "Sincronização entre OpenMV e LEGO SPIKE validada em conformidade."
            )
            self.reload_configuration()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    
    from PySide6.QtGui import QColor, QPalette
    dark_palette = app.palette()
    dark_palette.setColor(QPalette.Window, QColor(30, 30, 30))
    dark_palette.setColor(QPalette.WindowText, QColor(187, 187, 187))
    dark_palette.setColor(QPalette.Base, QColor(25, 25, 26))
    dark_palette.setColor(QPalette.AlternateBase, QColor(30, 30, 30))
    dark_palette.setColor(QPalette.ToolTipBase, Qt.white)
    dark_palette.setColor(QPalette.ToolTipText, Qt.white)
    dark_palette.setColor(QPalette.Text, QColor(204, 204, 204))
    dark_palette.setColor(QPalette.Button, QColor(43, 43, 43))
    dark_palette.setColor(QPalette.ButtonText, Qt.white)
    dark_palette.setColor(QPalette.BrightText, Qt.red)
    dark_palette.setColor(QPalette.Link, QColor(42, 130, 218))
    dark_palette.setColor(QPalette.Highlight, QColor(42, 130, 218))
    dark_palette.setColor(QPalette.HighlightedText, Qt.black)
    app.setPalette(dark_palette)

    font = QFont("Segoe UI", 10)
    app.setFont(font)

    target_files, missing = resolve_firmware_files(
        os.path.dirname(os.path.abspath(__file__))
    )

    if missing:
        QMessageBox.information(
            None, 
            "Seleção de Arquivos", 
            "Os arquivos canônicos não foram encontrados em local inequívoco:\n"
            + "\n".join(missing)
            + "\n\nSelecione a pasta que os contém a seguir."
        )
        folder = QFileDialog.getExistingDirectory(None, "Selecione a pasta do experimento")
        if folder:
            target_files, missing = resolve_firmware_files(
                os.path.dirname(os.path.abspath(__file__)),
                [os.path.join(folder, name) for name in CANONICAL_FIRMWARE_FILES],
                selected_folder=folder
            )
            if missing:
                QMessageBox.critical(
                    None,
                    "Erro",
                    "Arquivos canônicos não encontrados na pasta selecionada:\n"
                    + "\n".join(missing)
                )
                sys.exit(1)
        else:
            sys.exit(0)

    window = ExperimentConfigurator(target_files)
    window.show()
    sys.exit(app.exec())