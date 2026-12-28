"""实时软件重力补偿：给 SO-101 主臂承重关节加位置偏置抵消重力。

循环（默认 50 Hz，原模型可选 100 Hz）：读主臂当前关节角(deg) → 按 URDF 重力矩模型算重力矩(N·m)
→ 仅对 shoulder_lift / elbow_flex / wrist_flex 使能力矩，goal = 当前角 − gain·τ。
其余关节保持断电。停止时断力矩并断开串口。
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field

from lerobot.teleoperators.so_leader import SO101Leader, SO101LeaderConfig

from .gravity_comp import gravity_torques
from . import gravity_servo_backup as backup
from . import gravity_calibration as empirical
from . import gravity_diagnostics as diagnostics
from .utils.config import setup_leader_calibration_file

logger = logging.getLogger(__name__)

_ALL_JOINTS = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper")
_LOADED_JOINTS = ("shoulder_lift", "elbow_flex", "wrist_flex")
_BODY_JOINTS = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll")
_LOOP_HZ = 50
_FOLLOW_DIR = Path.home() / '.config' / 'leforge' / 'gravity_diagnostics'
_MAX_OFFSET_DEG = 10.0


def _timing_summary(samples: list[tuple[float, float, float, float, bool]]) -> dict[str, Any]:
    """Recent host-side timings in seconds; this is not servo response latency."""
    def stats(index: int) -> dict[str, float]:
        values = sorted(row[index] * 1000 for row in samples)
        return {'mean_ms': round(sum(values) / len(values), 2),
                'p95_ms': round(values[math.ceil(len(values) * .95) - 1], 2),
                'max_ms': round(values[-1], 2)}
    return {'samples': len(samples), 'interval': stats(0), 'read': stats(1),
            'compute': stats(2), 'write': stats(3),
            'overruns': sum(row[4] for row in samples)}


def _motion_observation(stats: dict[str, dict[str, float]], joint: str, displacement: float, interval: float, error: float) -> None:
    """Summarize sampled position changes, not torque or servo response latency."""
    if not 0 < interval <= 0.2 or abs(displacement) > 90 or abs(displacement) / interval < 2:
        return
    item = stats.setdefault(joint, {'samples': 0, 'sum_abs_error_deg': 0.0, 'max_abs_error_deg': 0.0,
                                    'travel_deg': 0.0, 'moving_s': 0.0})
    item['samples'] += 1
    item['travel_deg'] += abs(displacement)
    item['moving_s'] += interval
    item['sum_abs_error_deg'] += abs(error)
    item['max_abs_error_deg'] = max(item['max_abs_error_deg'], abs(error))


def _motion_report(stats: dict[str, dict[str, float]]) -> dict[str, dict[str, float]]:
    return {joint: {'samples': int(s['samples']),
                    'mean_speed_deg_s': round(s['travel_deg'] / s['moving_s'], 2),
                    'moving_s': round(s['moving_s'], 3),
                    'mean_abs_error_deg': round(s['sum_abs_error_deg'] / s['samples'], 3),
                    'max_abs_error_deg': round(s['max_abs_error_deg'], 3)}
            for joint, s in stats.items() if s['samples']}


class JointMapping(BaseModel):
    gain_deg_per_nm: float = Field(default=3.0, ge=0, le=20, allow_inf_nan=False)
    zero_deg: float = Field(default=0.0, ge=-360, le=360, allow_inf_nan=False)
    direction: Literal[-1, 1] = 1
    p_coefficient: int | None = Field(default=None, ge=1, le=255)
    i_coefficient: int | None = Field(default=None, ge=0, le=255)
    d_coefficient: int | None = Field(default=None, ge=0, le=255)


class GravityLiveStartRequest(BaseModel):
    port: str
    config_file: str
    joint_settings: dict[str, JointMapping] = Field(default_factory=dict)
    gain_deg_per_nm: float = Field(default=3.0, ge=0.0, le=20.0)
    restore_only: bool = False
    observe_only: bool = False
    diagnostic_only: bool = False
    diagnostic_powered_joint: Literal["shoulder_lift", "elbow_flex"] | None = None
    pwm_zero_joint: Literal["shoulder_lift", "elbow_flex"] | None = None
    pwm_zero_supported_arm: bool = False
    pwm_pulse_direction: Literal["A", "B"] | None = None
    pwm_pulse_power_cut_ready: bool = False
    empirical_mode: Literal["off", "trial", "profile"] = "off"
    trial_offsets: dict[str, float] = Field(default_factory=dict)
    follow_hz: Literal[50, 100] = 50
    enabled_joints: list[Literal['shoulder_lift', 'elbow_flex', 'wrist_flex']] | None = None


class GravityLiveGainRequest(BaseModel):
    gain_deg_per_nm: float = Field(ge=0.0, le=100.0)


_lock = threading.Lock()
_thread: threading.Thread | None = None
_active = False
_stop_event = threading.Event()
_state: dict[str, Any] = {
    "active": False,
    "observe_supported": True,
    "pid_supported": True,
    "joint_selection_supported": True,
    "timing_supported": True,
    "motion_summary_supported": True,
    "follow_rates_hz": [50, 100],
    "empirical_supported": True,
    "diagnostic_supported": True,
    "powered_diagnostic_supported": True,
    "pwm_zero_supported": True,
    "pwm_pulse_supported": True,
    "port": "",
    "gain_deg_per_nm": 3.0,
    "hz": 0.0,
    "error": None,
    "joints": {},
}


def _set_state(**kw: Any) -> None:
    with _lock:
        _state.update(kw)


def handle_follow_history(port: str, config_file: str) -> list[dict[str, Any]]:
    """Read recent model trials for this leader, including pre-UTC status snapshots."""
    history = []
    if not port or not config_file:
        return history
    files = []
    for path in _FOLLOW_DIR.glob('follow_loop_*.json'):
        try:
            if not path.is_symlink() and path.is_file():
                files.append((path.stat().st_mtime, path))
        except OSError:
            continue
    for modified, path in sorted(files, reverse=True):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if (data.get('port') != port or data.get('config_file', '').removesuffix('.json') != config_file.removesuffix('.json')
                    or data.get('empirical_mode') != 'off' or data.get('error') or data.get('observe_only')):
                continue
            actual_hz = (data.get('run_timing') or {}).get('hz', data['hz'])
            rows = []
            for joint, setting in data['run_settings'].items():
                motion = data['motion_summary'].get(joint)
                if joint not in _LOADED_JOINTS or not motion or not motion['samples']:
                    continue
                pid = data.get('pid_values', {}).get(joint, {}).get('applied', {})
                rows.append({
                    'joint': joint, 'gain': float(setting['gain_deg_per_nm']),
                    'pid': [pid.get(k + '_Coefficient') for k in 'PID'],
                    'samples': int(motion['samples']), 'speed': motion.get('mean_speed_deg_s'),
                    'mean': float(motion['mean_abs_error_deg']), 'max': float(motion['max_abs_error_deg']),
                })
            if rows:
                record = {'ended': data.get('ended_utc') or datetime.fromtimestamp(modified, timezone.utc).isoformat(),
                          'hz': float(actual_hz), 'rows': rows}
                json.dumps(record, allow_nan=False)
                history.append(record)
            if len(history) >= 6:
                break
        except (OSError, AttributeError, KeyError, TypeError, ValueError, OverflowError):
            # Incomplete writes and older snapshots without movement are not trials.
            continue
    return history


def _archive_follow_run() -> None:
    # Save only completed session data, after torque-off and PID recovery.
    with _lock:
        report = {k: _state.get(k) for k in (
            'port', 'config_file', 'empirical_mode', 'follow_hz', 'hz', 'timing',
            'run_timing', 'motion_summary', 'run_settings', 'pid_values', 'recovery', 'error',
        )}
    now = datetime.now(timezone.utc)
    report['ended_utc'] = now.isoformat()
    _FOLLOW_DIR.mkdir(parents=True, exist_ok=True)
    target = _FOLLOW_DIR / now.strftime('follow_loop_%Y%m%d_%H%M%S_%fZ.json')
    with target.open('x', encoding='utf-8') as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
    _set_state(follow_archive=str(target))


def _worker(
    port: str, config_file: str, settings: dict[str, JointMapping], restore_only: bool = False,
    observe_only: bool = False, empirical_mode: str = "off", trial_offsets: dict[str, float] | None = None,
    enabled_joints: list[str] | None = None, follow_hz: int = _LOOP_HZ,
) -> None:
    global _active, _thread
    leader = None
    bus = None
    enabled = False
    owns_backup = False
    motion_stats: dict[str, dict[str, float]] = {}
    period = 1.0 / follow_hz
    timings: deque[tuple[float, float, float, float, bool]] = deque(maxlen=2 * follow_hz)
    total_intervals = total_overruns = long_intervals = 0
    elapsed = 0.0
    powered_joints = tuple(_LOADED_JOINTS if enabled_joints is None else enabled_joints)
    try:
        cal_name = config_file.replace(".json", "")
        setup_leader_calibration_file(f"{cal_name}.json")
        leader = SO101Leader(SO101LeaderConfig(port=port, id=cal_name))
        if restore_only:
            # Restore through the raw bus. SOLeader.connect() configures every
            # motor and can overwrite an interrupted experiment's mode first.
            bus = leader.bus
            bus.connect()
            try:
                if not backup.restore(bus, port, config_file):
                    raise RuntimeError('没有待恢复的舵机参数')
                _set_state(recovery='恢复成功，舵机参数已读回验证')
            finally:
                bus.disconnect(disable_torque=False)
            return
        if backup.pending():
            raise RuntimeError('存在未恢复备份，请连接原机械臂并先点击恢复参数')
        leader.connect(calibrate=False)
        bus = leader.bus
        cal = bus.calibration or {}
        missing = [m for m in _ALL_JOINTS if m not in cal]
        if missing:
            raise RuntimeError(f"leader 缺少标定：{', '.join(missing)}")

        fingerprint = None
        if empirical_mode != "off":
            p_values = {m: int(bus.read('P_Coefficient', m, normalize=False, num_retry=2)) for m in empirical.JOINTS}
            fingerprint = hashlib.sha256((empirical.calibration_hash(cal) + repr(sorted(p_values.items()))).encode()).hexdigest()
        profile = empirical.load(port, config_file) if empirical_mode == 'profile' else None
        if empirical_mode == 'profile' and (profile is None or profile.get('calibration_hash') != fingerprint):
            raise RuntimeError('未找到匹配当前舵机标定的补偿曲线，请重新采样')
        _set_state(calibration_hash=fingerprint)
        requested = {} if observe_only else {
            m: {reg: value for reg, value in (
                ('P_Coefficient', settings[m].p_coefficient),
                ('I_Coefficient', settings[m].i_coefficient),
                ('D_Coefficient', settings[m].d_coefficient),
            ) if value is not None} for m in powered_joints
        }
        requested = {m: params for m, params in requested.items() if params}
        if requested:
            original = {m: {reg: int(bus.read(reg, m, normalize=False, num_retry=2))
                            for reg in params} for m, params in requested.items()}
            backup.save_backup(port, config_file, original)
            owns_backup = True
            for m, params in requested.items():
                for reg, value in params.items():
                    bus.write(reg, m, value, normalize=False, num_retry=2)
                    actual = bus.read(reg, m, normalize=False, num_retry=2)
                    if actual != value:
                        raise RuntimeError(f'{m} {reg} 写入读回不一致：期望 {value}，实际 {actual}')
            _set_state(recovery='PID 系数写入并读回验证成功；停止时恢复原值',
                       pid_values={m: {'original': original[m], 'applied': params} for m, params in requested.items()})

        if _stop_event.is_set():
            return
        present = bus.sync_read("Present_Position", _ALL_JOINTS, normalize=True, num_retry=2)
        if not observe_only:
            if _stop_event.is_set():
                return
            bus.sync_write("Goal_Position", {m: present[m] for m in powered_joints}, normalize=True)
            if _stop_event.is_set():
                return
            enabled = True
            bus.enable_torque(list(powered_joints))

        max_res = bus.resolution("sts3215") - 1
        deg_lim: dict[str, tuple[float, float]] = {}
        for m in _BODY_JOINTS:
            mid = (cal[m].range_min + cal[m].range_max) / 2
            deg_lim[m] = (
                (cal[m].range_min - mid) * 360 / max_res,
                (cal[m].range_max - mid) * 360 / max_res,
            )

        previous_delta = {m: 0.0 for m in _LOADED_JOINTS}
        stable_since = time.monotonic()
        stable_position = None
        next_t = time.perf_counter()
        previous_start = None
        previous_goals: dict[str, float] = {}
        previous_positions: dict[str, float] = {}
        motion_report: dict[str, dict[str, float]] = {}
        timing_report = None
        last_report = next_t
        while not _stop_event.is_set():
            t0 = time.perf_counter()
            pos = bus.sync_read("Present_Position", _ALL_JOINTS, normalize=True, num_retry=2)
            read_done = time.perf_counter()
            if stable_position is None or any(abs(pos[m] - stable_position[m]) > 0.5 for m in _BODY_JOINTS):
                stable_position = dict(pos)
                stable_since = time.monotonic()
            q_rad = {m: math.radians(settings[m].direction * (pos[m] - settings[m].zero_deg)) for m in _BODY_JOINTS}
            taus = gravity_torques(q_rad)
            empirical_values = empirical.evaluate(profile, pos) if profile else None
            goals: dict[str, float] = {}
            joints_out: dict[str, dict[str, float]] = {}
            for m in _LOADED_JOINTS:
                tau = taus.get(m, 0.0)
                raw_delta = -settings[m].direction * settings[m].gain_deg_per_nm * tau
                if empirical_mode == 'trial':
                    raw_delta = (trial_offsets or {}).get(m, 0.0)
                elif empirical_mode == 'profile':
                    raw_delta = (empirical_values or {}).get(m, 0.0)
                delta = max(-_MAX_OFFSET_DEG, min(_MAX_OFFSET_DEG, raw_delta))
                if empirical_mode != 'off':
                    delta = max(previous_delta[m] - 0.05, min(previous_delta[m] + 0.05, delta))
                    previous_delta[m] = delta
                lo, hi = deg_lim[m]
                # Out-of-range readings must not command a jump toward the calibrated range.
                goal = pos[m] if not lo <= pos[m] <= hi else max(lo, min(hi, pos[m] + delta))
                if m in powered_joints:
                    goals[m] = goal
                joints_out[m] = {
                    "deg": round(float(pos[m]), 2),
                    "torque_nm": round(float(tau), 4),
                    "offset_deg": round(float(goal - pos[m]), 3),
                    "powered": m in powered_joints and not observe_only,
                    "requested_offset_deg": round(float(raw_delta), 3),
                    "offset_limited": abs(raw_delta) > _MAX_OFFSET_DEG,
                    "position_limited": not lo <= pos[m] <= hi or not lo <= pos[m] + delta <= hi,
                }
                if not observe_only and m in previous_goals:
                    error = float(previous_goals[m] - pos[m])
                    joints_out[m]["previous_goal_error_deg"] = round(error, 3)
                    if previous_start is not None and m in previous_positions:
                        _motion_observation(motion_stats, m, float(pos[m] - previous_positions[m]), t0 - previous_start, error)
            compute_done = time.perf_counter()
            if not observe_only:
                if _stop_event.is_set():
                    break
                bus.sync_write("Goal_Position", goals, normalize=True)
                previous_goals = goals
            write_done = time.perf_counter()
            for m in _BODY_JOINTS:
                if m not in joints_out:
                    joints_out[m] = {"deg": round(float(pos[m]), 2)}
                joints_out[m]["model_deg"] = round(math.degrees(q_rad[m]), 2)

            if previous_start is not None:
                interval = t0 - previous_start
                overrun = write_done - t0 > period
                total_intervals += 1
                elapsed += interval
                total_overruns += int(overrun)
                long_intervals += int(interval > 1.5 * period)
                timings.append((interval, read_done - t0, compute_done - read_done,
                                write_done - compute_done, overrun))
                if timing_report is None or write_done - last_report >= 0.5:
                    timing_report = _timing_summary(list(timings))
                    motion_report = _motion_report(motion_stats)
                    last_report = write_done
            previous_start = t0
            previous_positions = {m: float(pos[m]) for m in powered_joints}
            hz = 1000 / timing_report['interval']['mean_ms'] if timing_report and timing_report['interval']['mean_ms'] > 0 else 0
            _set_state(active=True, hz=round(hz, 1), timing=timing_report, motion_summary=motion_report, joints=joints_out, error=None, observe_only=observe_only, empirical_in_range=empirical_values is not None if empirical_mode == "profile" else None, sample_stable=(time.monotonic() - stable_since >= 1.0))
            next_t += period
            sleep = next_t - time.perf_counter()
            if sleep > 0:
                _stop_event.wait(sleep)
            else:
                next_t = time.perf_counter()
    except Exception as exc:  # noqa: BLE001
        logger.exception("gravity-live worker failed")
        _set_state(active=False, error=str(exc), joints={})
    finally:
        if bus is not None and enabled:
            try:
                bus.disable_torque(list(powered_joints))
            except Exception:  # noqa: BLE001
                logger.warning("gravity-live: disable torque on stop failed")
        if bus is not None and owns_backup:
            try:
                backup.restore(bus, port, config_file)
                _set_state(recovery='原 PID 系数已恢复并读回验证')
            except Exception as exc:  # noqa: BLE001
                logger.exception('gravity-live: restore failed')
                _set_state(error=f'参数恢复失败：{exc}；请连接原机械臂执行恢复', recovery='恢复失败，备份已保留')
        if leader is not None and leader.is_connected:
            try:
                leader.disconnect()
            except Exception:  # noqa: BLE001
                logger.warning("gravity-live: disconnect failed")
        if timings:
            # Flush the last partial window, even on a stop between UI refreshes.
            recent = _timing_summary(list(timings))
            _set_state(timing=recent, hz=round(len(timings) / sum(row[0] for row in timings), 1),
                       motion_summary=_motion_report(motion_stats),
                       run_timing={'intervals': total_intervals, 'overruns': total_overruns,
                                   'long_intervals': long_intervals, 'hz': round(total_intervals / elapsed, 1)})
            if not observe_only:
                try:
                    _archive_follow_run()
                except Exception as exc:
                    logger.exception('gravity-live: failed to save follow report')
                    _set_state(follow_archive_error=str(exc))
        with _lock:
            _active = False
            _thread = None
            _state['active'] = False



def _pwm_position_to_calibrated(position: int, homing_offset: int, resolution: int) -> int:
    """Map the mode-2 single-turn encoder reading into the mode-0 calibration frame."""
    if not 0 <= position < resolution:
        raise RuntimeError('PWM 模式位置不在单圈编码器范围')
    return (position - homing_offset) % resolution


def _pwm_pulse(bus: Any, joint: str, direction: str, offset: int, resolution: int,
               midpoint: float, low: float, high: float, samples: list) -> None:
    """Single host-timed pulse. A host or bus failure cannot guarantee timeout."""
    def position() -> float:
        raw = int(bus.read('Present_Position', joint, normalize=False, num_retry=0))
        ticks = _pwm_position_to_calibrated(raw, offset, resolution)
        angle = (ticks - midpoint) * 360 / (resolution - 1)
        if not low + 15 <= angle <= high - 15:
            raise RuntimeError('脉冲实验角度接近或超出标定边界，已停止')
        return angle

    if direction not in ('A', 'B'):
        raise RuntimeError('必须选择脉冲方向')
    first = position()
    if _stop_event.wait(0.25):
        raise RuntimeError('脉冲前已停止')
    before = position()
    if abs(before - first) > 0.5:
        raise RuntimeError('脉冲前关节不稳定，已停止')
    if int(bus.read('Operating_Mode', joint, normalize=False, num_retry=0)) != 2 or int(bus.read('Torque_Enable', joint, normalize=False, num_retry=0)) != 1 or int(bus.read('Goal_Time', joint, normalize=False, num_retry=0)) != 0:
        raise RuntimeError('脉冲前舵机状态异常')
    # STS sign-magnitude encoding: bit 10 is direction, magnitude 10 / 1000.
    command = 10 if direction == 'A' else 1034
    started = time.monotonic()
    try:
        bus.write('Goal_Time', joint, command, normalize=False, num_retry=0)
        if int(bus.read('Goal_Time', joint, normalize=False, num_retry=0)) != command:
            raise RuntimeError('脉冲指令读回不一致')
        while not _stop_event.is_set() and time.monotonic() - started < 0.15:
            if int(bus.read('Operating_Mode', joint, normalize=False, num_retry=0)) != 2 or int(bus.read('Torque_Enable', joint, normalize=False, num_retry=0)) != 1:
                raise RuntimeError('脉冲期间工作模式或使能状态异常')
            angle = position()
            elapsed = time.monotonic() - started
            samples.append({'elapsed_s': round(elapsed, 4), 'position_deg': angle, 'goal_time': command})
            if abs(angle - before) > 2:
                raise RuntimeError('脉冲位移超过 2°，已停止')
            _stop_event.wait(min(0.02, max(0, 0.15 - elapsed)))
        if _stop_event.is_set():
            raise RuntimeError('脉冲已由用户停止')
    finally:
        bus.write('Goal_Time', joint, 0, normalize=False, num_retry=0)
        if int(bus.read('Goal_Time', joint, normalize=False, num_retry=0)) != 0:
            raise RuntimeError('无法验证 PWM 清零，请立即断开舵机电源')
    after = position()
    _set_state(pwm_pulse_result={'direction': direction, 'command': command,
               'before_deg': round(before, 3), 'after_deg': round(after, 3),
               'delta_deg': round(after-before, 3), 'host_elapsed_s': round(time.monotonic()-started, 3)})


def _pwm_zero_worker(port: str, config_file: str, joint: str, pulse_direction: str | None = None) -> None:
    """Run a zero-duty experiment or a restricted single PWM pulse."""
    global _active, _thread
    bus = None
    owns_backup = False
    samples = []
    field_errors: dict[str, int] = {}
    started = None
    started_utc = None
    experiment_error = None
    restore_result = 'not_started'
    transition = {}
    try:
        cal_name = config_file.removesuffix('.json')
        setup_leader_calibration_file(f'{cal_name}.json')
        bus = SO101Leader(SO101LeaderConfig(port=port, id=cal_name)).bus
        bus.connect()
        if backup.pending():
            raise RuntimeError('存在未恢复备份，请先恢复')
        if any(m not in (bus.calibration or {}) for m in _BODY_JOINTS):
            raise RuntimeError('主臂标定不完整，不能启动实验')
        cal_joint = bus.calibration[joint]
        midpoint = (cal_joint.range_min + cal_joint.range_max) / 2
        counts_per_turn = bus.resolution('sts3215')
        max_count = counts_per_turn - 1
        low = (cal_joint.range_min - midpoint) * 360 / max_count
        high = (cal_joint.range_max - midpoint) * 360 / max_count
        initial_position = float(bus.read('Present_Position', joint, normalize=True, num_retry=1))
        if not math.isfinite(initial_position) or not low <= initial_position <= high:
            raise RuntimeError(f'{joint} 角度超出标定范围 [{low:.1f}°, {high:.1f}°]，不能开始实验')
        torque = bus.sync_read('Torque_Enable', list(bus.motors), normalize=False, num_retry=1)
        if set(torque) != set(bus.motors) or any(int(v) != 0 for v in torque.values()):
            raise RuntimeError('开始前所有关节必须断力矩')
        mode = int(bus.read('Operating_Mode', joint, normalize=False, num_retry=1))
        original_time = int(bus.read('Goal_Time', joint, normalize=False, num_retry=1))
        if mode != 0:
            raise RuntimeError('关节不在位置模式，停止实验')
        offset = int(bus.read('Homing_Offset', joint, normalize=False, num_retry=1))
        phase = int(bus.read('Phase', joint, normalize=False, num_retry=1))
        angular_resolution = int(bus.read('Angular_Resolution', joint, normalize=False, num_retry=1))
        if offset != cal_joint.homing_offset:
            raise RuntimeError('舵机零位偏移与标定文件不一致，请先核查标定')
        if angular_resolution != 1 or phase & 0x10:
            raise RuntimeError('角度分辨率或多圈设置不适合本实验，请先核查舵机设置')
        if int(bus.read('Present_Temperature', joint, normalize=False, num_retry=1)) >= 50:
            raise RuntimeError('舵机温度达到 50°C，不能开始实验')
        backup.save_backup(port, config_file, {joint: {'Operating_Mode': mode, 'Goal_Time': original_time}})
        owns_backup = True
        if _stop_event.is_set():
            return
        started = time.monotonic()
        started_utc = datetime.now(timezone.utc).isoformat()
        before_ticks = int(bus.read('Present_Position', joint, normalize=False, num_retry=1))
        if not 0 <= before_ticks < counts_per_turn:
            raise RuntimeError('位置模式读数不在单圈范围内，实验已停止')
        transition['before'] = {
            'mode': mode,
            'position_register': before_ticks,
            'position_deg': (before_ticks - midpoint) * 360 / max_count,
        }
        # Write and verify zero before AND after switching modes while torque is off.
        for register, value in [('Goal_Time', 0), ('Operating_Mode', 2), ('Goal_Time', 0)]:
            bus.write(register, joint, value, normalize=False, num_retry=1)
            if int(bus.read(register, joint, normalize=False, num_retry=1)) != value:
                raise RuntimeError(f'{register} 写入后读回不一致')
        after_ticks = int(bus.read('Present_Position', joint, normalize=False, num_retry=1))
        after_calibrated = _pwm_position_to_calibrated(after_ticks, offset, counts_per_turn)
        transition['after'] = {
            'mode': int(bus.read('Operating_Mode', joint, normalize=False, num_retry=1)),
            'position_register': after_ticks,
            'position_calibrated_ticks': after_calibrated,
            'position_deg': (after_calibrated - midpoint) * 360 / max_count,
        }
        transition['homing_offset'] = offset
        before, after = transition['before']['position_deg'], transition['after']['position_deg']
        if not math.isfinite(before) or not math.isfinite(after) or not low <= before <= high or not low <= after <= high or abs(after - before) > 1.0:
            raise RuntimeError('模式切换前后位置不稳定或超出标定范围，实验已停止')
        if _stop_event.is_set():
            return
        bus.enable_torque([joint], num_retry=1)
        if int(bus.read('Torque_Enable', joint, normalize=False, num_retry=1)) != 1:
            raise RuntimeError('使能力矩读回失败')
        _set_state(recovery='零 PWM 已写入并读回，实验运行中', pwm_zero_state='running')
        if pulse_direction:
            _set_state(pwm_zero_state='pulse_running')
            _pwm_pulse(bus, joint, pulse_direction, offset, counts_per_turn, midpoint, low, high, samples)
        deadline = time.monotonic() + (0 if pulse_direction else 20)
        while not pulse_direction and not _stop_event.wait(0.2) and time.monotonic() < deadline:
            if int(bus.read('Goal_Time', joint, normalize=False, num_retry=0)) != 0:
                raise RuntimeError('PWM 读回非零，实验中止')
            if int(bus.read('Operating_Mode', joint, normalize=False, num_retry=0)) != 2:
                raise RuntimeError('工作模式变化，实验中止')
            if int(bus.read('Torque_Enable', joint, normalize=False, num_retry=0)) != 1:
                raise RuntimeError('实验关节使能状态变化，实验中止')
            raw_pos = bus.sync_read('Present_Position', _BODY_JOINTS, normalize=False, num_retry=0)
            calibrated_ticks = _pwm_position_to_calibrated(int(raw_pos[joint]), offset, counts_per_turn)
            pos = {m: ((calibrated_ticks if m == joint else int(raw_pos[m])) -
                       (bus.calibration[m].range_min + bus.calibration[m].range_max) / 2) * 360 / max_count
                   for m in _BODY_JOINTS}
            joint_position = pos[joint]
            if not math.isfinite(joint_position) or not low <= joint_position <= high:
                raise RuntimeError(f'{joint} 角度 {joint_position:.1f}° 超出标定范围 [{low:.1f}°, {high:.1f}°]，实验已停止')
            sample = {'elapsed_s': round(time.monotonic() - started, 4),
                      'position_deg': joint_position, 'goal_time': 0, 'operating_mode': 2,
                      'torque_enable': 1}
            sample['position_register'] = int(raw_pos[joint])
            sample['position_calibrated_ticks'] = calibrated_ticks
            for field in ('Present_Speed', 'Present_Current', 'Present_Load'):
                try:
                    sample[field] = int(bus.read(field, joint, normalize=False, num_retry=0))
                except Exception:
                    sample[field] = None
                    field_errors[field] = field_errors.get(field, 0) + 1
            samples.append(sample)
            _set_state(joints={m: {'deg': float(pos[m]), 'powered': m == joint} for m in _BODY_JOINTS},
                       pwm_zero_remaining=max(0, round(deadline-time.monotonic(), 1)),
                       pwm_zero_sample_count=len(samples))
    except Exception as exc:
        logger.exception('zero PWM experiment failed')
        experiment_error = str(exc)
        _set_state(error=str(exc))
    finally:
        if bus is not None and owns_backup:
            try:
                bus.disable_torque([joint], num_retry=2)
                if int(bus.read('Torque_Enable', joint, normalize=False, num_retry=1)) != 0:
                    raise RuntimeError('无法验证断力矩')
                backup.restore(bus, port, config_file)
                restore_result = 'verified'
                _set_state(recovery='原工作模式和目标时间已恢复并读回验证', pwm_zero_state='restored')
            except Exception as exc:
                logger.exception('zero PWM restore failed')
                restore_result = 'failed'
                _set_state(error=f'PWM 实验恢复失败：{exc}；请托住主臂并断开电源，保留备份', pwm_zero_state='restore_failed')
        if bus is not None and bus.is_connected:
            try:
                bus.disconnect(disable_torque=False)
            except Exception as exc:
                _set_state(error=f'串口关闭失败：{exc}')
        if started is not None:
            try:
                _FOLLOW_DIR.mkdir(parents=True, exist_ok=True)
                ended = datetime.now(timezone.utc)
                path = _FOLLOW_DIR / ended.strftime(('pwm_pulse_' if pulse_direction else 'pwm_zero_') + '%Y%m%d_%H%M%S_%fZ.json')
                report = {'version': 1, 'port': port, 'config_file': config_file, 'joint': joint,
                          'started_utc': started_utc, 'ended_utc': ended.isoformat(),
                          'duration_s': round(time.monotonic() - started, 3),
                          'mode_transition': transition, 'pulse_direction': pulse_direction,
                          'pulse_result': _state.get('pwm_pulse_result') if pulse_direction else None,
                          'end_reason': 'error' if experiment_error else 'stopped' if _stop_event.is_set() else 'completed' if pulse_direction else 'time_limit',
                          'error': experiment_error, 'restoration': restore_result, 'field_errors': field_errors,
                          'note': 'Register readings are sequential, raw feedback is not calibrated joint torque or hand force.',
                          'samples': samples}
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, 'w', encoding='utf-8') as output:
                    json.dump(report, output, ensure_ascii=False, allow_nan=False, indent=2)
                    output.flush()
                    os.fsync(output.fileno())
                _set_state(pwm_zero_archive=str(path), pwm_zero_archive_error=None)
            except Exception as exc:
                logger.exception('zero PWM report save failed')
                _set_state(pwm_zero_archive_error=str(exc))
        with _lock:
            _active = False
            _thread = None
            _state['active'] = False


def _diagnostic_worker(port: str, config_file: str, powered_joint: str | None = None) -> None:
    global _active, _thread
    bus = None
    torque_may_be_enabled = False
    try:
        cal_name = config_file.removesuffix('.json')
        setup_leader_calibration_file(f'{cal_name}.json')
        leader = SO101Leader(SO101LeaderConfig(port=port, id=cal_name))
        bus = leader.bus
        if _stop_event.is_set():
            diagnostics.finish('stopped')
            return
        # Avoid SOLeader.connect(): its configure step writes registers and disables torque.
        bus.connect()
        missing = [m for m in _ALL_JOINTS if m not in (bus.calibration or {})]
        if missing:
            raise RuntimeError(f'leader 缺少标定：{", ".join(missing)}')
        if powered_joint:
            if backup.pending():
                raise RuntimeError('存在未恢复的舵机参数，请先恢复')
            torque = bus.sync_read('Torque_Enable', list(bus.motors), normalize=False, num_retry=1)
            if set(torque) != set(bus.motors) or any(int(value) != 0 for value in torque.values()):
                raise RuntimeError('开始前所有舵机必须处于断力矩状态')
            temp = bus.read('Present_Temperature', powered_joint, normalize=False, num_retry=1)
            if temp >= 50:
                raise RuntimeError('舵机温度达到 50°C，不能开始诊断')
            # Require a stable starting posture and keep the target at the measured angle.
            first = float(bus.read('Present_Position', powered_joint, normalize=True, num_retry=1))
            if _stop_event.wait(1.0):
                diagnostics.finish('stopped')
                return
            second = float(bus.read('Present_Position', powered_joint, normalize=True, num_retry=1))
            cal_joint = bus.calibration[powered_joint]
            half_range = (cal_joint.range_max - cal_joint.range_min) * 180 / (bus.resolution('sts3215') - 1)
            if not math.isfinite(first) or not math.isfinite(second) or abs(second - first) > 0.5 or abs(second) > half_range:
                raise RuntimeError('关节未稳定或超出标定范围，不能开始诊断')
            if _stop_event.is_set():
                diagnostics.finish('stopped')
                return
            torque = bus.sync_read('Torque_Enable', list(bus.motors), normalize=False, num_retry=1)
            if set(torque) != set(bus.motors) or any(int(value) != 0 for value in torque.values()):
                raise RuntimeError('开始前舵机力矩状态发生变化，诊断已停止')
            bus.write('Goal_Position', powered_joint, second, normalize=True, num_retry=1)
            goal = float(bus.read('Goal_Position', powered_joint, normalize=True, num_retry=1))
            present = float(bus.read('Present_Position', powered_joint, normalize=True, num_retry=1))
            if not math.isfinite(goal) or not math.isfinite(present) or abs(goal - second) > 0.2 or abs(present - second) > 0.5:
                raise RuntimeError('目标读回不一致或关节移动，不能开始诊断')
            if _stop_event.is_set():
                diagnostics.finish('stopped')
                return
            torque_may_be_enabled = True
            bus.enable_torque([powered_joint], num_retry=1)
            _set_state(active=True, diagnostic_only=True, diagnostic_powered_joint=powered_joint)
            diagnostics.run(bus, _stop_event, port, config_file, powered_joint, second)
        else:
            _set_state(active=True, diagnostic_only=True)
            diagnostics.run(bus, _stop_event, port, config_file)
    except Exception as exc:  # noqa: BLE001
        logger.exception('passive diagnostic failed')
        # Covers connection/validation failures before capture starts.
        if not diagnostics.snapshot()['meta'].get('end_reason'):
            diagnostics.finish('error', str(exc))
        _set_state(error=str(exc))
    finally:
        if bus is not None and torque_may_be_enabled:
            try:
                if not bus.is_connected:
                    raise RuntimeError('总线已断开，无法发送断力矩命令')
                bus.disable_torque([powered_joint], num_retry=2)
                if int(bus.read('Torque_Enable', powered_joint, normalize=False, num_retry=1)) != 0:
                    raise RuntimeError('力矩关闭读回不一致')
            except Exception as exc:  # noqa: BLE001
                logger.exception('powered diagnostic torque-off failed')
                diagnostics.finish('error', f'无法确认关节断力矩：{exc}')
                _set_state(error=f'无法确认关节断力矩：{exc}；请托住机械臂并断开电源')
        if bus is not None and bus.is_connected:
            try:
                bus.disconnect(disable_torque=False)
            except Exception:  # noqa: BLE001
                logger.exception('passive diagnostic disconnect failed')
        try:
            diagnostics.archive()
        except Exception as exc:  # noqa: BLE001
            logger.exception('diagnostic archive failed')
            _set_state(error=f'诊断数据保存失败，可尝试立即下载：{exc}')
        with _lock:
            _active = False
            _thread = None
        _set_state(active=False)

def handle_gravity_live_status() -> dict[str, Any]:
    with _lock:
        state = dict(_state)
    try:
        data = backup.pending()
        state['backup_pending'] = bool(data)
        state['backup_device'] = {'port': data['port'], 'config_file': data['config_file']} if data else None
    except Exception as exc:
        state['backup_pending'] = True
        state['error'] = str(exc)
    state['diagnostics'] = diagnostics.snapshot()
    return state


def handle_gravity_live_start(request: GravityLiveStartRequest) -> dict[str, Any]:
    global _active, _thread
    if not request.port:
        raise HTTPException(status_code=422, detail="需要串口 port")
    if not request.config_file:
        raise HTTPException(status_code=422, detail="需要 leader 标定配置 config_file")
    if request.pwm_zero_joint and (request.observe_only or request.restore_only or request.diagnostic_only or request.enabled_joints is not None or request.empirical_mode != 'off' or request.follow_hz != 50):
        raise HTTPException(status_code=422, detail='零 PWM 实验不能与其他模式同时运行')
    if request.pwm_pulse_direction and (not request.pwm_zero_joint or not request.pwm_pulse_power_cut_ready):
        raise HTTPException(status_code=422, detail='非零 PWM 必须选择单关节并确认可独立断电')
    if request.pwm_zero_joint and not request.pwm_zero_supported_arm:
        raise HTTPException(status_code=422, detail='零 PWM 实验需要确认主臂已支撑')
    if request.follow_hz != _LOOP_HZ and (
        request.observe_only or request.restore_only or request.diagnostic_only or request.empirical_mode != 'off'
    ):
        raise HTTPException(status_code=422, detail='只有原模型跟随模式支持调整频率')
    if request.enabled_joints is not None:
        if not request.enabled_joints or len(set(request.enabled_joints)) != len(request.enabled_joints):
            raise HTTPException(status_code=422, detail='请选择至少一个不重复的通电关节')
        if request.empirical_mode != 'off':
            raise HTTPException(status_code=422, detail='单关节选择仅支持原模型模式')
    if request.diagnostic_powered_joint and not request.diagnostic_only:
        raise HTTPException(status_code=422, detail='通电诊断必须使用诊断模式')
    if request.diagnostic_only and (not request.observe_only or request.restore_only or request.empirical_mode != 'off'):
        raise HTTPException(status_code=422, detail='数据诊断必须使用观察模式')
    if request.observe_only and request.empirical_mode != 'off':
        raise HTTPException(status_code=422, detail='观察模式不能启用试验或曲线')
    if request.empirical_mode != 'off' and any(any(v is not None for v in (x.p_coefficient, x.i_coefficient, x.d_coefficient)) for x in request.joint_settings.values()):
        raise HTTPException(status_code=422, detail='标定和曲线模式不能修改舵机 P 系数')
    if set(request.trial_offsets) - set(empirical.JOINTS) or any(not math.isfinite(v) or abs(v) > 2 for v in request.trial_offsets.values()):
        raise HTTPException(status_code=422, detail='试验偏置限肩肘且不超过 ±2°')
    unknown = set(request.joint_settings) - set(_BODY_JOINTS)
    if unknown:
        raise HTTPException(status_code=422, detail=f"未知关节: {sorted(unknown)}")
    settings = {m: request.joint_settings.get(m, JointMapping(gain_deg_per_nm=request.gain_deg_per_nm)) for m in _BODY_JOINTS}
    with _lock:
        if _active:
            raise HTTPException(status_code=409, detail="重力补偿已开启")
        _stop_event.clear()
        _state.update(
            active=True,
            port=request.port,
            gain_deg_per_nm=request.gain_deg_per_nm,
            hz=0.0,
            timing=None,
            run_timing=None,
            follow_hz=request.follow_hz,
            follow_archive=None,
            follow_archive_error=None,
            motion_summary={},
            run_settings={m: {'gain_deg_per_nm': settings[m].gain_deg_per_nm,
                              'zero_deg': settings[m].zero_deg, 'direction': settings[m].direction}
                          for m in (_LOADED_JOINTS if request.enabled_joints is None else request.enabled_joints)} if not request.observe_only and not request.diagnostic_only and not request.restore_only else {},
            error=None,
            joints={},
            recovery=None,
            p_values={},
            pid_values={},
            observe_only=request.observe_only,
            diagnostic_only=request.diagnostic_only,
            diagnostic_powered_joint=request.diagnostic_powered_joint,
            empirical_mode=request.empirical_mode,
            pwm_zero_joint=request.pwm_zero_joint,
            pwm_pulse_direction=request.pwm_pulse_direction,
            pwm_pulse_result=None,
            pwm_zero_state=None,
            pwm_zero_remaining=None,
            pwm_zero_archive=None,
            pwm_zero_archive_error=None,
            pwm_zero_sample_count=0,
            config_file=request.config_file,
            empirical_in_range=None,
        )
        _active = True
        if request.diagnostic_only:
            diagnostics.begin(request.port, request.config_file, request.diagnostic_powered_joint)
        _thread = threading.Thread(
            target=_pwm_zero_worker if request.pwm_zero_joint else _diagnostic_worker if request.diagnostic_only else _worker,
            args=(request.port, request.config_file, request.pwm_zero_joint, request.pwm_pulse_direction) if request.pwm_zero_joint else (request.port, request.config_file, request.diagnostic_powered_joint) if request.diagnostic_only else (request.port, request.config_file, settings, request.restore_only, request.observe_only, request.empirical_mode, request.trial_offsets, request.enabled_joints, request.follow_hz),
            daemon=True,
            name="gravity-live",
        )
        _thread.start()
    return {"success": True, "message": "重力补偿已启动"}


def handle_gravity_live_stop() -> dict[str, Any]:
    _stop_event.set()
    t = _thread
    if t is not None and t.is_alive():
        t.join(timeout=3.0)
    if t is not None and t.is_alive():
        raise HTTPException(status_code=503, detail="停止仍在进行，请检查状态")
    if _state.get("error"):
        raise HTTPException(status_code=500, detail=_state["error"])
    return {"success": True, "message": "重力补偿已停止"}


def handle_gravity_live_gain(request: GravityLiveGainRequest) -> dict[str, Any]:
    if _active:
        raise HTTPException(status_code=409, detail="请停止后设置各关节增益")
    _set_state(gain_deg_per_nm=request.gain_deg_per_nm)
    return {"success": True, "gain_deg_per_nm": request.gain_deg_per_nm}


class EmpiricalFitRequest(BaseModel):
    port: str
    config_file: str
    calibration_hash: str
    directions: dict[str, int]
    samples: list[dict[str, Any]] = Field(min_length=6, max_length=100)


def handle_empirical_fit(request: EmpiricalFitRequest) -> dict[str, Any]:
    with _lock:
        if _active:
            raise HTTPException(status_code=409, detail='先停止补偿再拟合')
        if (request.port != _state.get('port') or request.config_file != _state.get('config_file') or not request.calibration_hash or request.calibration_hash != _state.get('calibration_hash')):
            raise HTTPException(status_code=422, detail='设备标定与采样会话不一致')
    try:
        profile = empirical.fit(request.samples, request.port, request.config_file, request.calibration_hash, request.directions)
        empirical.save(profile)
        return {'success': True, 'rmse_deg': profile['rmse_deg'], 'sample_count': len(profile['samples'])}
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
