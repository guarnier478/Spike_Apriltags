# ----------------------------------------------------------
# OpenMV_yaw_SYNC_INT32_v3.py
# Envio compatível com LEGO SPIKE Legacy via LPF2 (modo Int32)
# Payload fixo de 7 dígitos: IIXXDDY
# Exemplo: 0515305 → ID=05, X=15, Dist=30cm, Y=9
# Ausência de tag: 9999999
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

ALPHA = 0.2
# @label: Alpha (Suavização)
# @group: OpenMV
# @type: float
# @min: 0.0
# @max: 1.0
# @description:
# Fator de suavização (filtro AMCL-like) para a orientação yaw.
# Valores menores suavizam mais, porém aumentam o atraso.

TAG_REAL_SIZE_CM = 5.8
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

# --- LPF2 setup ---
modes = [LPF2.mode('int32', type=LPF2.DATA32)]  # transmissão numérica
lpf2 = LPF2.LPF2(3, 'P4', 'P5', modes, LPF2.SPIKE_Ultrasonic, timer=4, freq=5)
lpf2.initialize()

# --- Configuração das tags ---
TAG_FAMILY = image.TAG36H11

VALID_IDS = [TAG_ALVO]

NO_TAG_VALUE = 9999999
DEBUG_FPS = True

# --- AMCL-like ---
yaw_deg_smooth = 0.0

# --- Calibração da distância ---
DIST_K = TAG_REAL_SIZE_CM * FOCAL_PX

clock = time.clock()
last_print_time = time.ticks_ms()

# ==========================================================
# NOVA FUNÇÃO yaw_geom_digit_from_rect() - lógica exponencial
# ==========================================================
def yaw_geom_digit_from_rect(rect):
    """
    Calcula Y (yaw) como (2 * h / w) ** k, saturado entre 0 e 9.
    - k = 2.5 define a sensibilidade.
    - Y = 2 indica perpendicularidade.
    - Y = 9 indica grande inclinação.
    """
    if not rect or len(rect) < 4:
        return 5  # valor neutro se falhar

    w = rect[2]
    h = rect[3]
    if w <= 0:
        w = 1  # evita divisão por zero

    k = 2.5  # fator exponencial calibrado
    Y_raw = 2 * ((h / w) ** k)

    if Y_raw > 9:
        Y_raw = 9
    elif Y_raw < 0:
        Y_raw = 0

    Y_int = int(round(Y_raw))
    print("Y_raw: {:.2f} | Y_int: {}".format(Y_raw, Y_int))  # debug na IDE
    return Y_int
# ==========================================================

def deg_from_digit(Y):
    return (Y - 5) * (45.0 / 5.0)

def digit_from_deg(yaw_deg):
    y = 5 + (yaw_deg * (5.0 / 45.0))
    return max(0, min(9, int(round(y))))

# ----------------------------------------------------------
# Loop principal
# ----------------------------------------------------------
while True:
    try:
        clock.tick()
        fps = clock.fps()
        img = sensor.snapshot()
        tags = img.find_apriltags(fx=f_x, fy=f_y, cx=c_x, cy=c_y, families=TAG_FAMILY)

        # 1. Primeiro, vamos tentar encontrar a tag que é o seu TAG_ALVO atual
        target_tag_obj = None
        for tag in tags:
            if abs(tag.id) == TAG_ALVO:
                target_tag_obj = tag
                break # Encontrou o alvo principal! Pode parar de procurar na lista.

        # 2. Se encontrou a tag alvo, processa ela. Se não, o robô vai ignorar as outras.
        if target_tag_obj is not len(tags) and target_tag_obj is not None:
            tag = target_tag_obj
            rect = tag.rect
            
            if rect and len(rect) >= 4:
                tag_found = True
                cx = int(tag.cx)
                cx = max(0, min(320, cx))

                w = rect[2]
                if w > 1:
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
                    payload_str = "%02d%02d%02d%d" % (abs(tag.id), x_99, z_cm, Y_amcl)
                    payload_str = ("0000000" + payload_str)[-7:]
                    payload_int = int(payload_str)

                    # --- Print de Debug ---
                    now = time.ticks_ms()
                    if time.ticks_diff(now, last_print_time) > 300:
                        print("FPS:{:.1f} | ID:{} TARGET! | X:{} | Dist:{}cm".format(fps, tag.id, x_99, z_cm))
                        last_print_time = now

            break  # processa apenas a primeira tag válida

        # --- Nenhuma tag detectada ---
        if not tag_found:
            payload_int = NO_TAG_VALUE
            print("FPS:{:.1f} | Nenhuma tag detectada".format(fps))

        # --- Envio ao hub como Int32 ---
        try:
            if lpf2.connected:
                lpf2.load_payload('Int32', payload_int)
            else:
                lpf2.sendTimer.callback(None)
                lpf2.initialize()
        except Exception:
            pass

        time.sleep_ms(100)

    except Exception as e:
        print("Erro no loop:", e)
        time.sleep_ms(200)
