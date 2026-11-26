import machine
import pyb
import struct
import utime

try:
    import micropython
except ImportError:
    class _MicropythonFallback(object):
        @staticmethod
        def schedule(function, argument):
            function(argument)

    micropython = _MicropythonFallback()


BYTE_NACK = 0x02
BYTE_ACK = 0x04

CMD_Type = 0x40
CMD_Select = 0x43
CMD_Mode = 0x49
CMD_Baud = 0x52
CMD_Vers = 0x5F
CMD_ModeInfo = 0x80
CMD_Data = 0xC0

CMD_TYPE = CMD_Type
CMD_SELECT = CMD_Select
CMD_MODES = CMD_Mode
CMD_BAUD = CMD_Baud
CMD_VERSION = CMD_Vers
CMD_MODE_INFO = CMD_ModeInfo
CMD_DATA = CMD_Data
CMD_LLL_SHIFT = 3

NAME, RAW, Pct, SI, SYM, FCT, FMT = 0, 1, 2, 3, 4, 5, 0x80
PCT = Pct
DATA8, DATA16, DATA32, DATAF = 0, 1, 2, 3
ABSOLUTE, RELATIVE, DISCRETE = 16, 8, 4
WeDo_Ultrasonic, SPIKE_Color, SPIKE_Ultrasonic = 35, 61, 62
Ev3_Utrasonic = 34

INT32_FORMAT = '<l'

INT32_MODE = [
    'INT32',
    [1, DATA32, 3, 0],
    [0, 100],
    [0, 100],
    [0, 100],
    '',
    [ABSOLUTE, 0],
    True,
]


def mode(
    name,
    size=1,
    type=DATA32,
    format='3.0',
    raw=None,
    percent=None,
    SI=None,
    symbol='',
    functionmap=None,
    view=True
):
    figures, decimals = format.split('.')
    if raw is None:
        raw = [0, 100]
    if percent is None:
        percent = [0, 100]
    if SI is None:
        SI = [0, 100]
    if functionmap is None:
        functionmap = [ABSOLUTE, 0]
    return [
        name,
        [size, type, int(figures), int(decimals)],
        raw,
        percent,
        SI,
        symbol,
        functionmap,
        view,
    ]


class ProtocolPacket(object):
    """Builds complete LPF2 frames and calculates their XOR checksums."""

    @staticmethod
    def checksum(body):
        result = 0
        for byte in body:
            result ^= byte
        return result ^ 0xFF

    @staticmethod
    def seal(body):
        packet = bytearray(body)
        packet.append(ProtocolPacket.checksum(packet))
        return packet

    @staticmethod
    def sensor(sensor_type):
        return ProtocolPacket.seal(bytearray([CMD_Type, sensor_type & 0xFF]))

    @staticmethod
    def baud(baudrate):
        body = bytearray([CMD_Baud])
        body += baudrate.to_bytes(4, 'little')
        return ProtocolPacket.seal(body)

    @staticmethod
    def version(hardware, software):
        body = bytearray([CMD_Vers])
        body += hardware.to_bytes(4, 'big')
        body += software.to_bytes(4, 'big')
        return ProtocolPacket.seal(body)

    @staticmethod
    def mode_list(descriptors):
        if not descriptors:
            raise ValueError('modes must contain at least one descriptor')

        visible = 0
        for descriptor in descriptors:
            if descriptor[7]:
                visible += 1
        body = bytearray([
            CMD_Mode,
            (len(descriptors) - 1) & 0xFF,
            (visible - 1) & 0xFF,
        ])
        return ProtocolPacket.seal(body)

    @staticmethod
    def text(text, mode_number, section):
        if isinstance(text, str):
            text = text.encode('utf-8')
        if not isinstance(text, (bytes, bytearray)):
            raise ValueError('text must be str or bytes')

        text = bytes(text)

        if len(text) > 16:
            raise ValueError('LPF2 text fields are limited to 16 bytes')

        power = 0
        while (1 << power) < len(text):
            power += 1

        padded_size = 1 << power

        body = bytearray([section]) + text
        body += bytearray([0] * (padded_size - len(text)))

        header = CMD_ModeInfo | (power << CMD_LLL_SHIFT) | (mode_number & 0x07)

        return ProtocolPacket.seal(bytearray([header]) + body)

    @staticmethod
    def range(values, mode_number, range_type):
        if not isinstance(values, (list, tuple)) or len(values) != 2:
            raise ValueError('range must contain exactly two values')
        body = bytearray([
            CMD_ModeInfo | (3 << CMD_LLL_SHIFT) | (mode_number & 0x07),
            range_type,
        ])
        body += struct.pack('<f', values[0])
        body += struct.pack('<f', values[1])
        return ProtocolPacket.seal(body)

    @staticmethod
    def function_map(values, mode_number):
        if not isinstance(values, (list, tuple)) or len(values) != 2:
            raise ValueError('functionmap must contain exactly two values')
        body = bytearray([
            CMD_ModeInfo | (1 << CMD_LLL_SHIFT) | (mode_number & 0x07),
            FCT,
            values[0] & 0xFF,
            values[1] & 0xFF,
        ])
        return ProtocolPacket.seal(body)

    @staticmethod
    def format_descriptor(values, mode_number):
        if not isinstance(values, (list, tuple)) or len(values) != 4:
            raise ValueError('format descriptor must contain four values')
        body = bytearray([
            CMD_ModeInfo | (2 << CMD_LLL_SHIFT) | (mode_number & 0x07),
            FMT,
            values[0] & 0xFF,
            values[1] & 0xFF,
            values[2] & 0xFF,
            values[3] & 0xFF,
        ])
        return ProtocolPacket.seal(body)


class InboundState(object):
    IDLE = 0
    MODE_INDEX = 1
    MODE_CHECKSUM = 2
    TEXT_PREFIX_A = 3
    TEXT_PREFIX_B = 4
    TEXT_HEADER = 5
    TEXT_DATA = 6
    TEXT_CHECKSUM = 7
    INFO_BYTE = 8
    INFO_CHECKSUM = 9


class InboundParser(object):
    """Stateful, incremental parser for hub-to-device LPF2 messages."""

    def __init__(self, owner):
        self.owner = owner
        self.state = InboundState.IDLE
        self.selected_mode = 0
        self.text_checksum = 0
        self.text_remaining = 0
        self.text_header = 0
        self.text_received = 0
        self.text_size = 0
        self.info_byte = 0
        self.text_buffer = bytearray([0] * 16)

    def reset(self):
        self.state = InboundState.IDLE
        self.selected_mode = 0
        self.text_checksum = 0
        self.text_remaining = 0
        self.text_header = 0
        self.text_received = 0
        self.text_size = 0
        self.info_byte = 0

    def pump(self):
        while True:
            try:
                byte = self.owner.uart.readchar()
            except (AttributeError, OSError):
                self.reset()
                return
            if byte < 0:
                return
            self.consume(byte)

    def consume(self, byte):
        if byte < 0 or byte > 255:
            self.reset()
            return

        if self.state == InboundState.IDLE:
            if byte == CMD_Select:
                self.state = InboundState.MODE_INDEX
            elif byte == 0x46:
                self.state = InboundState.TEXT_PREFIX_A
            elif byte == 0x4C:
                self.state = InboundState.INFO_BYTE
            return

        if self.state == InboundState.MODE_INDEX:
            self.selected_mode = byte
            self.state = InboundState.MODE_CHECKSUM
            return

        if self.state == InboundState.MODE_CHECKSUM:
            expected = 0xFF ^ CMD_Select ^ self.selected_mode
            if byte == expected:
                self.owner.current_mode = self.selected_mode & 0x07
            self.reset()
            return

        if self.state == InboundState.TEXT_PREFIX_A:
            if byte != 0:
                self.reset()
            else:
                self.text_checksum = 0xFF ^ 0
                self.state = InboundState.TEXT_PREFIX_B
            return

        if self.state == InboundState.TEXT_PREFIX_B:
            if byte != 0xB9:
                self.reset()
            else:
                self.text_checksum ^= 0xB9
                self.state = InboundState.TEXT_HEADER
            return

        if self.state == InboundState.TEXT_HEADER:
            power = (byte & 0x38) >> CMD_LLL_SHIFT
            size = 1 << power
            if power > 4 or size > 16:
                self.reset()
                return
            self.text_header = byte
            self.text_checksum ^= byte
            self.text_remaining = size
            self.text_received = 0
            self.text_size = size
            for index in range(16):
                self.text_buffer[index] = 0
            self.state = InboundState.TEXT_DATA
            return

        if self.state == InboundState.TEXT_DATA:
            self.text_buffer[self.text_received] = byte
            self.text_received += 1
            self.text_checksum ^= byte
            self.text_remaining -= 1
            if self.text_remaining == 0:
                self.state = InboundState.TEXT_CHECKSUM
            return

        if self.state == InboundState.TEXT_CHECKSUM:
            if byte == self.text_checksum:
                for index in range(len(self.owner.textBuffer)):
                    self.owner.textBuffer[index] = 0x20
                copied = min(self.text_size, len(self.owner.textBuffer))
                for index in range(copied):
                    self.owner.textBuffer[index] = self.text_buffer[index]
            self.reset()
            return

        if self.state == InboundState.INFO_BYTE:
            self.info_byte = byte
            self.state = InboundState.INFO_CHECKSUM
            return

        if self.state == InboundState.INFO_CHECKSUM:
            if byte == (0xFF ^ 0x4C ^ self.info_byte):
                pass
            self.reset()


class LPF2(object):
    def __init__(
        self,
        uartChannel,
        txPin,
        rxPin,
        modes=None,
        type=SPIKE_Ultrasonic,
        timer=4,
        freq=5
    ):
        if modes is None:
            modes = [INT32_MODE]

        self.txPin = txPin
        self.rxPin = rxPin
        self.uart = machine.UART(uartChannel)
        self.txTimer = timer
        self.modes = modes
        self.current_mode = 0
        self.type = type
        self.connected = False
        self.freq = freq

        self.textBuffer = bytearray(b'                ')
        self._inbound = InboundParser(self)

        self.payload = bytearray([CMD_Data | (2 << CMD_LLL_SHIFT), 0, 0, 0, 0, 0])
        self._update_payload(0)

        self._schedule_pending = False
        self._scheduled_process = self._processPeriodic
        self._timer_wake = self._schedulePeriodic
        self.sendTimer = None

    def _update_payload(self, value):
        if not isinstance(value, int):
            raise ValueError('Int32 payload must be an integer')
        if value < -2147483648 or value > 2147483647:
            raise ValueError('Int32 payload outside signed 32-bit range')

        try:
            struct.pack_into(INT32_FORMAT, self.payload, 1, value)
        except AttributeError:
            unsigned = value & 0xFFFFFFFF
            self.payload[1] = unsigned & 0xFF
            self.payload[2] = (unsigned >> 8) & 0xFF
            self.payload[3] = (unsigned >> 16) & 0xFF
            self.payload[4] = (unsigned >> 24) & 0xFF

        self.payload[0] = (
            CMD_Data |
            (2 << CMD_LLL_SHIFT) |
            (self.current_mode & 0x07)
        )
        checksum = 0
        checksum ^= self.payload[0]
        checksum ^= self.payload[1]
        checksum ^= self.payload[2]
        checksum ^= self.payload[3]
        checksum ^= self.payload[4]
        self.payload[5] = checksum ^ 0xFF

    def load_payload(self, type, array):
        if type != 'Int32':
            raise ValueError('this experiment accepts only Int32 payloads')
        self._update_payload(array)

    def hubCallback(self, timerInfo):
        self._processPeriodic(timerInfo)

    def _schedulePeriodic(self, timerInfo):
        if self._schedule_pending:
            return
        self._schedule_pending = True
        try:
            micropython.schedule(
                self._scheduled_process,
                None,
            )
        except RuntimeError:
            self._schedule_pending = False

    def _processPeriodic(self, argument):
        self._schedule_pending = False
        if not self.connected:
            return

        self._inbound.pump()
        try:
            written = self.writeIt(self.payload)
        except (AttributeError, OSError):
            written = 0
        if not written:
            self.connected = False

    def writeIt(self, array):
        return self.uart.write(array)

    def waitFor(self, char, timeout=2):
        start = utime.time()
        while (utime.time() - start) < timeout:
            utime.sleep_ms(5)
            if self.uart.any() <= 0:
                continue
            while self.uart.any() > 0:
                received = self.uart.readchar()
                if received == ord(char):
                    return True
        return False

    def addChksm(self, array):
        packet = bytearray(array)
        packet.append(ProtocolPacket.checksum(packet))
        return packet

    def init(self):
        self.tx = machine.Pin(self.txPin, machine.Pin.OUT)
        self.rx = machine.Pin(self.rxPin, machine.Pin.IN)
        self.tx.value(0)
        utime.sleep_ms(500)
        self.tx.value(1)
        self.uart.init(baudrate=2400, bits=8, parity=None, stop=1)
        self.writeIt(b'\x00')

    def close(self):
        if self.sendTimer is not None:
            try:
                self.sendTimer.callback(None)
            except (AttributeError, OSError):
                pass
            try:
                self.sendTimer.deinit()
            except (AttributeError, OSError):
                pass
            self.sendTimer = None
        try:
            self.uart.deinit()
        except (AttributeError, OSError):
            pass
        self.connected = False

    def setType(self, sensorType):
        return ProtocolPacket.sensor(sensorType)

    def defineBaud(self, baud):
        return ProtocolPacket.baud(baud)

    def defineVers(self, hardware, software):
        return ProtocolPacket.version(hardware, software)

    def padString(self, string, num, startNum):
        if isinstance(string, str):
            string = string.encode('utf-8')
        if not isinstance(string, (bytes, bytearray)):
            raise ValueError('mode text must be str or bytes')
        return ProtocolPacket.text(
            bytes(string),
            num,
            startNum,
        )

    def buildFunctMap(self, mode, num, Type):
        return ProtocolPacket.function_map(mode, num)

    def buildFormat(self, mode, num, Type):
        return ProtocolPacket.format_descriptor(mode, num)

    def buildRange(self, settings, num, rangeType):
        return ProtocolPacket.range(settings, num, rangeType)

    def defineModes(self, modes):
        return ProtocolPacket.mode_list(modes)

    def setupMode(self, descriptor, num):
        self.writeIt(self.padString(descriptor[0], num, NAME))
        self.writeIt(self.buildRange(descriptor[2], num, RAW))
        self.writeIt(self.buildRange(descriptor[3], num, Pct))
        self.writeIt(self.buildRange(descriptor[4], num, SI))
        self.writeIt(self.padString(descriptor[5], num, SYM))
        self.writeIt(self.buildFunctMap(descriptor[6], num, FCT))
        self.writeIt(self.buildFormat(descriptor[1], num, FMT))

    def initialize(self):
        self.connected = False
        if self.sendTimer is not None:
            self.close()
        try:
            self.sendTimer = pyb.Timer(
                self.txTimer,
                freq=self.freq,
                hard=False,
            )
        except TypeError:
            self.sendTimer = pyb.Timer(
                self.txTimer,
                freq=self.freq,
            )
        self.init()
        self.writeIt(self.setType(self.type))
        self.writeIt(self.defineModes(self.modes))
        self.writeIt(self.defineBaud(115200))
        self.writeIt(self.defineVers(2, 2))

        mode_number = len(self.modes) - 1
        for descriptor in reversed(self.modes):
            self.setupMode(descriptor, mode_number)
            mode_number -= 1
            utime.sleep_ms(5)

        self.writeIt(bytearray([BYTE_ACK]))
        self.connected = self.waitFor(b'\x04')

        self.uart.deinit()
        if self.connected:
            tx = machine.Pin(self.txPin, machine.Pin.OUT)
            tx.value(0)
            utime.sleep_ms(10)
            self.uart.init(baudrate=115200, bits=8, parity=None, stop=1)
            self._update_payload(0)
            self.sendTimer.callback(self._timer_wake)
        return