# Adapted from local AnyGrasp_Robot / ms6mt_grasp_config; no forced COM close.
"""PGIA Modbus RTU over an existing Pallas session; never initializes the jaw.

Commands are bounded by the manufacturer's PGI register ranges. A missing or
invalid acknowledgement faults the channel: a send timeout is not proof that
the jaw stopped. Serial operations deliberately share the SDK session lock.
"""
from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass


class PgiaError(RuntimeError):
    pass


def crc16(data: bytes) -> int:
    crc = 0xffff
    for value in data:
        crc ^= value
        for _ in range(8):
            crc = (crc >> 1) ^ (0xa001 if crc & 1 else 0)
    return crc


def _frame(payload: bytes) -> bytes:
    return payload + crc16(payload).to_bytes(2, 'little')


def read_request(device: int, start: int, count: int) -> bytes:
    if not 1 <= device <= 247 or not 0 <= start <= 65535 or not 1 <= count <= 125:
        raise ValueError('invalid Modbus read')
    return _frame(bytes([device, 3]) + start.to_bytes(2, 'big') + count.to_bytes(2, 'big'))


def write_request(device: int, address: int, value: int) -> bytes:
    limits = {0x0101: (20, 100), 0x0103: (0, 1000), 0x0104: (1, 100)}
    if not 1 <= device <= 247 or address not in limits:
        raise ValueError('register is not permitted')
    if not limits[address][0] <= value <= limits[address][1]:
        raise ValueError('gripper setting outside allowed range')
    return _frame(bytes([device, 6]) + address.to_bytes(2, 'big') + value.to_bytes(2, 'big'))


def parse_response(data: bytes, device: int, function: int, count=0, request=b''):
    if len(data) < 5 or crc16(data[:-2]) != int.from_bytes(data[-2:], 'little'):
        raise PgiaError('invalid or incomplete Modbus response')
    if data[0] != device:
        raise PgiaError('unexpected Modbus device')
    if data[1] == (function | 0x80):
        raise PgiaError(f'Modbus exception {data[2]}')
    if data[1] != function:
        raise PgiaError('unexpected Modbus function')
    if function == 6:
        if data != request:
            raise PgiaError('write acknowledgement differs from request')
        return None
    if data[2] != count * 2 or len(data) != 5 + count * 2:
        raise PgiaError('unexpected Modbus byte count')
    return [int.from_bytes(data[3+i*2:5+i*2], 'big') for i in range(count)]


def gap_target(names, positions, closed_gap_m: float,
               stroke_m: float = 0.10):
    """One gap joint (metres between the jaws) -> physical PGIA position.

    right_gripper_joint is the single actuator interface (J7): 0 = jaws
    closed, the two fingers are mechanically symmetric.  The scale is the
    field reading J7=100 <-> 100 mm gap (full open = 0.10 m), not the
    datasheet's internal 80 mm mechanism stroke.  Never silently clamp a
    simulated target to the physical stroke.
    """
    if (not math.isfinite(closed_gap_m) or closed_gap_m < 0 or
            not math.isfinite(stroke_m) or not 0 < stroke_m <= 0.2):
        raise ValueError('physical closed jaw gap must be verified')
    if list(names) != ['right_gripper_joint']:
        raise ValueError('expected right_gripper_joint')
    if len(positions) != 1 or not math.isfinite(float(positions[0])):
        raise ValueError('one finite gap position required')
    stroke = float(positions[0]) - closed_gap_m
    if not -1e-6 <= stroke <= stroke_m + 1e-6:
        raise ValueError('opening outside the verified gripper stroke')
    return round(max(0.0, min(stroke_m, stroke)) / stroke_m * 1000)


@dataclass(frozen=True)
class PgiaStatus:
    initialized: int
    grip: int
    position: int


class PgiaNotReady(PgiaError):
    """A valid status frame reporting that the jaw is not initialized."""
    def __init__(self, state):
        self.state = state
        super().__init__(f"夹爪未初始化，J7 开度未确认。状态码 {state.grip}，原始位置 {state.position}。")


class PgiaSharedSession:
    """RS232/485 serial transport on the existing right-arm session."""
    def __init__(self, session, port='com1', device=1):
        self.session, self.port, self.device = session, port, int(device)
        self.opened = False
        self.fault = False
        self._transaction_lock = threading.Lock()
        self._interrupt = threading.Event()

    def interrupt(self):
        """Stop future serial writes; does not claim physical jaw stoppage."""
        self._interrupt.set()
        self.fault = True

    def open(self):
        if self.fault:
            raise PgiaError('serial link faulted; manual reset required')
        if self.opened:
            return
        with self.session.lock:
            if not self.session.connected or self.session.controller is None:
                raise PgiaError('right controller disconnected')
            # Never force-close a port owned by another client.
            self.session.controller.com_open(
                self.port, port=self.session._sdk.ComPort.Com_232, baud_rate=115200,
                data_bits=8, stop_bits=1, parity=0, as_hex=True, timeout=500)
            self.opened = True

    def close(self):
        if self.opened and self.session.connected:
            with self.session.lock:
                self.session.controller.com_close(self.port, timeout=500)
        self.opened = False

    def _exchange(self, request, function, count=0):
        if self.fault or self._interrupt.is_set() or not self.opened or not self.session.connected:
            raise PgiaError('serial link unavailable or faulted')
        try:
            with self._transaction_lock:
                ctl = self.session.controller
                with self.session.lock:
                    ctl.com_flush(self.port, timeout=300)
                    if self._interrupt.is_set():
                        raise PgiaError('serial exchange interrupted before send')
                    ctl.com_send(self.port, request.hex().upper(), timeout=300)
                incoming = bytearray()
                deadline = time.monotonic() + 0.6
                while time.monotonic() < deadline:
                    if self._interrupt.is_set():
                        raise PgiaError('serial exchange interrupted; jaw state unknown')
                    try:
                        with self.session.lock:
                            if not self.session.connected or self.session.controller is not ctl:
                                raise PgiaError('controller disconnected during serial exchange')
                            chunk = ctl.com_receive(self.port, receive_timeout=100, timeout=300)
                    except Exception as exc:
                        if getattr(exc, 'code', None) == -11:
                            time.sleep(0.002)
                            continue
                        raise
                    if chunk:
                        incoming.extend(bytes.fromhex(chunk))
                    if len(incoming) >= 3:
                        length = 5 if incoming[1] & 0x80 else (8 if function == 6 else 5 + incoming[2])
                        if len(incoming) >= length:
                            if len(incoming) != length:
                                raise PgiaError('unexpected trailing Modbus bytes')
                            return parse_response(bytes(incoming), self.device, function, count, request)
                    # Yield between receive fragments so a controller stop
                    # request can acquire the shared SDK lock.
                    time.sleep(0.002)
                raise PgiaError('Modbus response timed out; command outcome unknown')
        except Exception as exc:
            self.fault = True
            raise PgiaError(f'gripper serial fault: {exc}') from exc

    def status(self):
        values = self._exchange(read_request(self.device, 0x0200, 3), 3, 3)
        # Before initialization the controller may return 0xffff for grip.
        # The raw position is diagnostic only, never a usable observation.
        if values[0] == 0:
            raise PgiaNotReady(PgiaStatus(*values))
        if values[0] != 1 or values[1] not in (0, 1, 2, 3) or values[2] > 1000:
            self.fault = True
            raise PgiaError(f"夹爪反馈异常，初始化标志、状态码、位置为 {values}。")
        return PgiaStatus(*values)

    def write(self, address, value):
        request = write_request(self.device, address, int(value))
        return self._exchange(request, 6)
