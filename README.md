# Projeto de Robótica Educacional com AprilTags

Este projeto integra uma câmera OpenMV H7 Plus, um LEGO SPIKE Prime e um configurador desktop para uma missão de navegação baseada em AprilTags. A arquitetura utiliza visão computacional na OpenMV, comunicação LPF2 entre os dispositivos e uma máquina de estados executada no hub SPIKE Prime.

**O firmware do LEGO SPIKE Prime foi desenvolvido para o ambiente oficial LEGO SPIKE Prime Legacy, versão 2.0.1. Não utiliza Pybricks.** A comunicação entre a OpenMV e o hub é realizada pelo protocolo LPF2, por meio de uma implementação independente mantida no arquivo `LPF2.py`.

## Estrutura do projeto

- `configurator.py`: interface desktop desenvolvida com PySide6 para editar e sincronizar os parâmetros da missão.
- `parser.py`: leitura específica das variáveis presentes nos blocos configuráveis dos firmwares.
- `writer.py`: preparação, validação e gravação transacional dos dois firmwares.
- `models.py`: estrutura dos parâmetros identificados pelo parser.
- `legacy201.py`: firmware principal de navegação, executado no ambiente LEGO SPIKE Prime Legacy.
- `Openmv450.py`: firmware de detecção de AprilTags e transmissão dos dados, executado na OpenMV H7 Plus.
- `LPF2.py`: implementação independente do protocolo LPF2, utilizada pela OpenMV para comunicação com o SPIKE Prime.
- `communication_test(1).txt`: programa auxiliar de teste da comunicação LPF2 no ambiente LEGO SPIKE Prime Legacy. Recebe os dados pela porta B, identifica os IDs das tags, apresenta os números na matriz de LEDs e emite sinais sonoros correspondentes. Não executa a missão de navegação nem controla os motores.

## Ambientes de execução e versões

### 1. LEGO SPIKE Prime — Legacy

O firmware `legacy201.py` deve ser executado exclusivamente no ambiente **LEGO SPIKE Prime Legacy, versão 2.0.1**, utilizando o MicroPython e as APIs disponibilizadas por esse ambiente.

O projeto utiliza as interfaces de hardware do firmware Legacy, incluindo a comunicação LPF2 pela porta B e o controle dos dispositivos conectados ao hub.

**Não utilizar o ambiente LEGO SPIKE Prime atual nem Pybricks para executar `legacy201.py`.** Esses ambientes possuem APIs e recursos diferentes dos utilizados na implementação.

O arquivo `communication_test(1).txt` contém um programa auxiliar destinado ao mesmo ambiente Legacy. Seu código pode ser utilizado para verificar a recepção dos dados LPF2 independentemente da execução da missão principal.

### 2. OpenMV H7 Plus

O firmware `Openmv450.py` deve ser executado na câmera OpenMV H7 Plus, utilizando MicroPython compatível com o hardware e com a implementação LPF2.

Ambiente identificado durante a validação de hardware:

- Câmera: OpenMV H7 Plus.
- Firmware OpenMV: 4.8.1.
- MicroPython: 1.26.0-77.
- Plataforma: OPENMV4P.
- Microcontrolador: STM32H743.

A comunicação LPF2 utiliza:

- UART: 3.
- TX: `P4`.
- RX: `P5`.
- Temporizador: 4.
- Frequência de transmissão: 5 Hz.

O arquivo `LPF2.py` deve estar disponível no sistema de arquivos da câmera, juntamente com o firmware que o importa. Ele não é uma dependência Python desktop e não deve ser incluído em `requirements.txt`.

### 3. Python desktop

O configurador utiliza Python e PySide6. Para instalar as dependências, execute:

```powershell
py -m pip install -r requirements.txt
```

Para iniciar a interface:

```powershell
py configurator.py
```

O configurador procura exclusivamente `legacy201.py` e `Openmv450.py` pelos nomes canônicos. Quando necessário, solicita ao usuário que selecione a pasta que contém ambos.

O módulo `LPF2.py` não é utilizado pelo configurador desktop.

## Comunicação LPF2

A comunicação entre a OpenMV e o LEGO SPIKE Prime utiliza o protocolo LPF2. A implementação independente está concentrada no arquivo `LPF2.py` e é executada na OpenMV.

O payload transmitido mantém o formato de sete dígitos:

`IIXXDDY`

Em que:

- `II`: identificador da AprilTag.
- `XX`: posição horizontal codificada.
- `DD`: distância codificada em centímetros.
- `Y`: orientação quantizada.

A recepção dos dados no hub é realizada pela porta B, por meio da interface de dispositivo LPF2 disponibilizada pelo ambiente Legacy.

A comunicação foi validada em hardware com a OpenMV H7 Plus e o LEGO SPIKE Prime. Para essa validação, foi utilizado um programa auxiliar que recebe os valores transmitidos, apresenta os IDs das tags na matriz de LEDs e emite sinais sonoros correspondentes.

Esse teste confirma a comunicação entre os dispositivos e a recepção dos dados pelo hub. Não representa, isoladamente, a validação completa da navegação ou do controle dos motores.

## Teste auxiliar de comunicação

O arquivo `communication_test(1).txt` contém o código utilizado para verificar a comunicação LPF2 sem executar a missão principal.

O programa:

1. Consulta o dispositivo LPF2 conectado à porta B.
2. Recebe o payload numérico transmitido pela OpenMV.
3. Decodifica o identificador da AprilTag.
4. Reconhece a sequência de IDs 1, 2, 4 e 6.
5. Apresenta o número da tag detectada na matriz de LEDs 5×5.
6. Emite um bipe com frequência específica para cada ID.

O teste utiliza apenas o display e o sistema sonoro do hub. Não aciona os motores e não executa a máquina de estados de navegação.

O arquivo está armazenado com extensão `.txt`, mas seu conteúdo é código MicroPython destinado ao ambiente LEGO SPIKE Prime Legacy. Para executá-lo, seu conteúdo deve ser carregado no editor compatível com esse ambiente.

## Configuração da missão

O configurador desktop abre somente os dois arquivos canônicos:

- `legacy201.py`
- `Openmv450.py`

Os parâmetros são identificados a partir do bloco delimitado por `CONFIGURAÇÃO DO EXPERIMENTO`. As alterações são aplicadas somente após confirmação pelo botão **Aplicar Alterações**.

Ao alterar `TAG_ALVO` ou `LISTA_DE_TAGS`, o configurador mantém os dois firmwares sincronizados quanto ao ID selecionado.

A OpenMV continua transmitindo o payload existente `IIXXDDY`. Ela utiliza `TAG_ALVO` como primeira opção e, na ausência dessa variável, transmite o primeiro ID aceito pela lista de tags da missão.

Não há comandos enviados pela câmera ao hub nem a introdução de um protocolo adicional de controle.

### Parâmetro de distância

`DIST_STOP` não é configurável pela interface. O firmware utiliza:

- 12 cm no objetivo principal.
- 45 cm na recentralização.
- 12 cm no retorno.

Esses valores preservam a distinção entre as etapas operacionais e permanecem definidos no firmware.

## Limitação conhecida de integração de IDs

A OpenMV não recebe o estado atual do SPIKE Prime e não possui um canal de comando para consultar a etapa da missão. Portanto, não consegue selecionar o próximo marcador com base no contexto de navegação mantido pelo hub.

O código preserva o payload existente e transmite `TAG_ALVO` primeiro. Na ausência dessa variável, utiliza o primeiro ID aceito pela lista de tags da missão.

Essa solução não elimina a ambiguidade física quando várias tags secundárias estão visíveis simultaneamente. É necessária uma confirmação de montagem ou um protocolo adicional consensuado entre os dispositivos antes de tratar essa seleção como dependente do contexto completo da missão.

## Hardware necessário

- LEGO SPIKE Prime compatível com o ambiente Legacy 2.0.1.
- OpenMV H7 Plus.
- Motores conectados às portas E e F do SPIKE Prime.
- Sensores e módulos conectados conforme a configuração dos firmwares.
- Comunicação LPF2 pela porta B do hub.
- AprilTags da família TAG36H11.
- Arena e parâmetros físicos utilizados nos experimentos.

## Validação e limitações

A comunicação LPF2 entre a OpenMV H7 Plus e o LEGO SPIKE Prime foi validada fisicamente utilizando o ambiente LEGO SPIKE Prime Legacy e o programa auxiliar de teste.

A validação da comunicação deve ser considerada separadamente da validação da missão completa, que envolve detecção de marcadores, navegação, máquina de estados e atuação dos motores.

Esta versão não atribui valores a constantes ausentes nem presume calibrações experimentais não confirmadas.