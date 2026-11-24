# ----------------------------------------------------------
# 1 tag apenas
# ----------------------------------------------------------

from hub import port
from time import sleep
import time
import hub
import sys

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
# (Aqui continua o seu código original de inicialização de motores, sensores, etc.)
openmv = port.B.device
motorE = port.E.motor
motorF = port.F.motor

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

def read_openmv_payload():
    try:
        data = openmv.get()
        return data[0] if data else NO_TAG_VALUE
    except Exception as exc:
        print("Falha ao ler payload da OpenMV:", exc)
        return NO_TAG_VALUE

# ============================================================
# Funções básicas
# ============================================================

def stop_motors():
    motorE.brake()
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
    search_start_ms = None
    
    while True:
        if search_start_ms is None:
            search_start_ms = time.ticks_ms()
        
        tapaogiro()

        raw = read_openmv_payload()
        decoded = decode_payload_int(raw)

        if raw == NO_TAG_VALUE or decoded is None or (decoded and decoded[0] not in tag_ids):
            elapsed = time.ticks_diff(time.ticks_ms(), search_start_ms)
            if elapsed >= TAPAO_TIMEOUT_MS:
                stop_motors()
                return None
            sleep(INTERVALO_TAPAO)
            continue

        return decoded[0]


def algorithm_center(tag_id):
    centraliza_inicio = time.ticks_ms()
    last_print_ms = None

    print("=== CENTRALIZAÇÃO ===")

    while True:
        if time.ticks_diff(time.ticks_ms(), centraliza_inicio) > 5000:
            stop_motors()
            print("Timeout da centralização.")
            print("Retornando ao SCAN...")
            return False

        raw = read_openmv_payload()
        is_lost = False

        if raw == NO_TAG_VALUE:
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
    last_seen = time.time()
    last_direction = 0
    last_tap = time.time()

    while True:
        raw = read_openmv_payload()

        if raw == NO_TAG_VALUE:
            stop_motors()
            if time.time() - last_seen > NO_TAG_TIMEOUT:
                print("Falha no APPROACH: perda persistente da tag.")
                return False
            sleep(0.05)
            continue

        decoded = decode_payload_int(raw)
        if not decoded:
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
                try:
                    _ = openmv.get()
                except Exception as exc:
                    print("Falha ao limpar payload da OpenMV:", exc)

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

try:
    first = openmv.get()
    if not first or first[0] is None:
        raise Exception("sem comunicação")
except:
    hub.status.light(hub.status.RED)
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