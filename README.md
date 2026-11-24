# Projeto de Robótica Educacional com AprilTags

Este projeto integra uma câmera OpenMV H7 Plus, um LEGO SPIKE Prime e um configurador
desktop para uma missão baseada em AprilTags. O módulo `LPF2.py` é uma dependência
independente destinada à OpenMV e não faz parte da entrega da interface desktop.

## Estrutura

- `configurator.py`: interface PySide6 para editar e sincronizar os parâmetros.
- `parser.py`: leitura específica das variáveis dentro do bloco configurável.
- `writer.py`: preparação, validação e gravação transacional dos dois firmwares.
- `models.py`: estrutura dos parâmetros encontrada pelo parser.
- `legacy201.py`: firmware de navegação executado no LEGO SPIKE Prime.
- `Openmv450.py`: firmware de detecção e transmissão executado na OpenMV.
- `LPF2.py`: implementação independente fornecida pelo ambiente LPF2; não deve ser
  instalada nem modificada pelo configurador desktop.

## Ambientes

### Python desktop

Instale as dependências:

```powershell
py -m pip install -r requirements.txt
```

Execute:

```powershell
py configurator.py
```

O configurador procura exclusivamente `legacy201.py` e `Openmv450.py` pelo nome canônico.
Quando necessário, solicita ao usuário que selecione a pasta que contém ambos.

### MicroPython do SPIKE Prime

Carregue `legacy201.py` no dispositivo como o programa principal da missão. Ele depende
das portas e APIs definidas no código e não pode ser executado como um script desktop.

### MicroPython da OpenMV

Carregue `Openmv450.py` na OpenMV e disponibilize uma versão compatível de `LPF2.py`
no ambiente da câmera. O código usa `P4`, `P5`, temporizador 4 e frequência 5.

O módulo LPF2 não é um pacote pip. Ele deve permanecer instalado no ambiente
MicroPython da OpenMV; não deve ser incluído em `requirements.txt`.

## Configuração

O configurador abre somente os dois arquivos canônicos. Os parâmetros são lidos a partir
do bloco delimitado por `CONFIGURAÇÃO DO EXPERIMENTO`. Uma alteração é aplicada
somente mediante confirmação por meio do botão "Aplicar Alterações".

Ao alterar `TAG_ALVO`/`LISTA_DE_TAGS`, o configurador força os dois lados a usar o mesmo
ID. A OpenMV continua transmitindo o payload existente `IIXXDDY`: ela prefere
`TAG_ALVO` e, na ausência dele, transmite o primeiro ID aceito da lista da missão.
Não há comandos da câmera para o hub nem um protocolo novo.

`DIST_STOP` não é mais configurável: o firmware usa 12 cm no objetivo principal,
45 cm na recentralização e 12 cm no retorno. Esses valores operacionais preservam a
distinção existente e não podem ser alterados pela interface.

## Limitação conhecida de integração de IDs

A OpenMV não recebe o estado atual do SPIKE e não possui um canal de comando.
Portanto, ela não pode selecionar o próximo marcador por contexto. O código preserva
o payload existente e envia `TAG_ALVO` primeiro; sem ele, envia o primeiro ID aceito
pela lista de missão visível. Essa solução não elimina a ambiguidade física quando
várias tags secundárias estão visíveis. É necessária uma confirmação de montagem ou
um protocolo adicional consensuado entre os dispositivos antes de tratar essa seleção
como contexto completo da missão.

## Hardware necessário

Os testes físicos exigem:

- LEGO SPIKE Prime com motores nas portas E e F.
- Sensores/módulos nas portas conforme o firmware.
- OpenMV H7 Plus com comunicação LPF2 configurada.
- AprilTags da família TAG36H11.
- Arena e parâmetros físicos usados nos experimentos.

## Limitações pendentes

Esta versão não atribui valores de constantes ausentes nem presume calibrações
experimentais. Consulte `RELATORIO_AUDITORIA.md` para pendências de confirmação.

