import machine
import pyb
import struct
import utime

try:
    import micropython
    HAS_SCHEDULE = True
except ImportError:
    HAS_SCHEDULE = False


BYTE_NACK = 0x02
BYTE_ACK = 0x04

CMD_TYPE = 0x40
CMD_SELECT = 0x43
CMD_MODES = 0x49
CMD_BAUD = 0x52
CMD_VERSION = 0x5F
CMD_MODE_INFO = 0x80
CMD_DATA = 0xC0
CMD_MODES = 0x49

CMD_LLL_SHIFT = 3

NAME = 0x00
RAW = 0x01
PCT = 0x02
Pct = PCT
SI = 0x03
SYM = 0x04
FCT = 0x05
FMT = 0x80

DATA32 = 2
ABSOLUTE = 16

SPIKE_Ultrasonic = 62

INT32_SIZE = 4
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


def xor_checksum(body):
    checksum = 0
    for byte in body:
        checksum ^= byte
    return checksum ^ 0xFF


def seal(body):
    packet = bytearray(body)
    packet.append(xor_checksum(packet))
    return packet


class HubReceiver(object):
    IDLE = 0
    MODE_INDEX = 1
    MODE_CHECKSUM = 2
    TEXT_PREFIX_ZERO = 3
    TEXT_PREFIX_B9 = 4
    TEXT_HEADER = 5
    TEXT_DATA = 6
    TEXT_CHECKSUM = 7
    INFO_VALUE = 8
    INFO_CHECKSUM = 9

    def __init__(self, owner):
        self.owner = owner
        self.state = self.IDLE
        self.selected_mode = 0
        self.running_checksum = 0
        self.text_remaining = 0
        self.text_received = 0
        self.info_value = 0
        self.text_buffer = bytearray([0] * 16)

    def reset(self):
        self.state = self.IDLE
        self.selected_mode = 0
        self.running_checksum = 0
        self.text_remaining = 0
        self.text_received = 0
        self.info_value = 0

    def recover(self, byte):
        self.reset()
        if byte == CMD_SELECT:
            self.state = self.MODE_INDEX
        elif byte == 0x46:
            self.state = self.TEXT_PREFIX_ZERO
        elif byte == 0x4C:
            self.state = self.INFO_VALUE

    def pump(self):
        while True:
            try:
                byte = self.owner.uart.readchar()
            except (AttributeError, OSError):
                return
            if byte < 0:
                return
            self.consume(byte)

    def consume(self, byte):
        if byte < 0 or byte > 255:
            self.reset()
            return

        if self.state == self.IDLE:
            if byte == CMD_SELECT:
                self.state = self.MODE_INDEX
            elif byte == 0x46:
                self.state = self.TEXT_PREFIX_ZERO
            elif byte == 0x4C:
                self.state = self.INFO_VALUE
            return

        if self.state == self.MODE_INDEX:
            self.selected_mode = byte
            self.state = self.MODE_CHECKSUM
            return

        if self.state == self.MODE_CHECKSUM:
            expected = 0xFF ^ CMD_SELECT ^ self.selected_mode
            if byte == expected:
                self.owner.current_mode = self.selected_mode & 0x07
                self.reset()
            else:
                self.recover(byte)
            return

        if self.state == self.TEXT_PREFIX_ZERO:
            if byte == 0:
                self.running_checksum = 0xFF ^ 0
                self.state = self.TEXT_PREFIX_B9
            else:
                self.recover(byte)
            return

        if self.state == self.TEXT_PREFIX_B9:
            if byte == 0xB9:
                self.running_checksum ^= 0xB9
                self.state = self.TEXT_HEADER
            else:
                self.recover(byte)
            return

        if self.state == self.TEXT_HEADER:
            power = (byte & 0x38) >> CMD_LLL_SHIFT
            size = 1 << power
            if power > 4 or size > 16:
                self.recover(byte)
                return
            self.running_checksum ^= byte
            self.text_remaining = size
            self.text_received = 0
            for index in range(16):
                self.text_buffer[index] = 0
            self.state = self.TEXT_DATA
            return

        if self.state == self.TEXT_DATA:
            self.text_buffer[self.text_received] = byte
            self.text_received += 1
            self.running_checksum ^= byte
            self.text_remaining -= 1
            if self.text_remaining == 0:
                self.state = self.TEXT_CHECKSUM
            return

        if self.state == self.TEXT_CHECKSUM:
            if byte == self.running_checksum:
                for index in range(len(self.owner.textBuffer)):
                    self.owner.textBuffer[index] = 0x20
                copied = min(self.text_received, len(self.owner.textBuffer))
                for index in range(copied):
                    self.owner.textBuffer[index] = self.text_buffer[index]
                self.reset()
            else:
                self.recover(byte)
            return

        if self.state == self.INFO_VALUE:
            self.info_value = byte
            self.state = self.INFO_CHECKSUM
            return

        if self.state == self.INFO_CHECKSUM:
            if byte == (0xFF ^ 0x4C ^ self.info_value):
                self.reset()
            else:
                self.recover(byte)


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
        self._receiver = HubReceiver(self)

        self.payload = bytearray([CMD_DATA | (2 << CMD_LLL_SHIFT), 0, 0, 0, 0, 0])
        self._update_payload(0)

        self._schedule_pending = False
        self._schedule_pending_generation = None
        self._scheduled_process = self._process_periodic
        self._timer_wake = self._schedule_periodic
        self._closed = False
        self._session_generation = 0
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
            CMD_DATA |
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

    def _schedule_periodic(self, timerInfo):
        if self._closed:
            return
        if self._schedule_pending_generation == self._session_generation:
            return
        if not HAS_SCHEDULE:
            self.connected = False
            return
        self._schedule_pending = True
        try:
            micropython.schedule(
                self._scheduled_process,
                self._session_generation,
            )
            self._schedule_pending_generation = self._session_generation
        except RuntimeError:
            self._schedule_pending = False
            self._schedule_pending_generation = None

    def _process_periodic(self, generation):
        if generation != self._session_generation:
            return
        if self._schedule_pending_generation == generation:
            self._schedule_pending = False
            self._schedule_pending_generation = None
        if self._closed or not self.connected:
            return

        self._receiver.pump()
        try:
            written = self.writeIt(self.payload)
        except (AttributeError, OSError):
            written = 0
        if written != len(self.payload):
            self.connected = False

    def hubCallback(self, timerInfo):
        self._schedule_periodic(timerInfo)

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
        packet.append(xor_checksum(packet))
        return packet

    def init(self):
        tx = machine.Pin(self.txPin, machine.Pin.OUT)
        rx = machine.Pin(self.rxPin, machine.Pin.IN)
        tx.value(0)
        utime.sleep_ms(500)
        tx.value(1)
        self.uart.init(baudrate=2400, bits=8, parity=None, stop=1)
        self.writeIt(b'\x00')

    def _stop_timer(self):
        if self.sendTimer is None:
            return
        try:
            self.sendTimer.callback(None)
        except (AttributeError, OSError):
            pass
        try:
            self.sendTimer.deinit()
        except (AttributeError, OSError):
            pass
        self.sendTimer = None

    def _abort_initialization(self):
        self._closed = True
        self._schedule_pending = False
        self._schedule_pending_generation = None
        self._session_generation += 1
        self._stop_timer()
        try:
            self.uart.deinit()
        except (AttributeError, OSError):
            pass
        self.connected = False

    def close(self):
        self._closed = True
        self._schedule_pending = False
        self._schedule_pending_generation = None
        self._session_generation += 1
        self._stop_timer()
        try:
            self.uart.deinit()
        except (AttributeError, OSError):
            pass
        self.connected = False

    def setType(self, sensorType):
        return seal(bytearray([CMD_TYPE, sensorType & 0xFF]))

    def defineBaud(self, baud):
        body = bytearray([CMD_BAUD])
        body += baud.to_bytes(4, 'little')
        return seal(body)

    def defineVers(self, hardware, software):
        body = bytearray([CMD_VERSION])
        body += hardware.to_bytes(4, 'big')
        body += software.to_bytes(4, 'big')
        return seal(body)

    def padString(self, string, num, startNum):
        if isinstance(string, str):
            string = string.encode('utf-8')
        if not isinstance(string, (bytes, bytearray)):
            raise ValueError('mode text must be str or bytes')

        text = bytes(string)
        effective_size = len(text) + 1
        power = 0
        while (1 << power) < effective_size:
            power += 1
        padded_size = 1 << power

        body = bytearray([startNum]) + text
        body += bytearray([0] * (padded_size - effective_size))
        header = CMD_MODE_INFO | (power << CMD_LLL_SHIFT) | (num & 0x07)
        return seal(bytearray([header]) + body)

    def buildFunctMap(self, descriptor, num, Type):
        body = bytearray([
            CMD_MODE_INFO | (1 << CMD_LLL_SHIFT) | (num & 0x07),
            Type,
            descriptor[0] & 0xFF,
            descriptor[1] & 0xFF,
        ])
        return seal(body)

    def buildFormat(self, descriptor, num, Type):
        body = bytearray([
            CMD_MODE_INFO | (2 << CMD_LLL_SHIFT) | (num & 0x07),
            Type,
            descriptor[0] & 0xFF,
            descriptor[1] & 0xFF,
            descriptor[2] & 0xFF,
            descriptor[3] & 0xFF,
        ])
        return seal(body)

    def buildRange(self, values, num, rangeType):
        body = bytearray([
            CMD_MODE_INFO | (3 << CMD_LLL_SHIFT) | (num & 0x07),
            rangeType,
        ])
        body += struct.pack('<f', values[0])
        body += struct.pack('<f', values[1])
        return seal(body)

    def defineModes(self, modes):
        if not modes:
            raise ValueError('at least one mode is required')
        visible = 0
        for descriptor in modes:
            if descriptor[7]:
                visible += 1
        body = bytearray([
            CMD_MODES,
            (len(modes) - 1) & 0xFF,
            (visible - 1) & 0xFF,
        ])
        return seal(body)

    def setupMode(self, descriptor, num):
        self.writeIt(self.padString(descriptor[0], num, NAME))
        self.writeIt(self.buildRange(descriptor[2], num, RAW))
        self.writeIt(self.buildRange(descriptor[3], num, Pct))
        self.writeIt(self.buildRange(descriptor[4], num, SI))
        self.writeIt(self.padString(descriptor[5], num, SYM))
        self.writeIt(self.buildFunctMap(descriptor[6], num, FCT))
        self.writeIt(self.buildFormat(descriptor[1], num, FMT))

    def initialize(self):
        if not HAS_SCHEDULE:
            raise RuntimeError('micropython.schedule unavailable')

        self._closed = True
        self._schedule_pending = False
        self._schedule_pending_generation = None
        self._stop_timer()
        self._session_generation += 1
        self.connected = False
        self._closed = False

        try:
            self.sendTimer = pyb.Timer(
                self.txTimer,
                freq=self.freq,
                hard=False,
            )
        except (AttributeError, TypeError):
            self.sendTimer = None
            self._abort_initialization()
            raise RuntimeError(
                'pyb.Timer hard=False is required for safe LPF2 processing'
            )

        try:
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
            if not self.connected:
                self._abort_initialization()
                return

            tx = machine.Pin(self.txPin, machine.Pin.OUT)
            tx.value(0)
            utime.sleep_ms(10)
            self.uart.init(baudrate=115200, bits=8, parity=None, stop=1)
            self._update_payload(0)
            self.sendTimer.callback(self._timer_wake)
        except Exception:
            self._abort_initialization()
            raise
        return
