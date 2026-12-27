import pytest
from fastapi.testclient import TestClient

from leforge.gravity_live import (
    GravityLiveGainRequest,
    handle_gravity_live_gain,
    handle_gravity_live_start,
    handle_gravity_live_status,
    handle_gravity_live_stop,
)
from leforge.server import app


def test_status_default_inactive():
    st = handle_gravity_live_status()
    assert st["active"] is False
    assert st["joints"] == {}


def test_start_requires_port_and_config():
    c = TestClient(app)
    r = c.post("/gravity-live/start", json={"port": "", "config_file": "x", "gain_deg_per_nm": 3.0})
    assert r.status_code == 422
    r = c.post("/gravity-live/start", json={"port": "/dev/ttyACM0", "config_file": "", "gain_deg_per_nm": 3.0})
    assert r.status_code == 422
    r = c.post("/gravity-live/start", json={"port": "/dev/ttyACM0", "config_file": "x", "gain_deg_per_nm": 200.0})
    assert r.status_code == 422


def test_gain_and_stop():
    r = handle_gravity_live_gain(GravityLiveGainRequest(gain_deg_per_nm=2.5))
    assert r["success"] is True
    assert handle_gravity_live_status()["gain_deg_per_nm"] == 2.5
    r = handle_gravity_live_stop()
    assert r["success"] is True
    assert handle_gravity_live_status()["active"] is False


def test_stop_is_idempotent():
    assert handle_gravity_live_stop()["success"] is True
    assert handle_gravity_live_stop()["success"] is True


def test_worker_maps_direction_and_reports_limits(monkeypatch):
    from types import SimpleNamespace
    import leforge.gravity_live as live

    class Bus:
        calibration = {m: SimpleNamespace(range_min=0, range_max=4095) for m in live._ALL_JOINTS}
        def sync_read(self, *args, **kwargs):
            return {m: 10.0 for m in live._ALL_JOINTS}
        def sync_write(self, name, values, **kwargs):
            self.writes.append(values)
            if len(self.writes) == 2:
                live._stop_event.set()
        def enable_torque(self, *args): pass
        def disable_torque(self, *args): pass
        def resolution(self, *args): return 4096
        writes = []
    bus = Bus()
    class Leader:
        is_connected = True
        def __init__(self, *args): self.bus = bus
        def connect(self, **kwargs): pass
        def disconnect(self): pass
    seen = {}
    def torques(q):
        seen.update(q)
        return {m: 4.0 for m in live._LOADED_JOINTS}
    monkeypatch.setattr(live, 'SO101Leader', Leader)
    monkeypatch.setattr(live, 'setup_leader_calibration_file', lambda *args: None)
    monkeypatch.setattr(live, 'gravity_torques', torques)
    live._stop_event.clear()
    settings = {m: live.JointMapping() for m in live._BODY_JOINTS}
    settings['shoulder_lift'] = live.JointMapping(direction=-1, zero_deg=5, gain_deg_per_nm=4)
    live._worker('port', 'config', settings)
    import math
    assert seen['shoulder_lift'] == -math.radians(5)
    assert bus.writes[-1]['shoulder_lift'] == 10 + live._MAX_OFFSET_DEG
    state = live.handle_gravity_live_status()['joints']['shoulder_lift']
    assert state['requested_offset_deg'] == 16
    assert state['offset_deg'] == live._MAX_OFFSET_DEG
    assert state['offset_limited'] is True
    live._stop_event.clear()


def test_parameter_backup_restore_and_failure(tmp_path, monkeypatch):
    import pytest
    from leforge import gravity_servo_backup as backup
    monkeypatch.setattr(backup, 'BACKUP', tmp_path / 'servo.json')
    class Bus:
        def __init__(self): self.values = {'shoulder_lift': 8}; self.fail = False
        def disable_torque(self, motors): self.disabled = motors
        def write(self, name, motor, value, **kw):
            if self.fail: raise OSError('serial error')
            self.values[motor] = value
        def read(self, name, motor, **kw): return self.values[motor]
    bus = Bus()
    backup.save_backup('/dev/arm', 'leader', {'shoulder_lift': 32})
    with pytest.raises(RuntimeError, match='其他串口'):
        backup.restore(bus, '/dev/other', 'leader')
    bus.fail = True
    with pytest.raises(OSError): backup.restore(bus, '/dev/arm', 'leader')
    assert backup.pending()['values'] == {'shoulder_lift': 32}
    bus.fail = False
    assert backup.restore(bus, '/dev/arm', 'leader')
    assert bus.values['shoulder_lift'] == 32
    assert backup.pending() is None


def test_restore_readback_mismatch_keeps_backup(tmp_path, monkeypatch):
    import pytest
    from leforge import gravity_servo_backup as backup
    monkeypatch.setattr(backup, 'BACKUP', tmp_path / 'servo.json')
    class Bus:
        def disable_torque(self, motors): pass
        def write(self, *args, **kwargs): pass
        def read(self, *args, **kwargs): return 12
    backup.save_backup('port', 'config', {'elbow_flex': 32})
    with pytest.raises(RuntimeError, match='读回不一致'):
        backup.restore(Bus(), 'port', 'config')
    assert backup.pending() is not None


def test_worker_restores_after_p_write_failure(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import leforge.gravity_live as live
    from leforge import gravity_servo_backup as backup
    monkeypatch.setattr(backup, 'BACKUP', tmp_path / 'backup.json')
    class Bus:
        calibration = {m: SimpleNamespace(range_min=0, range_max=4095) for m in live._ALL_JOINTS}
        value = 32
        def read(self, *a, **kw): return self.value
        def write(self, name, motor, value, **kw):
            self.value = value
            if value == 16: raise OSError('lost acknowledgement')
        def disable_torque(self, *a): pass
    bus = Bus()
    class Leader:
        is_connected = True
        def __init__(self, *a): self.bus = bus
        def connect(self, **kw): pass
        def disconnect(self): pass
    monkeypatch.setattr(live, 'SO101Leader', Leader)
    monkeypatch.setattr(live, 'setup_leader_calibration_file', lambda *a: None)
    settings = {m: live.JointMapping() for m in live._BODY_JOINTS}
    settings['shoulder_lift'] = live.JointMapping(p_coefficient=16)
    live._worker('port', 'config', settings)
    assert bus.value == 32
    assert backup.pending() is None
    assert 'lost acknowledgement' in live.handle_gravity_live_status()['error']
    live._set_state(error=None, recovery=None)


def test_observe_mode_never_commands_torque_or_goal(monkeypatch, tmp_path):
    from types import SimpleNamespace
    import leforge.gravity_live as live
    from leforge import gravity_servo_backup as backup
    monkeypatch.setattr(backup, 'BACKUP', tmp_path / 'backup.json')
    class Bus:
        calibration = {m: SimpleNamespace(range_min=0, range_max=4095) for m in live._ALL_JOINTS}
        count = 0
        def sync_read(self, *args, **kwargs):
            self.count += 1
            if self.count == 2: live._stop_event.set()
            return {m: 10.0 for m in live._ALL_JOINTS}
        def sync_write(self, *args, **kwargs): raise AssertionError('unexpected write')
        def enable_torque(self, *args): raise AssertionError('unexpected torque')
        def resolution(self, *args): return 4096
    class Leader:
        is_connected = True
        def __init__(self, *args): self.bus = Bus()
        def connect(self, **kwargs): pass
        def disconnect(self): pass
    monkeypatch.setattr(live, 'SO101Leader', Leader)
    monkeypatch.setattr(live, 'setup_leader_calibration_file', lambda *args: None)
    live._stop_event.clear()
    settings = {m: live.JointMapping(p_coefficient=16) for m in live._BODY_JOINTS}
    live._worker('port', 'config', settings, observe_only=True)
    assert live.handle_gravity_live_status()['error'] is None
    assert backup.pending() is None
    assert live.handle_gravity_live_status()['joints']['shoulder_lift']['model_deg'] == 10
    live._stop_event.clear()


def test_trial_uses_only_bounded_servo_offsets(monkeypatch, tmp_path):
    from types import SimpleNamespace
    import leforge.gravity_live as live
    from leforge import gravity_servo_backup as backup, gravity_calibration as empirical
    monkeypatch.setattr(backup, 'BACKUP', tmp_path / 'backup.json')
    monkeypatch.setattr(empirical, 'PROFILE_DIR', tmp_path / 'profiles')
    class Bus:
        calibration = {m: SimpleNamespace(id=i, drive_mode=0, homing_offset=0, range_min=0, range_max=4095) for i, m in enumerate(live._ALL_JOINTS)}
        def __init__(self): self.writes = []
        def sync_read(self, *a, **kw): return {m: 0.0 for m in live._ALL_JOINTS}
        def sync_write(self, name, values, **kw):
            self.writes.append(values)
            if len(self.writes) == 2: live._stop_event.set()
        def read(self, *a, **kw): return 16
        def enable_torque(self, *a): pass
        def disable_torque(self, *a): pass
        def resolution(self, *a): return 4096
    bus = Bus()
    class Leader:
        is_connected = True
        def __init__(self, *a): self.bus = bus
        def connect(self, **kw): pass
        def disconnect(self): pass
    monkeypatch.setattr(live, 'SO101Leader', Leader)
    monkeypatch.setattr(live, 'setup_leader_calibration_file', lambda *a: None)
    monkeypatch.setattr(live, 'gravity_torques', lambda q: {m: 100 for m in live._LOADED_JOINTS})
    live._stop_event.clear()
    settings = {m: live.JointMapping() for m in live._BODY_JOINTS}
    live._worker('p', 'c', settings, empirical_mode='trial', trial_offsets={'shoulder_lift': 1})
    assert bus.writes[-1]['shoulder_lift'] == pytest.approx(0.05)
    assert bus.writes[-1]['elbow_flex'] == 0
    assert live.handle_gravity_live_status()['error'] is None
    live._stop_event.clear()


def test_profile_rejects_changed_calibration_before_motor_enable(monkeypatch, tmp_path):
    from types import SimpleNamespace
    import leforge.gravity_live as live
    from leforge import gravity_servo_backup as backup, gravity_calibration as empirical
    monkeypatch.setattr(backup, 'BACKUP', tmp_path / 'backup.json')
    class Bus:
        calibration = {m: SimpleNamespace(id=i, drive_mode=0, homing_offset=0, range_min=0, range_max=4095) for i, m in enumerate(live._ALL_JOINTS)}
        def read(self, *a, **kw): return 16
        def enable_torque(self, *a): raise AssertionError('must not enable')
    class Leader:
        is_connected = True
        def __init__(self, *a): self.bus = Bus()
        def connect(self, **kw): pass
        def disconnect(self): pass
    monkeypatch.setattr(live, 'SO101Leader', Leader)
    monkeypatch.setattr(live, 'setup_leader_calibration_file', lambda *a: None)
    monkeypatch.setattr(empirical, 'load', lambda *a: {'calibration_hash': 'old'})
    settings = {m: live.JointMapping() for m in live._BODY_JOINTS}
    live._worker('p', 'c', settings, empirical_mode='profile')
    assert '未找到匹配' in live.handle_gravity_live_status()['error']
    live._set_state(error=None)
