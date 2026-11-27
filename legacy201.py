# ----------------------------------------------------------
# 1 tag apenas
# ----------------------------------------------------------

try:
    from hub import port
    import hub
except ImportError:
    if "hub" not in globals():
        hub = None
    if "port" not in globals():
        port = None

from time import sleep
import time
import sys

# Compatibilidade de temporização para ambientes fora do MicroPython
if not hasattr(time, "ticks_ms"):
    time.ticks_ms = lambda: int(time.time() * 1000)
if not hasattr(time, "ticks_diff"):
    time.ticks_diff = lambda t1, t2: t1 - t2

# ==========================================================
# CONFIGURAÇÃO DO EXPERIMENTO
# ==========================================================
LISTA_DE_TAGS = [3]
# @label: Tag alvo (Sub-missão 1)
# @group: Missão Pedagógica
# @type: choice
# @options: 1, 2, 3
# @sync: TAG_ALVO
# @description:
# Selecionar a AprilTag que representa o destino principal da primeira etapa.

LISTA_DE_RECENTER = [5]
# @sync: TAG_RECENTER
# @label: Tag alvo (Sub-missão 2)
# @group: Missão Pedagógica
# @type: choice
# @options: 4, 5
# @description:
# Escolha qual tag o robô deve buscar ativamente na etapa de recentralização.
# Opção 4: À esquerda (Giro Horário) | Opção 5: À direita (Giro Anti-Horário).

CENTER_TOLERANCE = 3
# @label: Tolerância central
# @group: Navegação
# @type: integer
# @min: 1
# @max: 10
# @description:
# Tolerância de desvio no eixo X para considerar o robô centralizado.

# ==========================================================

# Constantes recuperadas da implementação histórica compatível
PWM_TAPAO = 60
DUR_TAPAO = 50
PWM_TAPINHA = 60
DUR_TAPINHA = 20
TAPAO_TIMEOUT_MS = 30000
INTERVALO_TAPAO = 0.8
INTERVALO_TAPINHA = 0.50
CENTER_X = 50
NO_TAG_TIMEOUT = 1.0
DIST_SLOW_THRESHOLD = 25
FWD_PWM_SLOW = 40
ARC_PWM_SLOW = 40
FWD_PWM_FAST = 60
ARC_PWM_FAST = 50
DEADBAND_X = 4
TAP_INTERVAL = 0.25
TAP_TIME = 0.10
DIST_STOP_MAIN = 12
DIST_STOP_RECENTER = 45
DIST_STOP_RETURN = 12

# Parametros recuperados do alinhamento pelo IMU
PWM = 40
TAP = 0.04
TOL = 5

# Identificadores estritos para o Executor de Missão (FSM)
OBJECTIVE_MAIN = "MAIN_TARGET"
OBJECTIVE_RECENTER = "RECENTER_TRACK"
OBJECTIVE_RETURN_HOME = "RETURN_HOME"

# Modos LPF2 para sincronização das fases da missão com a OpenMV
MODE_MAIN = 0
MODE_RECENTER = 1
MODE_RETURN = 2
VALID_OPENMV_MODES = (MODE_MAIN, MODE_RECENTER, MODE_RETURN)
ACTIVE_OPENMV_MODE = None

# Constantes de Supervisão da Comunicação LPF2
STATUS_VALID = "VALID"
STATUS_NO_TAG = "NO_TAG"
STATUS_INVALID = "INVALID"
STATUS_COMM_ERROR = "COMM_ERROR"

# Plano de missão dinâmico baseado nas escolhas da interface gráfica
MISSION_PLAN = [
    {
        "objective": OBJECTIVE_MAIN,
        "tag_ids": LISTA_DE_TAGS, 
        "description": "Objetivo Principal (Sub-missao 1)"
    },
    {
        "objective": OBJECTIVE_RECENTER,
        "tag_ids": LISTA_DE_RECENTER, # Passa a lista dinâmica salva pela IHM de forma segura!
        "description": "Recentralizacao na Arena (Sub-missao 2)"
    },
    {
        "objective": OBJECTIVE_RETURN_HOME,
        "tag_ids": [0], 
        "description": "Retorno ao Ponto Inicial (Sub-missao 3)"
    }
]

# --- Dispositivos ---
if "openmv" not in globals():
    openmv = getattr(port, "B", None).device if (port is not None and hasattr(port, "B")) else None
if "motorE" not in globals():
    motorE = getattr(port, "E", None).motor if (port is not None and hasattr(port, "E")) else None
if "motorF" not in globals():
    motorF = getattr(port, "F", None).motor if (port is not None and hasattr(port, "F")) else None

NO_TAG_VALUE = 9999999
EXPECTED_PAYLOAD_LEN = 7

# ============================================================
# Arquitetura da missão baseada em objetivos de navegação
# ============================================================

STATE_MAIN = "STATE_MAIN"

STATE_TRANSITION_RECENTER = "STATE_TRANSITION_RECENTER"

STATE_RECENTER = "STATE_RECENTER"

STATE_TRANSITION_RETURN = "STATE_TRANSITION_RETURN"

STATE_RETURN = "STATE_RETURN"

STATE_END = "STATE_END"

GIRO_RECENTER = 90


# ============================================================
# Supervisão e Leitura Centralizada da OpenMV (LPF2)
# ============================================================

def classify_openmv_payload(raw):
    """
    Classifica o payload recebido da OpenMV:
    - STATUS_COMM_ERROR: Leitura nula ou falha no barramento de comunicação
    - STATUS_NO_TAG: Comunicação ativa, câmera não detectou tag esperada (9999999)
    - STATUS_VALID: Payload decodificado com sucesso dentro dos limites físicos
    - STATUS_INVALID: Payload recebido, mas com formato ou valores inconsistentes
    """
    status_comm = globals().get("STATUS_COMM_ERROR", "COMM_ERROR")
    status_no_tag = globals().get("STATUS_NO_TAG", "NO_TAG")
    status_invalid = globals().get("STATUS_INVALID", "INVALID")
    status_valid = globals().get("STATUS_VALID", "VALID")
    no_tag_val = globals().get("NO_TAG_VALUE", 9999999)

    if raw is None:
        return status_comm

    try:
        val = int(raw)
    except (ValueError, TypeError):
        return status_invalid

    if val < 0 or val > 9999999:
        return status_invalid

    if val == no_tag_val or raw == no_tag_val or str(raw).strip() == str(no_tag_val):
        return status_no_tag

    decoded = decode_payload_int(raw)
    if decoded is None:
        return status_invalid

    tag_id, x_99, dist_cm, yaw_digit = decoded
    if 0 <= tag_id <= 99 and 0 <= x_99 <= 99 and 0 <= dist_cm <= 99 and 0 <= yaw_digit <= 9:
        return status_valid

    return status_invalid


def unpack_payload_reading(reading):
    """
    Normaliza a leitura para garantir compatibilidade transparente entre
    a tupla (status, raw) e mocks ou chamadas legadas que retornam diretamente
    o valor bruto.
    """
    status_comm = globals().get("STATUS_COMM_ERROR", "COMM_ERROR")
    if isinstance(reading, tuple) and len(reading) == 2:
        return reading[0], reading[1]

    raw = reading
    if raw is None:
        return status_comm, None

    if "classify_openmv_payload" in globals():
        status = classify_openmv_payload(raw)
    else:
        no_tag_val = globals().get("NO_TAG_VALUE", 9999999)
        if raw == no_tag_val or str(raw).strip() == str(no_tag_val):
            status = globals().get("STATUS_NO_TAG", "NO_TAG")
        else:
            status = globals().get("STATUS_VALID", "VALID")
    return status, raw


def read_openmv_payload():
    """
    Centraliza a leitura do dispositivo OpenMV e supervisiona o canal LPF2.
    Retorna uma tupla: (status, raw_value).
    Em caso de falha de comunicação, garante o registro e retorno de STATUS_COMM_ERROR.
    """
    status_comm = globals().get("STATUS_COMM_ERROR", "COMM_ERROR")
    status_no_tag = globals().get("STATUS_NO_TAG", "NO_TAG")
    status_invalid = globals().get("STATUS_INVALID", "INVALID")
    status_valid = globals().get("STATUS_VALID", "VALID")
    no_tag_val = globals().get("NO_TAG_VALUE", 9999999)

    global openmv
    if "openmv" not in globals() or openmv is None:
        try:
            if "port" in globals() and port is not None and hasattr(port, "B"):
                openmv = port.B.device
        except Exception as exc:
            print("FALHA DE COMUNICACAO: porta B inacessivel:", exc)
            stop_motors()
            return status_comm, None

    if "openmv" not in globals() or openmv is None:
        print("FALHA DE COMUNICACAO: dispositivo OpenMV nao encontrado.")
        stop_motors()
        return status_comm, None

    try:
        data = openmv.get()
        if data is None or len(data) == 0 or data[0] is None:
            print("FALHA DE COMUNICACAO: openmv.get() retornou vazio ou nulo.")
            stop_motors()
            return status_comm, None

        raw = data[0]
        if "classify_openmv_payload" in globals():
            status = classify_openmv_payload(raw)
        else:
            if raw == no_tag_val or str(raw).strip() == str(no_tag_val):
                status = status_no_tag
            else:
                decoded = decode_payload_int(raw)
                status = status_valid if decoded else status_invalid

        return status, raw
    except Exception as exc:
        print("FALHA DE COMUNICACAO no openmv.get():", exc)
        stop_motors()
        return status_comm, None


def set_openmv_mode(mode_idx):
    """
    Solicita a mudanca de modo da OpenMV via comando LPF2 (openmv.mode).

    LIMITACAO ESTRUTURAL DOCUMENTADA:
    O protocolo LPF2 em modo Int32 (payload IIXXDDY) nao fornece telemetria
    ou echo de confirmacao do modo ativo no sensor para o SPIKE. Portanto,
    uma leitura subsequente sem COMM_ERROR comprova apenas que o canal LPF2
    permanece ativo e comunicando, mas NAO constitui confirmacao efetiva de
    que a OpenMV chaveou internamente para o modo solicitado. Essa limitacao
    e inerente ao protocolo LPF2 sem canais bidirecionais de confirmacao.
    """
    status_comm = globals().get("STATUS_COMM_ERROR", "COMM_ERROR")
    valid_modes = globals().get("VALID_OPENMV_MODES", (0, 1, 2))

    global ACTIVE_OPENMV_MODE, openmv
    if mode_idx not in valid_modes:
        print("Modo OpenMV invalido solicitado:", mode_idx)
        stop_motors()
        return False

    try:
        if "openmv" not in globals() or openmv is None:
            if "port" in globals() and port is not None and hasattr(port, "B"):
                openmv = port.B.device
        if "openmv" not in globals() or openmv is None:
            raise OSError("Dispositivo OpenMV nao inicializado na porta B")

        # 1. Envio do comando de selecao de modo via LPF2
        openmv.mode(mode_idx)
        sleep(0.10)

        # 2. Verificacao de presenca de comunicacao ativa apos o comando
        reading = read_openmv_payload()
        if isinstance(reading, tuple) and len(reading) == 2:
            status, _ = reading
        elif reading is None:
            status = status_comm
        else:
            status = globals().get("STATUS_VALID", "VALID")

        if status == status_comm or status == "COMM_ERROR":
            raise OSError("Canal LPF2 sem resposta valida apos comando openmv.mode()")

        ACTIVE_OPENMV_MODE = mode_idx
        print("Comando de modo {} transmitido com sucesso; comunicacao ativa (modo remoto nao confirmado pelo protocolo LPF2).".format(mode_idx))
        return True
    except Exception as exc:
        print("FALHA DE COMUNICACAO: erro ao alterar modo OpenMV:", exc)
        stop_motors()
        return False


# ============================================================
# Funções básicas
# ============================================================

def stop_motors():
    if "motorE" in globals() and motorE is not None and hasattr(motorE, "brake"):
        motorE.brake()
    if "motorF" in globals() and motorF is not None and hasattr(motorF, "brake"):
        motorF.brake()


def tapaogiro():
    motorE.pwm(-PWM_TAPAO)
    motorF.pwm(-PWM_TAPAO)
    sleep(DUR_TAPAO / 1000)
    stop_motors()


def tapinha(x_99):
    if x_99 < 50:
        motorE.pwm(+PWM_TAPINHA)
        motorF.pwm(+PWM_TAPINHA)
    else:
        motorE.pwm(-PWM_TAPINHA)
        motorF.pwm(-PWM_TAPINHA)
    sleep(DUR_TAPINHA / 1000)
    stop_motors()


def decode_payload_int(raw_int):
    try:
        s = str(int(raw_int))
    except:
        return None

    if len(s) < EXPECTED_PAYLOAD_LEN:
        s = ("0" * (EXPECTED_PAYLOAD_LEN - len(s))) + s

    if len(s) != EXPECTED_PAYLOAD_LEN:
        return None

    try:
        return (
            int(s[0:2]), # tag_id
            int(s[2:4]), # x_99
            int(s[4:6]), # dist
            int(s[6])    # yaw
        )
    except:
        return None


def get_yaw():
    return hub.motion.yaw_pitch_roll()[0]


def tapinha_yaw_esquerda():
    motorE.pwm(+PWM)
    motorF.pwm(+PWM)
    sleep(TAP)
    stop_motors()


def tapinha_yaw_direita():
    motorE.pwm(-PWM)
    motorF.pwm(-PWM)
    sleep(TAP)
    stop_motors()


def retorna_yaw(yaw_ref):
    print("Retornando ao yaw inicial...")
    previous_yaw = get_yaw()
    accumulated_turn = 0.0
    while True:
        yaw = get_yaw()
        print("Yaw:", yaw, " Alvo:", yaw_ref)

        delta = (yaw - previous_yaw + 180.0) % 360.0 - 180.0
        accumulated_turn += delta
        previous_yaw = yaw

        error = (yaw_ref - yaw + 180.0) % 360.0 - 180.0
        if abs(error) <= TOL:
            stop_motors()
            print("Heading restaurado.")
            return True

        if abs(delta) == 0.0:
            stop_motors()
            print("Falha no alinhamento IMU: sensor congelado.")
            return False

        if abs(accumulated_turn) >= 360.0:
            stop_motors()
            print("Falha no alinhamento IMU: revolução completa sem convergência.")
            return False

        if error > 0:
            tapinha_yaw_esquerda()
        else:
            tapinha_yaw_direita()

        sleep(0.15)

# ============================================================
# Giros físicos entre sub-missões
# ============================================================

def giro_90_horario():

    print("Giro físico de 90° horário")

    motorE.pwm(-40)
    motorF.pwm(-40)

    sleep(1.05)

    stop_motors()

    sleep(0.30)

def giro_90_antihorario():

    print("Giro físico de 90° anti-horário")

    motorE.pwm(+40)
    motorF.pwm(+40)

    sleep(1.05)

    stop_motors()

    sleep(0.30)

def giro_180():

    print("Giro físico de 180°")

    giro_90_horario()

    sleep(0.20)

    giro_90_horario()

# ============================================================
# Transições entre as sub-missões
# ============================================================

def transition_to_recenter(yaw_zero, yaw_recenter):

    print("\n=== TRANSITION TO RECENTER ===")

    if LISTA_DE_RECENTER[0] == 4:
        giro_90_horario()
    else:
        giro_90_antihorario()

    return algorithm_align_imu(yaw_recenter)


def transition_to_return(yaw_return):

    print("\n=== TRANSITION TO RETURN ===")

    giro_180()

    return algorithm_align_imu(yaw_return)

def state_transition_recenter(yaw_zero, yaw_recenter):

    print("=== STATE_TRANSITION_RECENTER ===")
    return transition_to_recenter(yaw_zero, yaw_recenter)


def state_transition_return(yaw_return):

    print("=== STATE_TRANSITION_RETURN ===")
    return transition_to_return(yaw_return)

# ============================================================
#
# ============================================================

def parse_intervalos(s):
    resultado = []
    partes = s.replace(" ", "").split(",")

    for parte in partes:
        if "-" in parte:
            ini, fim = parte.split("-")
            ini = int(ini)
            fim = int(fim)
            if ini <= fim:
                resultado.extend(range(ini, fim + 1))
        else:
            resultado.append(int(parte))

    final = []
    for v in resultado:
        if v not in final:
            final.append(v)

    return final

# ============================================================
# Algoritmos de navegação
# ============================================================

def algorithm_scan(tag_ids):
    status_comm = globals().get("STATUS_COMM_ERROR", "COMM_ERROR")
    status_no_tag = globals().get("STATUS_NO_TAG", "NO_TAG")
    no_tag_val = globals().get("NO_TAG_VALUE", 9999999)

    search_start_ms = None
    
    while True:
        if search_start_ms is None:
            search_start_ms = time.ticks_ms()

        # 1. Realizar a leitura antes de qualquer movimento
        reading = read_openmv_payload()
        if isinstance(reading, tuple) and len(reading) == 2:
            status, raw = reading
        elif reading is None:
            status, raw = status_comm, None
        elif reading == no_tag_val or str(reading).strip() == str(no_tag_val):
            status, raw = status_no_tag, reading
        else:
            status, raw = globals().get("STATUS_VALID", "VALID"), reading

        # 2 & 3. Se COMM_ERROR, freia motores e interrompe imediatamente o SCAN
        if status == status_comm or status == "COMM_ERROR":
            stop_motors()
            print("PARADA SEGURA NO SCAN: falha de comunicacao com OpenMV confirmada.")
            return None

        # 4. Se VALID e a tag corresponder ao objetivo, retorna o identificador
        decoded = decode_payload_int(raw) if (raw is not None and status != status_comm) else None
        if status not in (status_no_tag, "NO_TAG") and decoded is not None and decoded[0] in tag_ids:
            return decoded[0]

        # 5. Se NO_TAG, INVALID ou tag diferente: checar timeout e executar o movimento de busca
        elapsed = time.ticks_diff(time.ticks_ms(), search_start_ms)
        if elapsed >= TAPAO_TIMEOUT_MS:
            stop_motors()
            return None

        # Executa tapaogiro apenas apos leitura comprovar ausencia/diferenca de tag
        tapaogiro()
        sleep(INTERVALO_TAPAO)


def algorithm_center(tag_id):
    status_comm = globals().get("STATUS_COMM_ERROR", "COMM_ERROR")
    status_no_tag = globals().get("STATUS_NO_TAG", "NO_TAG")
    status_invalid = globals().get("STATUS_INVALID", "INVALID")
    no_tag_val = globals().get("NO_TAG_VALUE", 9999999)

    centraliza_inicio = time.ticks_ms()
    last_print_ms = None

    print("=== CENTRALIZAÇÃO ===")

    while True:
        if time.ticks_diff(time.ticks_ms(), centraliza_inicio) > 5000:
            stop_motors()
            print("Timeout da centralização.")
            print("Retornando ao SCAN...")
            return False

        reading = read_openmv_payload()
        if isinstance(reading, tuple) and len(reading) == 2:
            status, raw = reading
        elif reading is None:
            status, raw = status_comm, None
        elif reading == no_tag_val or str(reading).strip() == str(no_tag_val):
            status, raw = status_no_tag, reading
        else:
            status, raw = globals().get("STATUS_VALID", "VALID"), reading

        # Supervisão ativa: interrupção imediata em falha de comunicação
        if status == status_comm or status == "COMM_ERROR":
            stop_motors()
            print("PARADA SEGURA NO CENTER: falha de comunicacao com OpenMV confirmada.")
            return False

        is_lost = False

        if status == status_no_tag or status == "NO_TAG":
            is_lost = True
        elif status == status_invalid or status == "INVALID":
            is_lost = True
        else:
            decoded = decode_payload_int(raw)
            if decoded is None:
                is_lost = True
            else:
                current_id, x_99, dist_cm, yaw_geom = decoded
                if current_id != tag_id:
                    is_lost = True

        now_ms = time.ticks_ms()

        if is_lost:
            if last_print_ms is None or time.ticks_diff(now_ms, last_print_ms) >= 200:
                print("TAG PERDIDA")
                last_print_ms = now_ms
            sleep(INTERVALO_TAPINHA)
            continue

        if last_print_ms is None or time.ticks_diff(now_ms, last_print_ms) >= 200:
            print("Tag:", current_id)
            print("X:", x_99)
            print("Dist:", dist_cm)
            last_print_ms = now_ms

        if abs(x_99 - CENTER_X) > CENTER_TOLERANCE:
            tapinha(x_99)
            sleep(INTERVALO_TAPINHA)
            continue

        stop_motors()
        print("CENTRALIZAÇÃO OK")
        return True


def algorithm_approach(target_tag, dist_stop):
    status_comm = globals().get("STATUS_COMM_ERROR", "COMM_ERROR")
    status_no_tag = globals().get("STATUS_NO_TAG", "NO_TAG")
    status_invalid = globals().get("STATUS_INVALID", "INVALID")
    no_tag_val = globals().get("NO_TAG_VALUE", 9999999)

    last_seen = time.time()
    last_direction = 0
    last_tap = time.time()

    while True:
        reading = read_openmv_payload()
        if isinstance(reading, tuple) and len(reading) == 2:
            status, raw = reading
        elif reading is None:
            status, raw = status_comm, None
        elif reading == no_tag_val or str(reading).strip() == str(no_tag_val):
            status, raw = status_no_tag, reading
        else:
            status, raw = globals().get("STATUS_VALID", "VALID"), reading

        # Supervisão ativa: interrupção imediata em falha de comunicação
        if status == status_comm or status == "COMM_ERROR":
            stop_motors()
            print("PARADA SEGURA NO APPROACH: falha de comunicacao com OpenMV confirmada.")
            return False

        if status == status_no_tag or status == "NO_TAG" or raw == no_tag_val:
            stop_motors()
            if time.time() - last_seen > NO_TAG_TIMEOUT:
                print("Falha no APPROACH: perda persistente da tag.")
                return False
            sleep(0.05)
            continue

        decoded = decode_payload_int(raw)
        if not decoded or status == status_invalid or status == "INVALID":
            stop_motors()
            print("Payload inválido recebido.")
            if time.time() - last_seen > NO_TAG_TIMEOUT:
                print("Falha no APPROACH: payload inválido persistente.")
                return False
            sleep(0.05)
            continue

        tag_id, x_99, dist_cm, yaw_geom = decoded
        if tag_id != target_tag:
            stop_motors()
            if time.time() - last_seen > NO_TAG_TIMEOUT:
                print("Falha no APPROACH: ID inesperado persistente.")
                return False
            sleep(0.05)
            continue

        last_seen = time.time()

        if dist_cm <= dist_stop:
            stop_motors()
            print("TAG {} alcançada.".format(tag_id))
            sleep(0.5)
            return True

        deviation = x_99 - CENTER_X
        now = time.time()

        if dist_cm <= DIST_SLOW_THRESHOLD:
            curr_fwd = FWD_PWM_SLOW
            curr_arc = ARC_PWM_SLOW
            capture_pause = True
        else:
            curr_fwd = FWD_PWM_FAST
            curr_arc = ARC_PWM_FAST
            capture_pause = False

        if abs(deviation) <= DEADBAND_X:
            if capture_pause:
                stop_motors()
                sleep(0.06)
                # Leitura centralizada de estabilizacao no capture pause
                pause_reading = read_openmv_payload()
                if isinstance(pause_reading, tuple) and len(pause_reading) == 2:
                    p_status, p_raw = pause_reading
                elif pause_reading is None:
                    p_status, p_raw = status_comm, None
                elif pause_reading == no_tag_val or str(pause_reading).strip() == str(no_tag_val):
                    p_status, p_raw = status_no_tag, pause_reading
                else:
                    p_status, p_raw = globals().get("STATUS_VALID", "VALID"), pause_reading

                if p_status == status_comm or p_status == "COMM_ERROR":
                    stop_motors()
                    print("PARADA SEGURA NO APPROACH: falha de comunicacao no capture pause.")
                    return False

                # Se a leitura for INVALID, NO_TAG ou nao puder ser interpretada com seguranca,
                # nao continuar o avanco cego sem nova leitura valida
                if p_status in (status_no_tag, "NO_TAG", status_invalid, "INVALID") or p_raw is None:
                    stop_motors()
                    sleep(0.05)
                    continue

                p_decoded = decode_payload_int(p_raw)
                if not p_decoded or p_decoded[0] != target_tag:
                    stop_motors()
                    sleep(0.05)
                    continue

                last_seen = time.time()
                # 1. Utilizar os dados da segunda leitura como referencia atualizada
                tag_id, x_99, dist_cm, yaw_geom = p_decoded

                # 5. Se a distancia atingir o limite de parada, executar stop_motors() e retornar True
                if dist_cm <= dist_stop:
                    stop_motors()
                    print("TAG {} alcançada no capture pause.".format(tag_id))
                    sleep(0.5)
                    return True

                # 2. Reavaliar o desvio lateral X e 3. Reavaliar a distancia ate o objetivo
                deviation = x_99 - CENTER_X
                now = time.time()
                if dist_cm <= DIST_SLOW_THRESHOLD:
                    curr_fwd = FWD_PWM_SLOW
                    curr_arc = ARC_PWM_SLOW
                else:
                    curr_fwd = FWD_PWM_FAST
                    curr_arc = ARC_PWM_FAST

            # 6. Se houver desvio lateral (abs(deviation) > DEADBAND_X), nao continuar em linha reta;
            # avanca em linha reta somente se continuar alinhado dentro da zona morta
            if abs(deviation) <= DEADBAND_X:
                motorE.pwm(-curr_fwd)
                motorF.pwm(+curr_fwd)
                last_direction = 0
                sleep(0.05)
                continue

        if deviation > 0:
            if (last_direction != 1) or (now - last_tap > TAP_INTERVAL):
                stop_motors()
                motorE.pwm(-curr_arc)
                motorF.pwm(0)
                sleep(TAP_TIME)
                stop_motors()
                last_direction = 1
                last_tap = now
        else:
            if (last_direction != -1) or (now - last_tap > TAP_INTERVAL):
                stop_motors()
                motorE.pwm(0)
                motorF.pwm(curr_arc)
                sleep(TAP_TIME)
                stop_motors()
                last_direction = -1
                last_tap = now

        sleep(0.05)


def algorithm_align_imu(yaw_target):
    return retorna_yaw(yaw_target)

# ============================================================
# Estados da FSM
# ============================================================

def state_scan(tag_ids):
    return algorithm_scan(tag_ids)


def state_center(tag_id):
    return algorithm_center(tag_id)


def state_approach(tag_id, dist_stop):
    return algorithm_approach(tag_id, dist_stop)


def state_align_imu(yaw_target):
    print("=== ALIGN_IMU ===")
    return algorithm_align_imu(yaw_target)

def execute_mission_plan(yaw_ref):

    yaw_zero = yaw_ref

    # -------------------------------------------------------
    # Calcula os headings da missão
    # -------------------------------------------------------
    if LISTA_DE_RECENTER[0] == 4:
        yaw_recenter = yaw_zero + 90
    else:
        yaw_recenter = yaw_zero - 90

    if yaw_recenter > 180:
        yaw_recenter -= 360
    if yaw_recenter < -180:
        yaw_recenter += 360

    yaw_return = yaw_recenter + 180

    if yaw_return > 180:
        yaw_return -= 360
    if yaw_return < -180:
        yaw_return += 360

    # =======================================================
    # STATE_MAIN
    # =======================================================

    current_state = STATE_MAIN

    print("\n==========", current_state, "==========")

    if "set_openmv_mode" in globals():
        if not set_openmv_mode(globals().get("MODE_MAIN", 0)):
            print("Falha ao sincronizar MODO_MAIN com a OpenMV.")
            stop_motors()
            return False

    tag = state_scan(LISTA_DE_TAGS)
    if tag is None:
        print("Falha ao localizar a tag principal.")
        stop_motors()
        return False

    if not state_center(tag):
        stop_motors()
        return False

    if not state_approach(tag, DIST_STOP_MAIN):
        stop_motors()
        return False

    if not state_align_imu(yaw_zero):
        stop_motors()
        print("Falha no alinhamento IMU da etapa principal.")
        return False

    # -------------------------------------------------------
    # STATE_TRANSITION_RECENTER
    # -------------------------------------------------------
    
    current_state = STATE_TRANSITION_RECENTER

    print("\n==========", current_state, "==========")

    if not state_transition_recenter(yaw_zero, yaw_recenter):
        stop_motors()
        print("Falha no alinhamento IMU da transição para recentralização.")
        return False

    # =======================================================
    # STATE_RECENTER
    # =======================================================

    current_state = STATE_RECENTER

    print("\n==========", current_state, "==========")

    if "set_openmv_mode" in globals():
        if not set_openmv_mode(globals().get("MODE_RECENTER", 1)):
            print("Falha ao sincronizar MODO_RECENTER com a OpenMV.")
            stop_motors()
            return False

    tag = state_scan(LISTA_DE_RECENTER)
    if tag is None:
        print("Falha ao localizar a tag de recentralização.")
        stop_motors()
        return False

    if not state_center(tag):
        stop_motors()
        return False

    if not state_approach(tag, DIST_STOP_RECENTER):
        stop_motors()
        return False

    if not state_align_imu(yaw_recenter):
        stop_motors()
        print("Falha no alinhamento IMU da etapa de recentralização.")
        return False

    # -------------------------------------------------------
    # STATE_TRANSITION_RETURN
    # -------------------------------------------------------
    
    current_state = STATE_TRANSITION_RETURN

    print("\n==========", current_state, "==========")

    if not state_transition_return(yaw_return):
        stop_motors()
        print("Falha no alinhamento IMU da transição para retorno.")
        return False

    # =======================================================
    # STATE_RETURN
    # =======================================================
    
    current_state = STATE_RETURN

    print("\n==========", current_state, "==========")

    if "set_openmv_mode" in globals():
        if not set_openmv_mode(globals().get("MODE_RETURN", 2)):
            print("Falha ao sincronizar MODO_RETURN com a OpenMV.")
            stop_motors()
            return False

    tag = state_scan([0])
    if tag is None:
        print("Falha ao localizar a Tag 0.")
        stop_motors()
        return False

    if not state_center(tag):
        stop_motors()
        return False

    if not state_approach(tag, DIST_STOP_RETURN):
        stop_motors()
        return False

    if not state_align_imu(yaw_return):
        stop_motors()
        print("Falha no alinhamento IMU da etapa de retorno.")
        return False

    current_state = STATE_END

    stop_motors()

    print("\n==========", current_state, "==========")
    print("MISSÃO CONCLUÍDA")
    return True

# ============================================================
# Programa principal
# ============================================================

if __name__ == "__main__":
    if port is not None and hub is not None:
        status, first = read_openmv_payload()
        if status == STATUS_COMM_ERROR:
            print("FALHA INICIAL: Comunicacao com OpenMV nao estabelecida.")
            try:
                hub.status.light(hub.status.RED)
            except:
                pass
            stop_motors()
            sys.exit()

        # Sincronização inicial do MODO_MAIN
        if not set_openmv_mode(MODE_MAIN):
            print("FALHA INICIAL: Nao foi possivel inicializar MODO_MAIN.")
            try:
                hub.status.light(hub.status.RED)
            except:
                pass
            stop_motors()
            sys.exit()

        # ================================================
        # Referência inicial do giroscópio
        # ================================================

        yaw_ref = hub.motion.yaw_pitch_roll()[0]

        print("Yaw inicial:", yaw_ref)

        print("Modo de missão baseado em objetivos de navegação")
        print("Tag alvo:", LISTA_DE_TAGS)

        for _ in [0]:
            execute_mission_plan(yaw_ref)

        stop_motors()
