# ----------------------------------------------------------
# OpenMV_yaw_SYNC_INT32_v4.py
# Envio compatível com LEGO SPIKE Legacy via LPF2 (modo Int32)
# Sincronização determinística de fase via CMD_SELECT (modos 0, 1, 2)
# Payload fixo de 7 dígitos: IIXXDDY
# Ausência de tag ou modo inválido: 9999999
# ----------------------------------------------------------

import sensor, image, time, micropython, LPF2
micropython.alloc_emergency_exception_buf(200)

# ==========================================================
# CONFIGURAÇÃO DO EXPERIMENTO
# ==========================================================
TAG_ALVO = 3
# @label: Tag alvo (Sub-missão 1)
# @group: Missão Pedagógica
# @type: choice
# @options: 1, 2, 3
# @description:
# Define qual AprilTag será o alvo sincronizado da primeira etapa da missão.

TAG_RECENTER = 5
# @label: Tag alvo (Sub-missão 2)
# @group: Missão Pedagógica
# @type: choice
# @options: 4, 5
# @description:
# Define qual AprilTag será o alvo sincronizado da etapa de recentralização.

ALPHA = 0.2
# @label: Alpha (Suavização)
# @group: OpenMV
# @type: float
# @min: 0.0
# @max: 1.0
# @description:
# Fator de suavização (filtro AMCL-like) para a orientação yaw.
# Valores menores suavizam mais, porém aumentam o atraso.

TAG_REAL_SIZE_CM = 5.0
# @label: Tamanho real da tag
# @group: Calibração
# @type: float
# @unit: cm
# @description:
# Largura real do quadrado externo da AprilTag em centímetros.

# ==========================================================

# --- Inicialização da câmera ---
sensor.reset()
sensor.set_pixformat(sensor.GRAYSCALE)
sensor.set_framesize(sensor.QVGA)
sensor.skip_frames(time=2000)
sensor.set_auto_gain(True)
sensor.set_auto_whitebal(False)

# --- Parâmetros óticos ---
f_x, f_y = 250, 250
c_x, c_y = 160, 120
FOCAL_PX = 250

# --- LPF2 setup (3 modos Int32: 0=Main, 1=Recenter, 2=Return) ---
modes = [
    LPF2.mode('mode0', type=LPF2.DATA32),
    LPF2.mode('mode1', type=LPF2.DATA32),
    LPF2.mode('mode2', type=LPF2.DATA32),
]
lpf2 = None


def initialize_lpf2():
    global lpf2
    try:
        if lpf2 is None:
            lpf2 = LPF2.LPF2(
                3, 'P4', 'P5', modes,
                LPF2.SPIKE_Ultrasonic, timer=4, freq=20
            )
        lpf2.initialize()
        print("LPF2 inicializado com 3 modos.")
        return True
    except Exception as exc:
        print("Falha ao inicializar LPF2:", exc)
        lpf2 = None
        return False


initialize_lpf2()

# --- Configuração das tags e mapeamento estrito de fase ---
TAG_FAMILY = image.TAG36H11
NO_TAG_VALUE = 9999999

STAGE_TARGETS = {
    0: TAG_ALVO,
    1: TAG_RECENTER,
    2: 0,
}

# --- AMCL-like ---
yaw_deg_smooth = 0.0

# --- Calibração da distância ---
DIST_K = TAG_REAL_SIZE_CM * FOCAL_PX

clock = time.clock()
last_print_time = time.ticks_ms()


def yaw_geom_digit_from_rect(rect):
    if not rect or len(rect) < 4:
        return 5

    w = rect[2]
    h = rect[3]
    if w <= 0:
        w = 1

    k = 2.5
    Y_raw = 2 * ((h / w) ** k)

    if Y_raw > 9:
        Y_raw = 9
    elif Y_raw < 0:
        Y_raw = 0

    Y_int = int(round(Y_raw))
    return Y_int


def deg_from_digit(Y):
    return (Y - 5) * (45.0 / 5.0)


def digit_from_deg(yaw_deg):
    y = 5 + (yaw_deg * (5.0 / 45.0))
    return max(0, min(9, int(round(y))))


def resolve_expected_id(current_mode, stage_targets=STAGE_TARGETS):
    if current_mode not in stage_targets:
        return None
    return stage_targets[current_mode]


def select_target_tag(tags, expected_id):
    """
    Selecao estrita por objetivo vigente:
    - Aceita somente deteccoes cujo ID corresponda a expected_id.
    - Ignora tags de outras etapas (zero fallback).
    - Valida geometria (rect com largura e altura validas).
    - Seleciona a deteccao de maior area valida.
    """
    if expected_id is None:
        return None

    best_tag = None
    best_area = 0

    for tag in tags:
        if abs(tag.id) == expected_id:
            rect = getattr(tag, "rect", None)
            if rect and len(rect) >= 4 and rect[2] > 1 and rect[3] > 1:
                area = rect[2] * rect[3]
                if area > best_area:
                    best_area = area
                    best_tag = tag

    return best_tag


# ----------------------------------------------------------
# Loop principal
# ----------------------------------------------------------
while True:
    try:
        clock.tick()
        fps = clock.fps()
        img = sensor.snapshot()
        tags = img.find_apriltags(fx=f_x, fy=f_y, cx=c_x, cy=c_y, families=TAG_FAMILY)

        tag_found = False
        payload_int = NO_TAG_VALUE

        is_connected = bool(lpf2 is not None and getattr(lpf2, "connected", False))
        current_mode = getattr(lpf2, "current_mode", None) if is_connected else None
        expected_id = resolve_expected_id(current_mode) if is_connected else None

        target_tag_obj = select_target_tag(tags, expected_id)

        if target_tag_obj is not None:
            rect = target_tag_obj.rect
            if rect and len(rect) >= 4:
                w = rect[2]
                if w > 1:
                    tag_found = True
                    cx = int(target_tag_obj.cx)
                    cx = max(0, min(319, cx))

                    # --- Distância estimada (cm) ---
                    z_cm = int(DIST_K / w)
                    z_cm = max(0, min(99, z_cm))

                    # --- Yaw quantizado ---
                    Y_geom = yaw_geom_digit_from_rect(rect)
                    yaw_now_deg = deg_from_digit(Y_geom)
                    yaw_deg_smooth = ALPHA * yaw_now_deg + (1.0 - ALPHA) * yaw_deg_smooth
                    Y_amcl = digit_from_deg(yaw_deg_smooth)

                    # --- Varredura X normalizada 0–99 ---
                    x_99 = int((cx / 320.0) * 99)
                    x_99 = max(0, min(99, x_99))

                    # --- Montagem do payload fixo ---
                    payload_str = "%02d%02d%02d%d" % (
                        abs(target_tag_obj.id), x_99, z_cm, Y_amcl
                    )
                    payload_str = ("0000000" + payload_str)[-7:]
                    payload_int = int(payload_str)

                    # --- Print de Debug ---
                    now = time.ticks_ms()
                    if time.ticks_diff(now, last_print_time) > 300:
                        print("FPS:{:.1f} | M:{} | ID:{} TARGET! | X:{} | Dist:{}cm".format(
                            fps, current_mode, target_tag_obj.id, x_99, z_cm
                        ))
                        last_print_time = now

        if not tag_found:
            now = time.ticks_ms()
            if time.ticks_diff(now, last_print_time) > 300:
                print("FPS:{:.1f} | M:{} | Esp:{} | Nenhuma tag alvo".format(
                    fps, current_mode, expected_id
                ))
                last_print_time = now

        # --- Envio ao hub como Int32 ---
        try:
            if lpf2 is not None and hasattr(lpf2, "connected") and lpf2.connected:
                lpf2.load_payload('Int32', payload_int)
            else:
                send_timer = getattr(lpf2, "sendTimer", None) if lpf2 is not None else None
                callback = getattr(send_timer, "callback", None) if send_timer is not None else None
                if callback is not None:
                    callback(None)
                initialize_lpf2()
        except Exception as exc:
            print("Falha no envio LPF2:", exc)
            initialize_lpf2()

        time.sleep_ms(15)

    except Exception as e:
        print("Erro no loop:", e)
        time.sleep_ms(200)
