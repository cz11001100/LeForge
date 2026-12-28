import csv
import io
import threading

import pytest

from leforge import gravity_diagnostics as diag


class FakeBus:
    motors = {m: object() for m in ('shoulder_pan', 'shoulder_lift', 'elbow_flex', 'wrist_flex', 'wrist_roll', 'gripper')}

    def __init__(self, stop, powered=False, fail_register=None):
        self.stop = stop
        self.powered = powered
        self.fail_register = fail_register
        self.calls = []

    def sync_read(self, reg, motors, **kwargs):
        self.calls.append((reg, kwargs))
        if reg == 'Torque_Enable': return {m: int(self.powered) for m in motors}
        if reg == self.fail_register: raise OSError('bad register')
        if reg == 'Present_Voltage': self.stop.set()
        return {m: (12.5 if reg == 'Present_Position' else 10) for m in motors}


def test_passive_capture_export_and_missing_register():
    stop = threading.Event()
    bus = FakeBus(stop, fail_register='Present_Current')
    diag.begin('port', 'cfg')
    diag.run(bus, stop, 'port', 'cfg')
    status = diag.snapshot()
    assert status['count'] == 1
    assert status['meta']['field_errors']['Present_Current'] == 1
    assert status['joints']['elbow_flex']['Present_Current']['count'] == 0
    assert status['meta']['end_reason'] == 'stopped'
    rows = list(csv.DictReader(io.StringIO(diag.export_csv())))
    assert len(rows) == 3
    assert rows[0]['position_deg'] == '12.5'
    assert rows[0]['Present_Current_raw'] == ''
    assert rows[0]['Present_Load_raw'] == '10'
    assert all(name.startswith('Present_') or name == 'Torque_Enable' for name, _ in bus.calls)
    assert not any(name in ('Goal_Position', 'P_Coefficient') for name, _ in bus.calls)


def test_powered_servo_refuses_capture():
    stop = threading.Event()
    bus = FakeBus(stop, powered=True)
    diag.begin('port', 'cfg')
    with pytest.raises(RuntimeError, match="力矩状态异常"):
        diag.run(bus, stop, 'port', 'cfg')
    assert diag.snapshot()['count'] == 0
    assert diag.snapshot()['meta']['end_reason'] == 'error'
    assert [name for name, _ in bus.calls] == ['Torque_Enable']


def test_powered_capture_records_reference_and_joint():
    stop = threading.Event()
    class PoweredBus(FakeBus):
        def sync_read(self, reg, motors, **kwargs):
            if reg == 'Torque_Enable': return {m: int(m == 'shoulder_lift') for m in motors}
            return super().sync_read(reg, motors, **kwargs)
    diag.begin('port', 'cfg', 'shoulder_lift')
    diag.run(PoweredBus(stop), stop, 'port', 'cfg', 'shoulder_lift', 12.5)
    rows = list(csv.DictReader(io.StringIO(diag.export_csv())))
    assert rows[0]['powered_joint'] == 'shoulder_lift'
    assert rows[0]['hold_reference_deg'] == '12.5'
    assert rows[0]['note'].startswith('powered_single_joint_hold')


def test_powered_capture_stops_when_reference_exceeded():
    stop = threading.Event()
    class PoweredBus(FakeBus):
        def sync_read(self, reg, motors, **kwargs):
            if reg == 'Torque_Enable': return {m: int(m == 'shoulder_lift') for m in motors}
            return super().sync_read(reg, motors, **kwargs)
    diag.begin('port', 'cfg', 'shoulder_lift')
    with pytest.raises(RuntimeError, match='超过 2°'):
        diag.run(PoweredBus(stop), stop, 'port', 'cfg', 'shoulder_lift', 1.0)
    assert diag.snapshot()['meta']['end_reason'] == 'error'


def test_archive_is_preserved_when_new_session_starts(tmp_path, monkeypatch):
    monkeypatch.setattr(diag, 'ARCHIVE_DIR', tmp_path)
    stop = threading.Event()
    diag.begin('port', 'cfg', 'shoulder_lift')
    class PoweredBus(FakeBus):
        def sync_read(self, reg, motors, **kwargs):
            if reg == 'Torque_Enable': return {m: int(m == 'shoulder_lift') for m in motors}
            return super().sync_read(reg, motors, **kwargs)
    diag.run(PoweredBus(stop), stop, 'port', 'cfg', 'shoulder_lift', 12.5)
    path = diag.archive()
    assert path and __import__('pathlib').Path(path).exists()
    diag.begin('other', 'cfg')
    assert __import__('pathlib').Path(path).read_text().count('powered_single_joint_hold') == 3


def test_powered_capture_stops_if_temperature_unavailable():
    stop = threading.Event()
    class PoweredBus(FakeBus):
        def sync_read(self, reg, motors, **kwargs):
            if reg == 'Torque_Enable': return {m: int(m == 'elbow_flex') for m in motors}
            return super().sync_read(reg, motors, **kwargs)
    diag.begin('port', 'cfg', 'elbow_flex')
    with pytest.raises(RuntimeError, match='温度读取失败'):
        diag.run(PoweredBus(stop, fail_register='Present_Temperature'), stop, 'port', 'cfg', 'elbow_flex', 12.5)
    assert diag.snapshot()['meta']['end_reason'] == 'error'


def test_repeatability_distinguishes_repeated_and_unequal_support():
    def replay(levels):
        return diag.repeatability([
            {'elapsed_s': i / 10, 'values': {
                m: {'position_deg': 0, 'Present_Load': levels[i // 50]} for m in diag.JOINTS
            }} for i in range(200)
        ], 'elbow_flex')

    assert '初步重复' in replay([12, 20, 12, 20])['verdict']
    assert '不一致' in replay([12, 20, 12, 44])['verdict']
    assert '太小' in replay([0, 0, 0, 0])['verdict']
