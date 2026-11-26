
import sys
from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QLabel,
    QPushButton,
    QVBoxLayout
)

app = QApplication(sys.argv)

janela = QWidget()
janela.setWindowTitle("Teste PySide6 - Python 3.12.10")
janela.resize(400, 180)

layout = QVBoxLayout()

texto = QLabel("PySide6 funcionando corretamente!")
botao = QPushButton("Testar interação")

botao.clicked.connect(
    lambda: texto.setText("Interface gráfica operacional!")
)

layout.addWidget(texto)
layout.addWidget(botao)

janela.setLayout(layout)

janela.show()

print("Python:", sys.version)
print("Executável:", sys.executable)
print("PySide6 importado com sucesso.")

sys.exit(app.exec())