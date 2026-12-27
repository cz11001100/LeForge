"""实时软件重力补偿：给 SO-101 主臂承重关节加位置偏置抵消重力。

循环（50Hz）：读主臂当前关节角(deg) → 按 URDF 重力矩模型算重力矩(N·m)
→ 仅对 shoulder_lift / elbow_flex / wrist_flex 使能力矩，goal = 当前角 − gain·τ。
其余关节保持断电。停止时断力矩并断开串口。
"""

from __future__ import annotations

import logging
import math
import threading
import time
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field

from lerobot.teleoperators.so_leader import SO101Leader, SO101LeaderConfig

from .gravity_comp import gravity_torques
from . import gravity_servo_backup as backup
from .utils.config import setup_leader_calibration_file

logger = logging.getLogger(__name__)

_ALL_JOINTS = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper")
_LOADED_JOINTS = ("shoulder_lift", "elbow_flex", "wrist_flex")
_BODY_JOINTS = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll")
_LOOP_HZ = 50.0
_MAX_OFFSET_DEG = 10.0


class JointMapping(BaseModel):
    gain_deg_per_nm: float = Field(default=3.0, ge=0, le=20, allow_inf_nan=False)
    zero_deg: float = Field(default=0.0, ge=-360, le=360, allow_inf_nan=False)
    direction: Literal[-1, 1] = 1
    p_coefficient: int | None = Field(default=None, ge=1, le=255)


class GravityLiveStartRequest(BaseModel):
    port: str
    config_file: str
    joint_settings: dict[str, JointMapping] = Field(default_factory=dict)
    gain_deg_per_nm: float = Field(default=3.0, ge=0.0, le=20.0)
    restore_only: bool = False


class GravityLiveGainRequest(BaseModel):
    gain_deg_per_nm: float = Field(ge=0.0, le=100.0)


_lock = threading.Lock()
_thread: threading.Thread | None = None
_active = False
_stop_event = threading.Event()
_state: dict[str, Any] = {
    "active": False,
    "port": "",
    "gain_deg_per_nm": 3.0,
    "hz": 0.0,
    "error": None,
    "joints": {},
}


def _set_state(**kw: Any) -> None:
    with _lock:
        _state.update(kw)


def _worker(port: str, config_file: str, settings: dict[str, JointMapping], restore_only: bool = False) -> None:
    global _active, _thread
    leader = None
    bus = None
    enabled = False
    owns_backup = False
    try:
        cal_name = config_file.replace(".json", "")
        setup_leader_calibration_file(f"{cal_name}.json")
        leader = SO101Leader(SO101LeaderConfig(port=port, id=cal_name))
        leader.connect(calibrate=False)
        bus = leader.bus
        cal = bus.calibration or {}
        missing = [m for m in _ALL_JOINTS if m not in cal]
        if missing:
            raise RuntimeError(f"leader 缺少标定：{', '.join(missing)}")

        if restore_only:
            if not backup.restore(bus, port, config_file):
                raise RuntimeError('没有待恢复的舵机参数')
            _set_state(recovery='恢复成功，P 系数已读回验证')
            return
        if backup.pending():
            raise RuntimeError('存在未恢复备份，请连接原机械臂并先点击恢复参数')
        requested = {m: settings[m].p_coefficient for m in _LOADED_JOINTS if settings[m].p_coefficient is not None}
        if requested:
            original = {m: int(bus.read('P_Coefficient', m, normalize=False, num_retry=2)) for m in requested}
            backup.save_backup(port, config_file, original)
            owns_backup = True
            for m, value in requested.items():
                bus.write('P_Coefficient', m, value, normalize=False, num_retry=2)
                actual = bus.read('P_Coefficient', m, normalize=False, num_retry=2)
                if actual != value:
                    raise RuntimeError(f'{m} P 系数写入读回不一致：期望 {value}，实际 {actual}')
            _set_state(recovery='P 系数写入并读回验证成功；停止时恢复原值', p_values={m: {'original': original[m], 'applied': requested[m]} for m in requested})

        present = bus.sync_read("Present_Position", _ALL_JOINTS, normalize=True, num_retry=2)
        bus.sync_write("Goal_Position", {m: present[m] for m in _LOADED_JOINTS}, normalize=True)
        enabled = True
        bus.enable_torque(list(_LOADED_JOINTS))

        max_res = bus.resolution("sts3215") - 1
        deg_lim: dict[str, tuple[float, float]] = {}
        for m in _BODY_JOINTS:
            mid = (cal[m].range_min + cal[m].range_max) / 2
            deg_lim[m] = (
                (cal[m].range_min - mid) * 360 / max_res,
                (cal[m].range_max - mid) * 360 / max_res,
            )

        period = 1.0 / _LOOP_HZ
        next_t = time.perf_counter()
        hz = 0.0
        while not _stop_event.is_set():
            t0 = time.perf_counter()
            pos = bus.sync_read("Present_Position", _ALL_JOINTS, normalize=True, num_retry=2)
            q_rad = {m: math.radians(settings[m].direction * (pos[m] - settings[m].zero_deg)) for m in _BODY_JOINTS}
            taus = gravity_torques(q_rad)
            goals: dict[str, float] = {}
            joints_out: dict[str, dict[str, float]] = {}
            for m in _LOADED_JOINTS:
                tau = taus.get(m, 0.0)
                raw_delta = -settings[m].direction * settings[m].gain_deg_per_nm * tau
                delta = max(-_MAX_OFFSET_DEG, min(_MAX_OFFSET_DEG, raw_delta))
                lo, hi = deg_lim[m]
                goals[m] = max(lo, min(hi, pos[m] + delta))
                joints_out[m] = {
                    "deg": round(float(pos[m]), 2),
                    "torque_nm": round(float(tau), 4),
                    "offset_deg": round(float(goals[m] - pos[m]), 3),
                    "requested_offset_deg": round(float(raw_delta), 3),
                    "offset_limited": abs(raw_delta) > _MAX_OFFSET_DEG,
                    "position_limited": not lo <= pos[m] + delta <= hi,
                }
            bus.sync_write("Goal_Position", goals, normalize=True)

            hz = 0.8 * hz + 0.2 / max(t0 - next_t + period, 1e-3)
            _set_state(active=True, hz=round(hz, 1), joints=joints_out, error=None)
            next_t += period
            sleep = next_t - time.perf_counter()
            if sleep > 0:
                time.sleep(sleep)
            else:
                next_t = time.perf_counter()
    except Exception as exc:  # noqa: BLE001
        logger.exception("gravity-live worker failed")
        _set_state(active=False, error=str(exc), joints={})
    finally:
        if bus is not None and enabled:
            try:
                bus.disable_torque(list(_LOADED_JOINTS))
            except Exception:  # noqa: BLE001
                logger.warning("gravity-live: disable torque on stop failed")
        if bus is not None and owns_backup:
            try:
                backup.restore(bus, port, config_file)
                _set_state(recovery='原 P 系数已恢复并读回验证')
            except Exception as exc:  # noqa: BLE001
                logger.exception('gravity-live: restore failed')
                _set_state(error=f'参数恢复失败：{exc}；请连接原机械臂执行恢复', recovery='恢复失败，备份已保留')
        if leader is not None and leader.is_connected:
            try:
                leader.disconnect()
            except Exception:  # noqa: BLE001
                logger.warning("gravity-live: disconnect failed")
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
    return state


def handle_gravity_live_start(request: GravityLiveStartRequest) -> dict[str, Any]:
    global _active, _thread
    if not request.port:
        raise HTTPException(status_code=422, detail="需要串口 port")
    if not request.config_file:
        raise HTTPException(status_code=422, detail="需要 leader 标定配置 config_file")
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
            error=None,
            joints={},
            recovery=None,
            p_values={},
        )
        _active = True
        _thread = threading.Thread(
            target=_worker,
            args=(request.port, request.config_file, settings, request.restore_only),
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
