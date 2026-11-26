# Projeto de Robótica Educacional com AprilTags

Este projeto integra uma câmera OpenMV H7 Plus, um LEGO SPIKE Prime e um configurador desktop para uma missão de navegação baseada em AprilTags. A arquitetura utiliza visão computacional na OpenMV, comunicação LPF2 entre os dispositivos e uma máquina de estados executada no hub SPIKE Prime.

**O firmware do LEGO SPIKE Prime foi desenvolvido para o ambiente LEGO SPIKE Prime Legacy, versão 2.0.1. Não utiliza Pybricks.** A câmera OpenMV executa o firmware MicroPython e utiliza uma implementação independente do protocolo LPF2, mantida no arquivo `LPF2.py`.

## Estrutura do projeto

- `configurator.py`: interface desktop desenvolvida com PySide6 para edição dos parâmetros da missão.
- `parser.py`: leitura das variáveis presentes nos blocos configuráveis dos firmwares.
- `writer.py`: preparação, validação e gravação transacional dos firmwares.
- `models.py`: estrutura dos parâmetros identificados pelo parser.
- `legacy201.py`: firmware principal de navegação, executado no LEGO SPIKE Prime Legacy.
- `Openmv450.py`: firmware de detecção de AprilTags, processamento dos dados e transmissão LPF2, executado na OpenMV H7 Plus.
- `LPF2.py`: implementação independente do protocolo LPF2, incluindo transmissão de dados e interpretação de comandos recebidos do hub.
- `communication_test(1).txt`: programa auxiliar de validação da comunicação LPF2 no ambiente LEGO SPIKE Prime Legacy. Recebe os dados pela porta B, identifica os IDs das tags, apresenta os números na matriz de LEDs e emite sinais sonoros correspondentes. Não executa a missão de navegação nem controla os motores.

## Ambientes de execução e versões

### 1. LEGO SPIKE Prime — Legacy

O firmware `legacy201.py` deve ser executado no ambiente **LEGO SPIKE Prime Legacy, versão 2.0.1**, utilizando o MicroPython e as APIs disponibilizadas por esse ambiente.

O projeto utiliza as interfaces de hardware do firmware Legacy, incluindo:

- Comunicação com a OpenMV pela porta B.
- Recepção de dados por meio de `port.B.device.get()`.
- Seleção de modos da OpenMV por meio de `port.B.device.mode()`.
- Controle dos motores conectados às portas E e F.
- Leitura da orientação do hub por meio da IMU.

**Não utilizar Pybricks para executar `legacy201.py`.** O firmware depende das APIs do ambiente Legacy e não foi desenvolvido para a API do Pybricks.

O arquivo `communication_test(1).txt` também é destinado ao ambiente Legacy.

### 2. OpenMV H7 Plus

O firmware `Openmv450.py` deve ser executado na câmera OpenMV H7 Plus.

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
- Tipo de dispositivo: `SPIKE_Ultrasonic` (62).
- Formato de dados: Int32.

O arquivo `LPF2.py` deve estar disponível no sistema de arquivos da câmera, juntamente com `Openmv450.py`. Ele não é uma dependência Python desktop e não deve ser incluído em `requirements.txt`.

### 3. Python desktop

O configurador utiliza Python e PySide6.

Para instalar as dependências:

```powershell
py -m pip install -r requirements.txt
```

Para executar:

```powershell
py configurator.py
```

O configurador procura os arquivos `legacy201.py` e `Openmv450.py` pelos nomes canônicos. Quando necessário, solicita ao usuário que selecione a pasta que contém ambos.

O módulo `LPF2.py` não é utilizado pelo configurador desktop.

## Arquitetura de comunicação LPF2

A comunicação entre a OpenMV e o LEGO SPIKE Prime utiliza o protocolo LPF2. A implementação independente está concentrada em `LPF2.py` e é executada na câmera.

O protocolo opera com três modos Int32:

| Índice | Fase da missão |
|---|---|
| 0 | Objetivo principal |
| 1 | Recentralização |
| 2 | Retorno |

O payload de dados mantém o formato de sete dígitos:

`IIXXDDY`

Em que:

- `II`: identificador da AprilTag.
- `XX`: posição horizontal normalizada.
- `DD`: distância estimada em centímetros.
- `Y`: orientação quantizada.

A ausência de uma tag correspondente ao modo ativo resulta no envio do valor `9999999`.

### Seleção de modos pelo hub

A seleção da tag procurada pela câmera é orientada pela fase atual da missão, definida pelo firmware do SPIKE Prime.

O hub solicita a mudança de modo por meio de `openmv.mode(mode_idx)`. Na comunicação LPF2, essa seleção é transportada pelo comando `CMD_Select`.

No módulo `LPF2.py`, a classe `InboundParser` interpreta o comando recebido, verifica seu checksum e atualiza a variável `current_mode`.

O firmware `Openmv450.py` consulta essa variável e utiliza o mapeamento `STAGE_TARGETS` para determinar qual ID deve ser detectado:

| Modo recebido | Variável de referência | Tag procurada |
|---|---|---|
| 0 | `TAG_ALVO` | Objetivo principal |
| 1 | `TAG_RECENTER` | Recentralização |
| 2 | Valor fixo | Tag 0 — retorno |

A seleção é estrita: a câmera aceita somente a tag correspondente ao modo ativo. Tags pertencentes a outras etapas são ignoradas, sem seleção alternativa (*fallback*).

Essa arquitetura permite que o hub altere o objetivo de detecção da câmera durante a execução da missão, sem modificar o formato do payload de dados.

### Limitação da confirmação de modo

Embora o comando de seleção seja transmitido e interpretado pela OpenMV, a implementação atual não envia ao SPIKE Prime uma confirmação explícita do modo efetivamente aplicado.

Após solicitar a mudança, o firmware do hub verifica se a comunicação LPF2 continua ativa. Essa verificação não comprova, isoladamente, que a câmera já atualizou seu modo interno.

Portanto, a seleção de modo está implementada nos dois dispositivos, mas não existe um mecanismo independente de confirmação remota da mudança.

## Configuração da missão

O configurador desktop trabalha com os arquivos canônicos `legacy201.py` e `Openmv450.py`.

Os parâmetros são identificados nos blocos delimitados por `CONFIGURAÇÃO DO EXPERIMENTO`. As alterações são aplicadas mediante confirmação pelo botão **Aplicar Alterações**.

### Parâmetros do SPIKE Prime

O firmware `legacy201.py` define:

- `LISTA_DE_TAGS`: ID da tag do objetivo principal.
- `LISTA_DE_RECENTER`: ID da tag utilizada na recentralização.
- `CENTER_TOLERANCE`: tolerância de centralização no eixo horizontal.

### Parâmetros da OpenMV

O firmware `Openmv450.py` define:

- `TAG_ALVO`: ID utilizado no modo principal.
- `TAG_RECENTER`: ID utilizado no modo de recentralização.
- `ALPHA`: fator de suavização da orientação estimada.
- `TAG_REAL_SIZE_CM`: dimensão física da AprilTag utilizada na estimativa de distância.

Os valores correspondentes aos objetivos da missão devem permanecer coerentes entre os dois firmwares.

### Distâncias operacionais

Os limites de aproximação são definidos no firmware do hub:

- `DIST_STOP_MAIN`: 12 cm.
- `DIST_STOP_RECENTER`: 45 cm.
- `DIST_STOP_RETURN`: 12 cm.

Esses valores são independentes da seleção de modos LPF2.

## Processamento de imagem na OpenMV

A câmera utiliza:

- Formato de imagem em escala de cinza.
- Resolução QVGA (320 × 240 pixels).
- Família de marcadores TAG36H11.
- Detecção de AprilTags pela função `find_apriltags()`.
- Estimativa de distância a partir da largura aparente do marcador.
- Normalização da posição horizontal para o intervalo de 0 a 99.
- Estimativa geométrica da orientação, seguida de suavização.

A distância é estimada pela relação:

\[
D = \frac{TAG\_REAL\_SIZE\_CM \cdot FOCAL\_PX}{w}
\]

em que `w` representa a largura aparente do marcador em pixels.

A orientação é quantizada em um dígito e incorporada ao payload transmitido.

## Máquina de estados da missão

O firmware `legacy201.py` organiza a missão em três etapas principais:

1. **Objetivo principal:** busca, centralização e aproximação da tag definida em `LISTA_DE_TAGS`.
2. **Recentralização:** transição física e busca, centralização e aproximação da tag definida em `LISTA_DE_RECENTER`.
3. **Retorno:** transição física e busca, centralização e aproximação da Tag 0.

Entre as etapas, o hub executa movimentos de rotação e alinhamento utilizando a orientação obtida pela IMU.

A seleção do modo LPF2 correspondente ocorre antes da busca de cada novo objetivo.

A comunicação é supervisionada durante a execução. Falhas de comunicação identificadas pelo firmware provocam a interrupção do movimento e a parada dos motores.

## Teste auxiliar de comunicação

O arquivo `communication_test(1).txt` contém um programa independente utilizado para validar a recepção dos dados LPF2 no SPIKE Prime Legacy.

O programa:

1. Consulta o dispositivo conectado à porta B.
2. Recebe o payload numérico transmitido pela OpenMV.
3. Decodifica o identificador da AprilTag.
4. Reconhece a sequência de IDs 1, 2, 4 e 6.
5. Apresenta o número da tag na matriz de LEDs 5 × 5.
6. Emite um sinal sonoro com frequência específica para cada ID.

O teste utiliza somente o display e o sistema sonoro do hub. Não aciona os motores nem executa a máquina de estados da missão.

Embora esteja armazenado com extensão `.txt`, seu conteúdo é código MicroPython destinado ao ambiente LEGO SPIKE Prime Legacy. Para executá-lo, o conteúdo deve ser carregado no editor compatível com esse ambiente.

## Hardware necessário

- LEGO SPIKE Prime com ambiente Legacy 2.0.1.
- OpenMV H7 Plus.
- Motores conectados às portas E e F do hub.
- Sensores e módulos conectados conforme a configuração dos firmwares.
- Comunicação LPF2 pela porta B do SPIKE Prime.
- AprilTags da família TAG36H11.
- Arena e parâmetros físicos utilizados nos experimentos.

## Validação e limitações

A comunicação LPF2 entre a OpenMV H7 Plus e o LEGO SPIKE Prime foi validada em hardware por meio da recepção de valores numéricos no hub, com apresentação dos IDs no display e emissão de sinais sonoros.

A implementação atual também contempla a seleção de modos pelo hub, a interpretação do comando `CMD_Select` pela OpenMV e o mapeamento dos objetivos de detecção conforme a fase da missão.

A validação da comunicação e da seleção de modos deve ser distinguida da validação experimental completa da navegação, das transições físicas e da atuação dos motores.

A confirmação explícita do modo remoto permanece como limitação da comunicação implementada.

As pendências de auditoria e as funcionalidades ainda não validadas devem ser consultadas em `RELATORIO_AUDITORIA.md`.