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


@pytest.fixture(autouse=True)
def isolate_follow_reports(monkeypatch, tmp_path):
    monkeypatch.setattr("leforge.gravity_live._FOLLOW_DIR", tmp_path)
    monkeypatch.setattr("leforge.gravity_servo_backup.BACKUP", tmp_path / "servo_backup.json")


def test_status_default_inactive():
    st = handle_gravity_live_status()
    assert st["active"] is False
    assert st["joints"] == {}


def test_follow_history_scopes_reports_and_supports_old_snapshots(tmp_path):
    import json
    import os
    joint = "shoulder_lift"
    baseline = dict(port="arm", config_file="001", empirical_mode="off", hz=50,
                    run_settings={joint: {"gain_deg_per_nm": 0}},
                    motion_summary={joint: {"samples": 20, "mean_abs_error_deg": .5, "max_abs_error_deg": 1}})
    for index, changes in enumerate([{}, {"run_timing": {"hz": 99.9}}, {"port": "other"},
                                     {"config_file": "002"}, {"error": "failed"}, {"motion_summary": {}}]):
        path = tmp_path / f"follow_loop_{99-index}.json"
        path.write_text(json.dumps({**baseline, **changes}))
        os.utime(path, (index, index))
    (tmp_path / "follow_loop_broken.json").write_text("{")
    result = TestClient(app).get("/gravity-live/history", params={"port": "arm", "config_file": "001.json"})
    assert result.status_code == 200
    assert [run["hz"] for run in result.json()] == [99.9, 50]
    assert result.json()[1]["rows"][0]["speed"] is None


def test_host_timing_summary_reports_observed_intervals_and_overruns():
    from leforge.gravity_live import _timing_summary
    samples = [(0.020, 0.004, 0.001, 0.002, False)] * 19
    samples.append((0.040, 0.025, 0.001, 0.002, True))
    result = _timing_summary(samples)
    assert result['interval'] == {'mean_ms': 21.0, 'p95_ms': 20.0, 'max_ms': 40.0}
    assert result['read']['max_ms'] == 25.0
    assert result['overruns'] == 1


def test_motion_summary_tracks_moving_samples_without_treating_pauses_as_motion():
    from leforge.gravity_live import _motion_observation, _motion_report
    stats = {}
    _motion_observation(stats, 'shoulder_lift', 0.01, 0.02, 0.9)
    _motion_observation(stats, 'shoulder_lift', 0.2, 0.02, -0.3)
    _motion_observation(stats, 'shoulder_lift', -0.2, 0.02, 0.5)
    _motion_observation(stats, 'shoulder_lift', 0.2, 0.3, 9.0)
    assert _motion_report(stats)['shoulder_lift'] == {
        'samples': 2, 'mean_abs_error_deg': 0.4, 'max_abs_error_deg': 0.5,
        'mean_speed_deg_s': 10, 'moving_s': 0.04,
    }


@pytest.mark.parametrize('options', [
    {'follow_hz': 0}, {'follow_hz': 500}, {'follow_hz': 100, 'observe_only': True},
    {'follow_hz': 100, 'empirical_mode': 'trial'}, {'follow_hz': 100, 'empirical_mode': 'profile'},
])
def test_invalid_follow_rate_does_not_start(options):
    response = TestClient(app).post('/gravity-live/start', json={'port': 'fake', 'config_file': 'x', **options})
    assert response.status_code == 422


@pytest.mark.parametrize('rate', [50, 100])
def test_follow_rate_with_constant_velocity(rate, monkeypatch, tmp_path):
    import json
    from types import SimpleNamespace
    import leforge.gravity_live as live

    # Replay a 30 deg/s hand movement, including a 12 ms read near the start.
    # The final window should exclude the stall, the full report must retain it.
    joint = 'shoulder_lift'
    clock = SimpleNamespace(now=0.0, stopped=False)
    def wait(delay):
        clock.now += delay
    monkeypatch.setattr(live, 'time', SimpleNamespace(
        perf_counter=lambda: clock.now, monotonic=lambda: clock.now))
    monkeypatch.setattr(live, '_stop_event', SimpleNamespace(
        is_set=lambda: clock.stopped, wait=wait))
    monkeypatch.setattr(live, '_state', dict(live._state, follow_hz=rate))
    monkeypatch.setattr(live.backup, 'BACKUP', tmp_path / 'backup.json')
    commands = []
    class Bus:
        calibration = {m: SimpleNamespace(range_min=0, range_max=4095) for m in live._ALL_JOINTS}
        def sync_read(self, *args, **kw):
            self.angle = 30 * clock.now
            wait(.012 if len(commands) == 5 else .001)
            return dict.fromkeys(live._ALL_JOINTS, self.angle)
        def sync_write(self, name, values, **kw):
            commands.append((self.angle, values))
            if len(commands) >= 3 * rate + 2:
                clock.stopped = True
        def resolution(self, *a): return 4096
        def enable_torque(self, motors): self.enabled = motors
        def disable_torque(self, motors): self.enabled = []
    bus = Bus()
    monkeypatch.setattr(live, 'SO101Leader', lambda *a: SimpleNamespace(
        bus=bus, connect=lambda **kw: None, is_connected=True, disconnect=lambda: None))
    monkeypatch.setattr(live, 'setup_leader_calibration_file', lambda *a: None)
    monkeypatch.setattr(live, 'gravity_torques', lambda q: {joint: 1})
    settings = {m: live.JointMapping(gain_deg_per_nm=0) for m in live._BODY_JOINTS}
    live._worker('fake', 'x', settings, enabled_joints=[joint], follow_hz=rate)
    assert not bus.enabled
    assert all(values == {joint: angle} for angle, values in commands)
    report = json.loads(next(tmp_path.glob('follow_loop_*.json')).read_text())
    assert report['timing']['samples'] == 2 * rate
    assert report['timing']['overruns'] == 0
    assert report['run_timing']['overruns'] == (1 if rate == 100 else 0)
    assert report['run_timing']['intervals'] == 3 * rate
    assert report['hz'] == rate
    assert report['motion_summary'][joint]['mean_abs_error_deg'] == pytest.approx(30 / rate, abs=.001)
    assert report['motion_summary'][joint]['mean_speed_deg_s'] == 30


def test_start_requires_port_and_config():
    c = TestClient(app)
    r = c.post("/gravity-live/start", json={"port": "", "config_file": "x", "gain_deg_per_nm": 3.0})
    assert r.status_code == 422
    r = c.post("/gravity-live/start", json={"port": "/dev/ttyACM0", "config_file": "", "gain_deg_per_nm": 3.0})
    assert r.status_code == 422
    r = c.post("/gravity-live/start", json={"port": "/dev/ttyACM0", "config_file": "x", "gain_deg_per_nm": 200.0})
    assert r.status_code == 422


def test_single_joint_limits_writes_and_torque(monkeypatch, tmp_path):
    from types import SimpleNamespace
    import leforge.gravity_live as live
    monkeypatch.setattr(live.backup, 'BACKUP', tmp_path / 'backup.json')
    class Bus:
        calibration = {m: SimpleNamespace(range_min=0, range_max=4095) for m in live._ALL_JOINTS}
        def __init__(self): self.writes = []; self.enabled = []; self.disabled = []
        def sync_read(self, *a, **kw): return {m: 0.0 for m in live._ALL_JOINTS}
        def sync_write(self, name, values, **kw):
            self.writes.append(values)
            if len(self.writes) == 3: live._stop_event.set()
        def enable_torque(self, motors): self.enabled = motors
        def disable_torque(self, motors): self.disabled = motors
        def resolution(self, *a): return 4096
    bus = Bus()
    class Leader:
        is_connected = True
        def __init__(self, *a): self.bus = bus
        def connect(self, **kw): pass
        def disconnect(self): pass
    monkeypatch.setattr(live, 'SO101Leader', Leader)
    monkeypatch.setattr(live, 'setup_leader_calibration_file', lambda *a: None)
    monkeypatch.setattr(live, 'gravity_torques', lambda q: {m: 1 for m in live._LOADED_JOINTS})
    live._stop_event.clear()
    settings = {m: live.JointMapping() for m in live._BODY_JOINTS}
    live._worker('port', 'config', settings, enabled_joints=['shoulder_lift'])
    assert bus.enabled == ['shoulder_lift']
    assert bus.disabled == ['shoulder_lift']
    assert all(set(values) == {'shoulder_lift'} for values in bus.writes)
    assert live.handle_gravity_live_status()['joints']['elbow_flex']['powered'] is False
    assert live.handle_gravity_live_status()['joints']['shoulder_lift']['previous_goal_error_deg'] == -3
    assert live.handle_gravity_live_status()['timing']['samples'] == 1
    live._stop_event.clear()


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


def test_diagnostic_worker_uses_read_only_bus_and_preserves_torque(monkeypatch):
    from types import SimpleNamespace
    import leforge.gravity_live as live
    from leforge import gravity_diagnostics as diag
    class Bus:
        calibration = {m: SimpleNamespace() for m in live._ALL_JOINTS}
        is_connected = False
        def connect(self): self.is_connected = True
        def disconnect(self, disable_torque=True):
            assert disable_torque is False
            self.is_connected = False
        def sync_write(self, *args, **kw): raise AssertionError('must never write')
        def enable_torque(self, *args): raise AssertionError('must never enable')
    bus = Bus()
    class Leader:
        def __init__(self, *args): self.bus = bus
        def connect(self, **kw): raise AssertionError('configure would write')
    monkeypatch.setattr(live, 'SO101Leader', Leader)
    monkeypatch.setattr(live, 'setup_leader_calibration_file', lambda *a: None)
    seen = []
    monkeypatch.setattr(diag, 'run', lambda received, event, port, config: seen.append(received))
    monkeypatch.setattr(diag, 'archive', lambda: None)
    live._stop_event.clear()
    live._diagnostic_worker('port', 'config')
    assert seen == [bus]
    assert bus.is_connected is False
    assert live.handle_gravity_live_status()['active'] is False


def test_powered_diagnostic_holds_then_releases_only_selected_joint(monkeypatch, tmp_path):
    from types import SimpleNamespace
    import leforge.gravity_live as live
    from leforge import gravity_diagnostics as diag, gravity_servo_backup as backup
    monkeypatch.setattr(backup, 'BACKUP', tmp_path / 'backup.json')
    class Bus:
        calibration = {m: SimpleNamespace(range_min=0, range_max=4095) for m in live._ALL_JOINTS}
        motors = dict.fromkeys(live._ALL_JOINTS)
        is_connected = False
        enabled = False
        def connect(self): self.is_connected = True
        def disconnect(self, disable_torque=True): assert disable_torque is False; self.is_connected = False
        def resolution(self, model): return 4096
        def sync_read(self, reg, motors, **kwargs): return {m: 0 for m in motors}
        def read(self, reg, motor, **kwargs):
            assert motor == 'shoulder_lift'
            return {'Present_Position': 10.0, 'Goal_Position': 10.0, 'Present_Temperature': 25, 'Torque_Enable': int(self.enabled)}[reg]
        def write(self, reg, motor, value, **kwargs): assert (reg, motor, value) == ('Goal_Position', 'shoulder_lift', 10.0)
        def enable_torque(self, motors, **kwargs): assert motors == ['shoulder_lift']; self.enabled = True
        def disable_torque(self, motors, **kwargs): assert motors == ['shoulder_lift']; self.enabled = False
    bus = Bus()
    class Leader:
        def __init__(self, *args): self.bus = bus
    monkeypatch.setattr(live, 'SO101Leader', Leader)
    monkeypatch.setattr(live, 'setup_leader_calibration_file', lambda *args: None)
    def run(bus_arg, stop, port, config, joint, reference):
        assert bus_arg.enabled and joint == 'shoulder_lift' and reference == 10.0
    monkeypatch.setattr(diag, 'run', run)
    monkeypatch.setattr(diag, 'archive', lambda: None)
    live._stop_event.clear()
    diag.begin('port', 'config', 'shoulder_lift')
    live._diagnostic_worker('port', 'config', 'shoulder_lift')
    assert not bus.enabled and not bus.is_connected
    assert live.handle_gravity_live_status()['error'] is None


def test_pid_backup_restores_every_register_and_keeps_backup_on_error(tmp_path, monkeypatch):
    from leforge import gravity_servo_backup as backup
    monkeypatch.setattr(backup, 'BACKUP', tmp_path / 'backup.json')
    class Bus:
        def __init__(self): self.values = {}; self.fail = True
        def disable_torque(self, motors): pass
        def write(self, register, motor, value, **kwargs):
            if self.fail and register == 'D_Coefficient': raise OSError('disconnected')
            self.values[register] = value
        def read(self, register, motor, **kwargs): return self.values[register]
    bus = Bus()
    original = {'shoulder_lift': {'P_Coefficient': 16, 'I_Coefficient': 4, 'D_Coefficient': 32}}
    backup.save_backup('port', 'config', original)
    with pytest.raises(OSError): backup.restore(bus, 'port', 'config')
    assert backup.pending()['values'] == original
    bus.fail = False
    assert backup.restore(bus, 'port', 'config')
    assert bus.values == original['shoulder_lift']
    assert backup.pending() is None


@pytest.mark.parametrize("failure", [False, True])
def test_pwm_zero_restores_mode_and_never_commands_nonzero_pwm(monkeypatch, tmp_path, failure):
    from types import SimpleNamespace
    import leforge.gravity_live as live
    from leforge import gravity_servo_backup as backup
    monkeypatch.setattr(backup, "BACKUP", tmp_path / "backup.json")

    class Bus:
        motors = {m: None for m in live._ALL_JOINTS}
        calibration = {m: SimpleNamespace(range_min=716, range_max=3298, homing_offset=-1976) for m in live._BODY_JOINTS}
        is_connected = False
        def __init__(self):
            self.values = {"Operating_Mode": 0, "Goal_Time": 27, "Torque_Enable": 0,
                           "Present_Temperature": 25, "Present_Position": 816, "Homing_Offset": -1976, "Phase": 12, "Angular_Resolution": 1}
            self.writes = []
        def connect(self): self.is_connected = True
        def resolution(self, model): return 4096
        def disconnect(self, **kwargs): self.is_connected = False
        def sync_read(self, register, motors, **kwargs):
            return {m: self.values[register] if register == "Torque_Enable" else 0 for m in motors}
        def read(self, register, joint, **kwargs):
            if register == "Present_Position":
                if kwargs.get("normalize"): return (816 - 2007) * 360 / 4095
                return 2936 if self.values["Operating_Mode"] == 2 else 816
            return self.values[register]
        def write(self, register, joint, value, **kwargs):
            if register == "Goal_Time" and self.values["Operating_Mode"] == 2:
                assert value == 0
            self.values[register] = value
            self.writes.append((register, value))
            if failure and register == "Operating_Mode" and value == 2:
                raise OSError("lost write acknowledgment")
        def enable_torque(self, motors, **kwargs):
            assert self.values["Operating_Mode"] == 2 and self.values["Goal_Time"] == 0
            self.values["Torque_Enable"] = 1
            live._stop_event.set()
        def disable_torque(self, motors, **kwargs): self.values["Torque_Enable"] = 0

    bus = Bus()
    monkeypatch.setattr(live, "SO101Leader", lambda config: SimpleNamespace(bus=bus))
    monkeypatch.setattr(live, "setup_leader_calibration_file", lambda *args: None)
    live._stop_event.clear()
    live._set_state(error=None, recovery=None)
    live._pwm_zero_worker("port", "config", "shoulder_lift")
    assert bus.values["Torque_Enable"] == 0
    assert bus.values["Operating_Mode"] == 0
    assert bus.values["Goal_Time"] == 27
    assert not backup.pending()
    assert bool(live._state["error"]) == failure
    live._stop_event.clear()
    live._set_state(error=None, recovery=None)


def test_pwm_rejects_unsupported_or_mixed_modes():
    client = TestClient(app)
    base = {"port": "fake", "config_file": "config", "pwm_zero_joint": "shoulder_lift"}
    assert client.post("/gravity-live/start", json=base).status_code == 422
    assert client.post("/gravity-live/start", json={**base, "pwm_zero_supported_arm": True,
                                                    "observe_only": True}).status_code == 422


def test_pwm_recovery_retains_backup_if_mode_cannot_be_restored(monkeypatch, tmp_path):
    from leforge import gravity_servo_backup as backup
    monkeypatch.setattr(backup, "BACKUP", tmp_path / "backup.json")
    backup.save_backup("port", "config", {"shoulder_lift": {"Operating_Mode": 0, "Goal_Time": 27}})
    class Bus:
        writes = []
        def disable_torque(self, *args): pass
        def read(self, register, *args, **kwargs): return 0
        def write(self, register, motor, value, **kwargs):
            self.writes.append((register, value))
            if register == "Operating_Mode": raise OSError("disconnected")
    bus = Bus()
    with pytest.raises(OSError):
        backup.restore(bus, "port", "config")
    assert backup.pending()
    assert bus.writes == [("Operating_Mode", 0)]


@pytest.mark.parametrize("out_of_range,transition_moved", [(False, False), (True, False), (False, True)])
def test_pwm_zero_archive_records_raw_feedback_and_missing_fields(monkeypatch, tmp_path, out_of_range, transition_moved):
    import json
    from types import SimpleNamespace
    import leforge.gravity_live as live
    monkeypatch.setattr(live.backup, "BACKUP", tmp_path / "backup.json")
    class Bus:
        motors = {m: None for m in live._ALL_JOINTS}
        calibration = {m: SimpleNamespace(range_min=716, range_max=3298, homing_offset=-1976) for m in live._BODY_JOINTS}
        is_connected = False
        def __init__(self):
            self.values = {"Operating_Mode": 0, "Goal_Time": 9, "Torque_Enable": 0,
                           "Present_Temperature": 25, "Present_Position": 816, "Present_Speed": 42, "Present_Load": 17, "Homing_Offset": -1976, "Phase": 12, "Angular_Resolution": 1}
        def connect(self): self.is_connected = True
        def resolution(self, model): return 4096
        def disconnect(self, **kwargs): self.is_connected = False
        def sync_read(self, name, motors, **kwargs):
            if name == "Present_Position":
                live._stop_event.set()
                return {m: (2024 if out_of_range else 174) if m == "shoulder_lift" else 2007 for m in motors}
            return {m: 0 for m in motors}
        def read(self, register, motor, **kwargs):
            if register == "Present_Current": raise OSError("no feedback")
            if register == "Present_Position":
                if kwargs.get("normalize"): return (816 - 2007) * 360 / 4095
                return (3016 if transition_moved else 2936) if self.values["Operating_Mode"] == 2 else 816
            return self.values[register]
        def write(self, register, motor, value, **kwargs):
            if register == "Goal_Time" and self.values["Operating_Mode"] == 2: assert value == 0
            self.values[register] = value
        def enable_torque(self, motors, **kwargs): self.values["Torque_Enable"] = 1
        def disable_torque(self, motors, **kwargs): self.values["Torque_Enable"] = 0
    bus = Bus()
    monkeypatch.setattr(live, "SO101Leader", lambda config: SimpleNamespace(bus=bus))
    monkeypatch.setattr(live, "setup_leader_calibration_file", lambda *args: None)
    live._stop_event.clear()
    live._set_state(error=None, pwm_zero_archive=None, pwm_zero_archive_error=None)
    live._pwm_zero_worker("port", "config", "shoulder_lift")
    report = json.loads(next(tmp_path.glob("pwm_zero_*.json")).read_text())
    assert report["restoration"] == "verified"
    if transition_moved:
        assert report["end_reason"] == "error"
        assert "切换前后位置不稳定" in report["error"]
        assert report["mode_transition"]["after"]["position_calibrated_ticks"] == 896
        assert report["samples"] == []
    elif out_of_range:
        assert report["end_reason"] == "error"
        assert "超出标定范围" in report["error"]
        assert report["samples"] == []
    else:
        assert report["end_reason"] == "stopped"
        assert report["mode_transition"]["before"]["position_register"] == 816
        assert report["mode_transition"]["after"]["position_register"] == 2936
        assert report["mode_transition"]["after"]["position_calibrated_ticks"] == 816
        assert report["samples"][0]["position_deg"] == pytest.approx((2150 - 2007) * 360 / 4095)
        assert report["samples"][0]["Present_Current"] is None
        assert report["field_errors"] == {"Present_Current": 1}
        assert report["samples"][0]["goal_time"] == 0
    assert live._state["pwm_zero_archive_error"] is None
    live._stop_event.clear()
    live._set_state(error=None)


@pytest.mark.parametrize("raw,offset,expected", [(2936,-1976,816),(5,-1976,1981),(4060,-1976,1940),(200,300,3996)])
def test_pwm_position_mapping_wraps_single_turn(raw, offset, expected):
    from leforge.gravity_live import _pwm_position_to_calibrated
    assert _pwm_position_to_calibrated(raw, offset, 4096) == expected


@pytest.mark.parametrize("raw", [-1, 4096, 10000])
def test_pwm_position_mapping_rejects_multiturn(raw):
    from leforge.gravity_live import _pwm_position_to_calibrated
    with pytest.raises(RuntimeError):
        _pwm_position_to_calibrated(raw, -1976, 4096)

@pytest.mark.parametrize('direction,command', [('A', 10), ('B', 1034)])
def test_pwm_pulse_fixed_limit_and_zero_after(direction, command):
    import leforge.gravity_live as live
    class Bus:
        def __init__(self): self.values = {'Operating_Mode': 2, 'Torque_Enable': 1, 'Goal_Time': 0, 'Present_Position': 2048}; self.writes = []
        def read(self, key, joint, **kwargs): return self.values[key]
        def write(self, key, joint, value, **kwargs): self.writes.append((key, value)); self.values[key] = value
    bus = Bus()
    live._stop_event.clear()
    live._pwm_pulse(bus, 'shoulder_lift', direction, 0, 4096, 2048, -100, 100, [])
    assert bus.writes == [('Goal_Time', command), ('Goal_Time', 0)]
    assert live._state['pwm_pulse_result']['delta_deg'] == 0


def test_pwm_pulse_zeroes_after_communication_error():
    import leforge.gravity_live as live
    class Bus:
        def __init__(self): self.values = {'Operating_Mode': 2, 'Torque_Enable': 1, 'Goal_Time': 0, 'Present_Position': 2048}; self.writes = []
        def read(self, key, joint, **kwargs):
            if key == 'Present_Position' and self.values['Goal_Time'] != 0: raise OSError('link error')
            return self.values[key]
        def write(self, key, joint, value, **kwargs): self.values[key] = value; self.writes.append((key, value))
    bus = Bus()
    live._stop_event.clear()
    with pytest.raises(OSError): live._pwm_pulse(bus, 'shoulder_lift', 'A', 0, 4096, 2048, -100, 100, [])
    assert bus.writes == [('Goal_Time', 10), ('Goal_Time', 0)]


def test_pwm_pulse_rejects_missing_safety_confirmation():
    client = TestClient(app)
    base = {'port': 'fake', 'config_file': 'config', 'pwm_zero_joint': 'shoulder_lift', 'pwm_zero_supported_arm': True, 'pwm_pulse_direction': 'A'}
    assert client.post('/gravity-live/start', json=base).status_code == 422
    assert client.post('/gravity-live/start', json={**base, 'pwm_pulse_direction': 'C', 'pwm_pulse_power_cut_ready': True}).status_code == 422
