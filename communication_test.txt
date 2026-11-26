# ============================================================
# EXPERIMENTO A - SPIKE PRIME LEGACY
# RECEPTOR LPF2, PAINEL DE LED E SOM
#
# Recebe payload IIXXDDY pela porta B.
# Sequencia: TAG 1 -> TAG 2 -> TAG 4 -> TAG 6.
#
# Exibe o numero da tag detectada na matriz de LED 5x5
# e emite um bipe com frequencia propria para cada ID.
# ============================================================

import hub
from hub import port
import time

# ------------------------------------------------------------
# PARAMETROS
# ------------------------------------------------------------

NO_TAG_VALUE = 9999999
IDS_SEQUENCIA = (1, 2, 4, 6)

POLL_INTERVAL_MS = 20

# Frequencia (Hz) e duracao (ms) do bipe para cada tag
BEEP_DURATION_MS = 120
TAG_FREQUENCIES = {
    1: 523,   # Do (C5)
    2: 659,   # Mi (E5)
    4: 784,   # Sol (G5)
    6: 1047,  # Do agudo (C6)
}

# Padrao visual exibido quando nenhuma tag valida esta ativa
IDLE_IMAGE = hub.Image("00000:00000:00500:00000:00000")


def read_payload():
    device = port.B.device
    if device is None:
        return None

    data = device.get()
    if data:
        try:
            return int(data[0])
        except (TypeError, ValueError, IndexError):
            return None
    return None


def decode_tag_id(raw):
    if raw is None or raw == NO_TAG_VALUE or raw < 0:
        return None

    text = str(raw)
    if len(text) > 7:
        return None
    text = ("0" * (7 - len(text))) + text

    if len(text) != 7:
        return None

    try:
        tag_id = int(text[0:2])
        x_99 = int(text[2:4])
        dist_cm = int(text[4:6])
        yaw = int(text[6])
    except ValueError:
        return None

    if not (0 <= x_99 <= 99 and 0 <= dist_cm <= 99 and 0 <= yaw <= 9):
        return None

    return tag_id


def indicate_tag(tag_id):
    # Exibe o digito na matriz de LED 5x5 sem bloquear o loop
    hub.display.show(str(tag_id), clear=False)

    # Emite bipe sonoro correspondente ao ID da tag
    freq = TAG_FREQUENCIES.get(tag_id, 440)
    try:
        hub.sound.beep(freq, BEEP_DURATION_MS)
    except Exception:
        pass


# ------------------------------------------------------------
# LOOP PRINCIPAL
# ------------------------------------------------------------

hub.display.show(IDLE_IMAGE)
last_tag_id = None

while True:
    raw = read_payload()

    if raw is None:
        time.sleep_ms(POLL_INTERVAL_MS)
        continue

    if raw == NO_TAG_VALUE:
        if last_tag_id is not None:
            hub.display.show(IDLE_IMAGE)
            last_tag_id = None
        time.sleep_ms(POLL_INTERVAL_MS)
        continue

    tag_id = decode_tag_id(raw)

    if tag_id not in IDS_SEQUENCIA:
        if last_tag_id is not None:
            hub.display.show(IDLE_IMAGE)
            last_tag_id = None
        time.sleep_ms(POLL_INTERVAL_MS)
        continue

    # Atualiza o painel e toca o bipe apenas na transicao de ID
    if tag_id != last_tag_id:
        indicate_tag(tag_id)
        last_tag_id = tag_id

    time.sleep_ms(POLL_INTERVAL_MS)