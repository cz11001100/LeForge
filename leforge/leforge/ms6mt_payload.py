"""MS6MT static payload identification from joint torque readings.

Pure gravity model math (URDF inertial parameters, same idea as InfraBot's
tool calibration and aiofranka's payload fit) plus a read-only capture
session. Nothing here commands motion, switches modes, logs in, or writes
the controller payload table.
"""
from __future__ import annotations

import asyncio
import json
import math
import os
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from fastapi import WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from .ms6mt_panel import Panel, _LOCAL, friendly, router
from .ms6mt_feedback import sample as feedback_sample

G = 9.80665
ROOT = Path.home() / ".config" / "leforge" / "ms6mt_payload"
MIN_POSES = 5
MAX_POSES = 24
CAPTURE_SECONDS = 0.8
CAPTURE_INTERVAL = 0.08
MAX_CONDITION = 100.0
MAX_RMS_NM = 0.5
MAX_MASS_KG = 10.0
MAX_COM_M = 1.0
MIN_SIGNAL_RMS_NM = 0.05
POSE_SPAN_DEG = 0.1
PAIR_TOLERANCE_DEG = 0.5
SIGMA_FLOOR_NM = 0.02
DEFAULT_LIMITS_DEG = (
    (-180.0, 180.0), (-180.0, 180.0), (-160.0, 160.0),
    (-180.0, 180.0), (-180.0, 180.0), (-180.0, 180.0),
)

# Link chain from ms6mt_description/urdf/ms6mt_arm.xacro (single arm, prefix
# right_). Each entry: joint origin xyz and rpy in the parent link frame,
# joint axis, child link mass, child link CoM in the child link frame.
# The gripper is intentionally NOT part of the bare model: everything rigidly
# attached to J6_Link is what the fit estimates.
_LINKS = (
    ((0.0, 0.0, 0.1195), (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 4.13, (-0.03e-3, -2.08e-3, -15.85e-3)),
    ((0.0, 0.0, 0.0), (1.5708, 0.0, 0.0), (0.0, 0.0, 1.0), 9.51, (-220.24e-3, -0.01e-3, 143.09e-3)),
    ((-0.45, 0.0, 0.0205), (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 3.04, (-239.31e-3, -0.02e-3, 8.67e-3)),
    ((-0.3975, 0.0, 0.0), (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 1.44, (-0.05e-3, -13.81e-3, 112.26e-3)),
    ((0.0, 0.0, 0.1145), (1.5708, 0.0, 0.0), (0.0, 0.0, 1.0), 1.33, (0.01e-3, 11.71e-3, 112.47e-3)),
    ((0.0, 0.1035, 0.1145), (1.5708, 0.0, 3.1416), (0.0, 0.0, 1.0), 0.38, (0.0, -0.01e-3, -23.68e-3)),
)

# PGIA-140-80 gripper from pgia_140_80_gripper.xacro (symmetric finger opening
# cancels the y moment): base 0.85 kg, two fingers 0.12 kg each, two tips
# 0.01 kg each. Used only as an order-of-magnitude sanity check.
GRIPPER_REFERENCE = {
    "name": "PGIA-140-80（对称开合位置）",
    "mass_kg": 1.11,
    "com_m": [0.0632, 0.0, 0.00757],
    "source": "ms6mt_description/urdf/pgia_140_80_gripper.xacro",
}


def _rpy(r: float, p: float, y: float) -> np.ndarray:
    cr, sr = math.cos(r), math.sin(r)
    cp, sp = math.cos(p), math.sin(p)
    cy, sy = math.cos(y), math.sin(y)
    return np.array([
        [cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr],
        [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr],
        [-sp, cp * sr, cp * cr],
    ])


def _axis_rotation(axis, angle: float) -> np.ndarray:
    u = np.asarray(axis, dtype=float)
    u = u / np.linalg.norm(u)
    x, y, z = u
    c, s = math.cos(angle), math.sin(angle)
    t = 1.0 - c
    return np.array([
        [t * x * x + c, t * x * y - s * z, t * x * z + s * y],
        [t * x * y + s * z, t * y * y + c, t * y * z - s * x],
        [t * x * z - s * y, t * y * z + s * x, t * z * z + c],
    ])


def _six(values, label: str) -> np.ndarray:
    try:
        out = np.asarray(values, dtype=float)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}需要六个数值。") from exc
    if out.shape != (6,) or not np.isfinite(out).all():
        raise ValueError(f"{label}需要六个有限数值。")
    return out


def chain(q_rad) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[np.ndarray]]:
    """Forward kinematics for the six bare links (URDF order)."""
    q = _six(q_rad, "关节角")
    position = np.zeros(3)
    rotation = np.eye(3)
    origins, axes, coms, rotations = [], [], [], []
    for (xyz, rpy, axis, _mass, com), angle in zip(_LINKS, q, strict=True):
        position = position + rotation @ np.asarray(xyz)
        rotation = rotation @ _rpy(*rpy)
        origins.append(position.copy())
        axes.append(rotation @ np.asarray(axis))
        rotation = rotation @ _axis_rotation(axis, angle)
        rotations.append(rotation.copy())
        coms.append(position + rotation @ np.asarray(com))
    return np.asarray(origins), np.asarray(axes), np.asarray(coms), rotations


def bare_gravity(q_rad) -> np.ndarray:
    """Holding torque of the six bare links, same sign convention as URDF."""
    origins, axes, coms, _ = chain(q_rad)
    up = np.array([0.0, 0.0, G])
    torque = np.zeros(6)
    for joint in range(6):
        for link in range(joint, 6):
            lever = coms[link] - origins[joint]
            torque[joint] += float(axes[joint] @ np.cross(lever, _LINKS[link][3] * up))
    return torque


def payload_regressor(q_rad) -> np.ndarray:
    """6x4 regressor: A @ [m, m*cx, m*cy, m*cz] = payload holding torque (N m).

    The CoM c is expressed in the J6_Link (URDF flange) frame.
    """
    origins, axes, _, rotations = chain(q_rad)
    up = np.array([0.0, 0.0, G])
    flange = rotations[-1]
    regressor = np.zeros((6, 4))
    for joint in range(6):
        axis = axes[joint]
        regressor[joint, 0] = float(axis @ np.cross(origins[-1] - origins[joint], up))
        for k in range(3):
            regressor[joint, 1 + k] = float(axis @ np.cross(flange[:, k], up))
    return regressor


def payload_torque(q_deg, mass_kg: float, com_m) -> np.ndarray:
    """Predicted holding torque of a payload for one pose."""
    com = np.asarray(com_m, dtype=float)
    if com.shape != (3,) or not np.isfinite(com).all():
        raise ValueError("质心需要三个有限数值。")
    x = np.r_[float(mass_kg), float(mass_kg) * com]
    return payload_regressor(np.radians(_six(q_deg, "关节角"))) @ x


def _normalize_previous(previous) -> tuple[float, np.ndarray]:
    if previous is None:
        return 0.0, np.zeros(3)
    if not isinstance(previous, dict):
        raise ValueError("previous_payload 格式无效。")
    mass = float(previous.get("mass_kg", previous.get("mass", 0.0)))
    com = previous.get("com_m", previous.get("com", [0.0, 0.0, 0.0]))
    com = np.asarray([0.0, 0.0, 0.0] if com is None else com, dtype=float)
    if not math.isfinite(mass) or mass < 0 or mass > MAX_MASS_KG:
        raise ValueError("previous_payload 质量无效。")
    if com.shape != (3,) or not np.isfinite(com).all() or float(np.max(np.abs(com))) > MAX_COM_M:
        raise ValueError("previous_payload 质心无效。")
    return mass, com


def parse_controller_payload(raw):
    """Interpret get_payload [M, x, y, z, ...] as previous payload.

    The header does not document units or frame. Mass is taken as kg; CoM
    values with magnitude > 2 are assumed to be mm and converted to m.
    """
    if raw is None:
        return None, None
    values = np.asarray(raw, dtype=float)
    if values.shape != (10,) or not np.isfinite(values).all():
        raise ValueError("控制柜负载参数应为 10 个有限数值。")
    mass = float(values[0])
    if mass < 0:
        raise ValueError("控制柜负载质量无效。")
    xyz = values[1:4].copy()
    unit = "m"
    if float(np.max(np.abs(xyz))) > 2.0:
        xyz = xyz / 1000.0
        unit = "mm"
    return {"mass_kg": mass, "com_m": [float(v) for v in xyz]}, unit


def _design(regressor: np.ndarray, fit_bias: bool = True) -> np.ndarray:
    """Append one constant torque-offset column per joint."""
    if not fit_bias:
        return regressor
    rows = regressor.shape[0]
    bias = np.zeros((rows, 6))
    for joint in range(6):
        bias[joint::6, joint] = 1.0
    return np.hstack([regressor, bias])


def _solve(design: np.ndarray, target: np.ndarray, weights=None,
           max_condition: float = MAX_CONDITION):
    if weights is None:
        weighted, y = design, target
    else:
        w = np.asarray(weights, dtype=float)
        weighted, y = design * w[:, None], target * w
    norms = np.linalg.norm(weighted, axis=0)
    if not np.isfinite(norms).all() or np.any(norms <= 0):
        return None, math.inf, weighted, y
    singular = np.linalg.svd(weighted / norms, compute_uv=False)
    ratio = (float(singular[0] / singular[-1])
             if len(singular) == design.shape[1] and singular[-1] > 0 else math.inf)
    if not math.isfinite(ratio) or ratio > max_condition:
        return None, ratio, weighted, y
    x, *_ = np.linalg.lstsq(weighted, y, rcond=None)
    return x, ratio, weighted, y


def _leave_one_out(regressor: np.ndarray, target: np.ndarray, fit_bias: bool,
                   joint: int, weights, max_condition: float):
    mask = np.ones(regressor.shape[0], dtype=bool)
    mask[joint::6] = False
    columns = [0, 1, 2, 3]
    if fit_bias:
        columns += [4 + k for k in range(6) if k != joint]
    design = _design(regressor, fit_bias)[np.ix_(mask, columns)]
    w = None if weights is None else np.asarray(weights)[mask]
    x, ratio, _, _ = _solve(design, target[mask], w, max_condition)
    return x, ratio


def _current_check(measured_rows, current_rows):
    if not measured_rows or any(c is None for c in current_rows):
        return None, []
    torque = np.vstack(measured_rows)
    current = np.vstack(current_rows)
    correlations, slopes = [], []
    for joint in range(6):
        t, c = torque[:, joint], current[:, joint]
        if t.std() > 0 and c.std() > 0:
            correlations.append(float(np.corrcoef(t, c)[0, 1]))
            slopes.append(float(np.polyfit(c, t, 1)[0]))
        else:
            correlations.append(None)
            slopes.append(None)
    valid = [v for v in correlations if v is not None]
    warnings = []
    pooled = float(np.mean(valid)) if valid else None
    if valid:
        if any(v < -0.5 for v in valid):
            warnings.append("部分关节力矩与电流方向不一致，请核对力矩符号或语义。")
        elif all(abs(v) < 0.2 for v in valid):
            warnings.append("力矩与电流读数相关性低，无法确认力矩语义。")
    return {
        "joint_correlation": correlations,
        "joint_slope_nm_per_a": slopes,
        "pooled_correlation": pooled,
        "note": "按关节检查力矩与电流的线性相关与斜率，仅用于核对力矩语义和符号，不是标定。",
    }, warnings


def _gripper_sanity(total_mass: float, total_com: np.ndarray):
    ref = GRIPPER_REFERENCE
    mass_ratio = total_mass / ref["mass_kg"] if math.isfinite(total_mass) else None
    mass_ok = mass_ratio is not None and 0.75 <= mass_ratio <= 1.5
    com_ok = bool(np.isfinite(total_com).all() and float(
        np.linalg.norm(total_com - np.asarray(ref["com_m"]))) <= 0.15)
    consistent = bool(mass_ok and com_ok)
    warnings = []
    if not consistent:
        warnings.append("拟合结果与 PGIA 夹爪参考（约 1.11 kg @ [63.2, 0, 7.6] mm）偏差较大；"
                        "若末端加装了额外工具/相机/工件可忽略该量级提示，否则请核对裸臂模型、"
                        "静摩擦（建议做双侧采集）或控制柜当前负载配置。")
    return {
        "reference": dict(ref), "mass_ratio": mass_ratio,
        "mass_ok": mass_ok, "com_ok": com_ok, "consistent": consistent,
        "note": "PGIA 夹爪参考质量/质心来自 URDF，仅作量级校验；若加装被抓物或工具，总质量应不小于参考值。",
    }, warnings


def fit_payload(samples, *, previous_payload=None, fit_bias: bool = True,
                use_weights: bool = True, max_condition: float = MAX_CONDITION,
                max_rms_nm: float = MAX_RMS_NM, max_mass_kg: float = MAX_MASS_KG,
                min_signal_rms_nm: float = MIN_SIGNAL_RMS_NM) -> dict:
    """Fit payload mass and CoM relative to the current controller payload.

    Each sample is {"q_deg": [6], "torque_nm": [6], optional "current_a": [6],
    optional "paired": bool}. The measured torque is assumed to be the total
    static holding torque in the URDF joint direction. A constant torque
    offset per joint is estimated together with the payload increment, and a
    second weighted pass limits the influence of noisy joints. Rejections are
    reported as issues; only malformed input raises.
    """
    if not isinstance(samples, list) or len(samples) < MIN_POSES:
        raise ValueError(f"至少需要 {MIN_POSES} 个不同姿态的静态样本。")
    if len(samples) > MAX_POSES:
        raise ValueError(f"最多使用 {MAX_POSES} 个姿态。")
    prev_mass, prev_com = _normalize_previous(previous_payload)
    n_poses = len(samples)
    regressors, targets, bare_rows, measured_rows, current_rows = [], [], [], [], []
    paired_flags = []
    for sample in samples:
        if not isinstance(sample, dict):
            raise ValueError("样本格式无效。")
        q = _six(sample.get("q_deg"), "关节角")
        torque = _six(sample.get("torque_nm"), "力矩")
        regressor = payload_regressor(np.radians(q))
        bare = bare_gravity(np.radians(q))
        prev_torque = (regressor @ np.r_[prev_mass, prev_mass * prev_com]
                       if prev_mass > 0 else np.zeros(6))
        regressors.append(regressor)
        bare_rows.append(bare)
        measured_rows.append(torque)
        targets.append(torque - bare - prev_torque)
        current = sample.get("current_a")
        current_rows.append(None if current is None else _six(current, "电流"))
        paired_flags.append(bool(sample.get("paired")))
    regressor = np.vstack(regressors)
    target = np.concatenate(targets)
    design = _design(regressor, fit_bias)
    n_params = design.shape[1]
    issues: list[str] = []
    warnings: list[str] = []
    weights = np.ones(6 * n_poses)

    x, ratio, weighted_design, weighted_target = _solve(design, target, None, max_condition)
    solved = x is not None
    if not solved:
        issues.append("pose_spread")
        x = np.zeros(n_params)
    elif use_weights:
        residual1 = (design @ x - target).reshape(n_poses, 6)
        joint_rms1 = np.sqrt(np.mean(residual1 ** 2, axis=0))
        sigma = np.maximum(joint_rms1, SIGMA_FLOOR_NM)
        w_joint = 1.0 / sigma
        w_joint = w_joint / math.exp(float(np.mean(np.log(w_joint))))
        row_w = np.tile(w_joint, n_poses)
        xw, ratio_w, wd, yw = _solve(design, target, row_w, max_condition)
        if xw is not None:
            x, ratio, weighted_design, weighted_target = xw, ratio_w, wd, yw
            weights = row_w

    delta_mass = float(x[0])
    delta_moment = x[1:4].astype(float)
    bias = x[4:10].astype(float) if fit_bias else np.zeros(6)
    total_mass = float(prev_mass + delta_mass)
    total_moment = prev_mass * prev_com + delta_moment
    total_com = total_moment / total_mass if total_mass != 0 else np.full(3, math.nan)

    mass_std = com_std = bias_std = None
    if solved:
        residual_w = weighted_design @ x - weighted_target
        dof = max(weighted_design.shape[0] - n_params, 1)
        sigma2 = float(np.sum(residual_w ** 2) / dof)
        try:
            cov = sigma2 * np.linalg.pinv(weighted_design.T @ weighted_design)
            if np.isfinite(cov).all():
                mass_std = float(math.sqrt(max(cov[0, 0], 0.0)))
                if total_mass != 0 and np.isfinite(total_com).all():
                    jac = np.zeros((3, 4))
                    jac[:, 0] = -total_moment / total_mass ** 2
                    jac[:, 1:] = np.eye(3) / total_mass
                    cov_com = jac @ cov[:4, :4] @ jac.T
                    com_std = [float(math.sqrt(max(v, 0.0))) for v in np.diag(cov_com)]
                if fit_bias:
                    bias_std = [float(math.sqrt(max(cov[4 + k, 4 + k], 0.0))) for k in range(6)]
        except np.linalg.LinAlgError:
            pass

    prediction = design @ x
    residual = prediction - target
    rms = float(np.sqrt(np.mean(residual ** 2)))
    joint_rms = [float(v) for v in np.sqrt(np.mean(residual.reshape(n_poses, 6) ** 2, axis=0))]
    rms_before = float(np.sqrt(np.mean(target ** 2)))
    joint_rms_before = [float(v) for v in np.sqrt(np.mean(target.reshape(n_poses, 6) ** 2, axis=0))]
    signal2 = float(np.sum(target ** 2))
    fit_ratio = 1.0 - float(np.sum(residual ** 2)) / signal2 if signal2 > 0 else 0.0

    if not math.isfinite(total_mass) or total_mass <= 0:
        issues.append("mass_nonpositive")
    elif total_mass > max_mass_kg:
        issues.append("mass_range")
    if np.isfinite(total_com).all() and float(np.max(np.abs(total_com))) > MAX_COM_M:
        issues.append("com_range")
    if rms > max_rms_nm:
        issues.append("residual")
    if rms_before < min_signal_rms_nm:
        issues.append("signal_too_small")
    elif fit_ratio < 0.5:
        issues.append("fit_ratio")

    limit = min(0.5 * abs(total_mass), max(0.15, 0.25 * abs(total_mass)))
    shift, worst_joint, redundancy_ok = 0.0, None, True
    if solved and total_mass != 0:
        for joint in range(6):
            alt, _ = _leave_one_out(regressor, target, fit_bias, joint,
                                    weights if use_weights else None, max_condition)
            if alt is None:
                redundancy_ok = False
                break
            delta = abs(float(prev_mass + alt[0]) - total_mass)
            if delta > shift:
                shift, worst_joint = delta, joint + 1
        if not redundancy_ok:
            issues.append("no_redundancy")
        elif shift > limit:
            issues.append("mass_shift")

    flat_measured = np.concatenate(measured_rows)
    flat_bare = np.concatenate(bare_rows)
    if flat_measured.std() > 0 and flat_bare.std() > 0:
        correlation = float(np.corrcoef(flat_measured, flat_bare)[0, 1])
        if correlation < -0.5:
            warnings.append("力矩方向可能与 URDF 关节正向相反，请核对符号后再使用结果。")
        elif correlation < 0.2:
            warnings.append("力矩读数与 URDF 裸臂重力模型相关性低，请核对零位、单位或控制柜是否已补偿重力。")
    else:
        correlation = None

    current_check, current_warnings = _current_check(measured_rows, current_rows)
    warnings.extend(current_warnings)
    sanity, sanity_warnings = _gripper_sanity(total_mass, total_com)
    warnings.extend(sanity_warnings)
    if prev_mass > 0:
        warnings.append("已以控制柜当前负载为基准拟合增量；控制柜负载质量/质心单位与坐标系未经实机确认，结果需现场核对。")
    paired_count = unpaired = None
    if any("paired" in sample for sample in samples):
        paired_count = sum(1 for sample in samples if sample.get("paired"))
        unpaired = n_poses - paired_count
        if unpaired:
            warnings.append(f"有 {unpaired} 个姿态未做双侧逼近平均，静摩擦可能未完全抵消。")

    finite_mass = total_mass if math.isfinite(total_mass) else None
    finite_com = [float(v) for v in total_com] if np.isfinite(total_com).all() else None
    delta_com = [float(v) for v in delta_moment / delta_mass] if delta_mass != 0 else None
    saved_samples = []
    for sample in samples:
        row = {"q_deg": _six(sample["q_deg"], "关节角").tolist(),
               "torque_nm": _six(sample["torque_nm"], "力矩").tolist()}
        if sample.get("current_a") is not None:
            row["current_a"] = _six(sample["current_a"], "电流").tolist()
        if "paired" in sample:
            row["paired"] = bool(sample.get("paired"))
        saved_samples.append(row)
    return {
        "version": 2, "poses": n_poses, "accepted": not issues,
        "issues": issues, "warnings": warnings,
        "mass_kg": finite_mass,
        "com_m": finite_com,
        "com_mm": [v * 1000 for v in finite_com] if finite_com else None,
        "frame": "J6_Link（URDF 法兰坐标系）",
        "mass_std_kg": mass_std, "com_std_m": com_std,
        "bias_nm": [float(v) for v in bias], "bias_std_nm": bias_std,
        "joint_weights": [float(v) for v in weights.reshape(n_poses, 6)[0]],
        "previous_payload": {"mass_kg": float(prev_mass), "com_m": [float(v) for v in prev_com]},
        "delta_payload": {"mass_kg": delta_mass,
                          "first_moment_kg_m": [float(v) for v in delta_moment],
                          "com_m": delta_com},
        "rms_nm": rms, "joint_rms_nm": joint_rms, "max_rms_nm": max_rms_nm,
        "rms_before_nm": rms_before, "joint_rms_before_nm": joint_rms_before,
        "signal_rms_nm": rms_before, "fit_ratio": fit_ratio,
        "sigma_ratio": ratio if math.isfinite(ratio) else None, "max_condition": max_condition,
        "mass_shift_kg": shift, "mass_shift_limit_kg": limit,
        "worst_omitted_joint": worst_joint,
        "torque_bare_correlation": correlation,
        "gripper_sanity": sanity, "current_check": current_check,
        "paired_poses": paired_count, "unpaired_poses": unpaired,
        "samples": saved_samples,
        "model": {"source": "ms6mt_description/urdf/ms6mt_arm.xacro",
                  "links": 6, "gravity": G,
                  "assumption": "关节力矩为 URDF 关节正向的总静态保持力矩，未做符号或零位修正。"},
    }


def capture_pose(robot, *, duration: float | None = None,
                 interval: float | None = None) -> dict:
    """Read-only static snapshot: sequential samples, no commands sent."""
    duration = CAPTURE_SECONDS if duration is None else duration
    interval = CAPTURE_INTERVAL if interval is None else interval
    frames = []
    start = time.monotonic()
    while True:
        frames.append(feedback_sample(robot))
        if time.monotonic() - start >= duration:
            break
        time.sleep(interval)
    poses, torques, currents = [], [], []
    for frame in frames:
        if frame["position_deg"]["values"] is None or frame["torque_nm"]["values"] is None:
            raise ValueError("关节角或力矩反馈缺失，未采集。")
        for state in (frame["state_before"], frame["state_after"]):
            if not state or any(type(state.get(k)) is not int
                                for k in ("power", "home", "moving", "drag", "recording")):
                raise ValueError("控制柜状态不完整，未采集。")
            if state["moving"] not in (0, 1):
                raise ValueError(f"机械臂运动状态为 {state['moving']}（2 表示运动中），未采集。")
        if frame["state_before"] != frame["state_after"]:
            raise ValueError("采样期间控制柜状态变化，未采集。")
        poses.append(frame["position_deg"]["values"])
        torques.append(frame["torque_nm"]["values"])
        if frame["current_a"]["values"] is not None:
            currents.append(frame["current_a"]["values"])
    poses = np.asarray(poses, dtype=float)
    torques = np.asarray(torques, dtype=float)
    span = float(np.max(np.ptp(poses, axis=0)))
    if span > POSE_SPAN_DEG:
        raise ValueError("采样期间姿态变化超过 0.1°，请保持静止后重试。")
    return {"q_deg": poses.mean(axis=0).tolist(),
            "torque_nm": torques.mean(axis=0).tolist(),
            "torque_std_nm": torques.std(axis=0).tolist(),
            "current_a": (np.mean(currents, axis=0).tolist()
                          if len(currents) == len(frames) else None),
            "pose_span_deg": span, "frames": len(frames),
            "state": frames[0]["state_before"], "sampled": time.time()}


def combine_pair(first: dict, second: dict,
                 *, tolerance_deg: float = PAIR_TOLERANCE_DEG) -> dict:
    """Average two captures of the same pose approached from opposite sides."""
    q1 = _six(first.get("q_deg"), "关节角")
    q2 = _six(second.get("q_deg"), "关节角")
    difference = float(np.max(np.abs(q1 - q2)))
    if difference > tolerance_deg:
        raise ValueError(f"两次采集姿态相差 {difference:.2f}°，超过 {tolerance_deg}°；请回到同一姿态后重试。")
    t1 = _six(first.get("torque_nm"), "力矩")
    t2 = _six(second.get("torque_nm"), "力矩")
    current = None
    if first.get("current_a") is not None and second.get("current_a") is not None:
        current = ((_six(first["current_a"], "电流") + _six(second["current_a"], "电流")) / 2).tolist()
    std1 = np.asarray(first.get("torque_std_nm", [0.0] * 6), dtype=float)
    std2 = np.asarray(second.get("torque_std_nm", [0.0] * 6), dtype=float)
    return {"q_deg": ((q1 + q2) / 2).tolist(),
            "torque_nm": ((t1 + t2) / 2).tolist(),
            "torque_std_nm": np.maximum(std1, std2).tolist(),
            "current_a": current,
            "pose_span_deg": max(first.get("pose_span_deg", 0.0), second.get("pose_span_deg", 0.0)),
            "pair_span_deg": difference,
            "frames": int(first.get("frames", 0)) + int(second.get("frames", 0)),
            "state": first.get("state"), "sampled": time.time(),
            "paired": True, "sides": 2}


def _normalize_limits(limits):
    if limits is None:
        limits = DEFAULT_LIMITS_DEG
    out = []
    for item in limits:
        try:
            low, high = sorted(float(v) for v in item)
        except (TypeError, ValueError) as exc:
            raise ValueError("关节限位无效。") from exc
        if not (math.isfinite(low) and math.isfinite(high)) or low >= high:
            raise ValueError("关节限位无效。")
        out.append((low, high))
    if len(out) != 6:
        raise ValueError("需要六个关节限位。")
    return out


def _pose_design(q_deg, fit_bias: bool = True) -> np.ndarray:
    return _design(payload_regressor(np.radians(_six(q_deg, "关节角"))), fit_bias)


def _normalized_condition(design: np.ndarray):
    if design.size == 0:
        return None
    norms = np.linalg.norm(design, axis=0)
    norms[norms == 0] = 1.0
    singular = np.linalg.svd(design / norms, compute_uv=False)
    if len(singular) < design.shape[1] or singular[-1] <= 0:
        return None
    return float(singular[0] / singular[-1])


def _logdet_score(design: np.ndarray) -> float:
    norms = np.linalg.norm(design, axis=0)
    norms[norms == 0] = 1.0
    normalized = design / norms
    info = normalized.T @ normalized + 1e-6 * np.eye(normalized.shape[1])
    sign, logdet = np.linalg.slogdet(info)
    return float(logdet) if sign > 0 else -math.inf


def suggest_poses(samples, *, count: int = 3, limits=None, fit_bias: bool = True,
                  candidates: int = 400, seed: int = 0) -> dict:
    """D-optimal candidate poses for the payload+bias regressor (read-only)."""
    if type(count) is not int or not 1 <= count <= 6:
        raise ValueError("建议数量须为 1–6。")
    if type(candidates) is not int or not count <= candidates <= 4000:
        raise ValueError("候选数量无效。")
    bounds = _normalize_limits(limits)
    low = np.array([lo for lo, _ in bounds]) + 5.0
    high = np.array([hi for _, hi in bounds]) - 5.0
    if np.any(low >= high):
        raise ValueError("关节限位过窄，无法给出建议姿态。")
    blocks = []
    for sample in samples or []:
        q = sample.get("q_deg") if isinstance(sample, dict) else sample
        blocks.append(_pose_design(q, fit_bias))
    design = np.vstack(blocks) if blocks else np.zeros((0, 10 if fit_bias else 4))
    current_condition = _normalized_condition(design)
    rng = np.random.default_rng(seed)
    pool = rng.uniform(low, high, size=(candidates, 6))
    chosen = []
    for _ in range(count):
        best_score, best_index = -math.inf, 0
        for index, q in enumerate(pool):
            block = _pose_design(q, fit_bias)
            trial = np.vstack([design, block]) if design.size else block
            score = _logdet_score(trial)
            if score > best_score:
                best_score, best_index = score, index
        q = pool[best_index]
        block = _pose_design(q, fit_bias)
        design = np.vstack([design, block]) if design.size else block
        pool = np.delete(pool, best_index, axis=0)
        chosen.append({"q_deg": [round(float(v), 2) for v in q],
                       "score": round(best_score, 4),
                       "predicted_condition": _normalized_condition(design)})
    return {
        "current_condition": current_condition,
        "suggestions": chosen,
        "limits_deg": [[float(lo), float(hi)] for lo, hi in bounds],
        "note": "D-最优候选姿态仅基于重力回归矩阵信息量；需人工核对工作空间、碰撞、线缆和限位后通过点动到达，程序不发送运动。",
    }


def read_limits(robot):
    """Read controller joint limits (read-only); fall back to URDF defaults."""
    limits = []
    try:
        for axis in range(1, 7):
            low, high = sorted(robot.arm.get_limit(axis, timeout=600))
            low, high = float(low), float(high)
            if not (math.isfinite(low) and math.isfinite(high)) or low >= high:
                raise ValueError("关节限位无效")
            limits.append((max(low, -180.0), min(high, 180.0)))
        return limits, "controller"
    except Exception:
        return [tuple(v) for v in DEFAULT_LIMITS_DEG], "urdf_default"


class PayloadState:
    """Read-only payload session state, reusable by the jog or standalone socket."""

    def __init__(self, robot, name: str | None = None):
        self.robot = robot
        self.poses: list[dict] = []
        self.report = None
        self.metadata = {"robot": name, "ip": robot.info.get("ip"),
                         "sdk": robot.info.get("sdk"),
                         "firmware": robot.info.get("firmware"),
                         "no_control_authority": True, "no_gripper": True}
        self.current_payload = None
        self.previous_payload = None
        self.payload_com_unit = None
        self.payload_error = None
        try:
            self.current_payload = list(robot.arm.get_payload(timeout=600))
            self.previous_payload, self.payload_com_unit = parse_controller_payload(self.current_payload)
        except Exception as exc:
            self.payload_error = friendly(exc)
        self.limits, self.limits_source = read_limits(robot)

    def _counts(self):
        return {"count": len(self.poses),
                "paired_count": sum(1 for pose in self.poses if pose.get("paired"))}

    def info(self):
        return {"ready": True, "metadata": self.metadata, "current_payload": self.current_payload,
                "payload_error": self.payload_error, "previous_payload": self.previous_payload,
                "payload_com_unit": self.payload_com_unit,
                "limits_deg": [[float(lo), float(hi)] for lo, hi in self.limits],
                "limits_source": self.limits_source,
                "gripper_reference": dict(GRIPPER_REFERENCE),
                "pair_tolerance_deg": PAIR_TOLERANCE_DEG,
                "min_poses": MIN_POSES, "max_poses": MAX_POSES, **self._counts()}

    def capture(self):
        if len(self.poses) >= MAX_POSES:
            raise ValueError(f"最多采集 {MAX_POSES} 个姿态。")
        pose = capture_pose(self.robot)
        self.poses.append({"q_deg": pose["q_deg"], "torque_nm": pose["torque_nm"],
                           "current_a": pose.get("current_a"), "paired": False})
        self.report = None
        return {"pose": pose, "paired": False, **self._counts()}

    def capture_pair(self):
        if not self.poses:
            raise ValueError("请先采集第一侧姿态，再从另一侧回到同一姿态采集对侧。")
        if self.poses[-1].get("paired"):
            raise ValueError("上一姿态已完成双侧采集，请先移动并采集新姿态。")
        if len(self.poses) >= MAX_POSES:
            raise ValueError(f"最多采集 {MAX_POSES} 个姿态。")
        pose = capture_pose(self.robot)
        combined = combine_pair(self.poses[-1], pose)
        self.poses[-1] = {"q_deg": combined["q_deg"], "torque_nm": combined["torque_nm"],
                          "current_a": combined.get("current_a"), "paired": True}
        self.report = None
        return {"pose": combined, "paired": True, **self._counts()}

    def undo(self):
        if not self.poses:
            raise ValueError("没有可撤销的姿态。")
        self.poses.pop()
        self.report = None
        return {"undo": True, **self._counts()}

    def reset(self):
        self.poses.clear()
        self.report = None
        return {"reset": True, "count": 0, "paired_count": 0}

    def fit(self, previous_override=None, has_override: bool = False):
        if len(self.poses) < MIN_POSES:
            raise ValueError(f"至少需要 {MIN_POSES} 个不同姿态的静态样本。")
        previous = self.previous_payload
        if has_override:
            _normalize_previous(previous_override)
            previous = previous_override
        self.report = fit_payload(list(self.poses), previous_payload=previous)
        self.report["current_payload"] = self.current_payload
        self.report["payload_com_unit_assumed"] = self.payload_com_unit
        return {"report": self.report}

    def suggest(self, count=3):
        return {"suggestions": suggest_poses(list(self.poses), count=count, limits=self.limits)}

    def save(self):
        if self.report is None:
            raise ValueError("请先完成拟合。")
        return {"saved": {"path": save(self.report, self.metadata)}}


def handle_payload_op(payload: PayloadState, op: str, cmd: dict):
    if op == "payload_info":
        return payload.info()
    if op == "payload_capture":
        return payload.capture()
    if op == "payload_pair":
        return payload.capture_pair()
    if op == "payload_undo":
        return payload.undo()
    if op == "payload_fit":
        return payload.fit(cmd.get("previous"), "previous" in cmd)
    if op == "payload_suggest":
        return payload.suggest(cmd.get("count", 3))
    if op == "payload_reset":
        return payload.reset()
    if op == "payload_save":
        return payload.save()
    raise ValueError("不支持的请求。")


def save(report, metadata):
    ROOT.mkdir(parents=True, exist_ok=True)
    name = ("payload_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
            + "_" + secrets.token_hex(4) + ".json")
    path = ROOT / name
    payload = {"version": 2, "created_utc": datetime.now(timezone.utc).isoformat(),
               "metadata": metadata, "report": report,
               "note": "离线模型计算；总质量/质心 = 控制柜当前负载 + 拟合增量；质心位于 URDF J6_Link 法兰系；未写入控制柜负载参数。"}
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, allow_nan=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return str(path)


@router.websocket("/ws/ms6mt-payload/{name}")
async def payload_session(ws: WebSocket, name: str):
    from .utils.config import get_robot_record, is_valid_robot_name
    host = ws.headers.get("host", "")
    if (not ws.client or ws.client.host not in _LOCAL or host.split(":")[0] not in _LOCAL
            or ws.headers.get("origin") != "http://" + host):
        await ws.close(code=1008)
        return
    await ws.accept()
    panel = Panel()
    try:
        record = get_robot_record(name) if is_valid_robot_name(name) else None
        if not record or record.get("model") != "ms6mt":
            raise ValueError("请选择已保存的 MS6MT。")
        first = await asyncio.wait_for(ws.receive_json(), 8)
        if first != {"op": "connect"}:
            raise ValueError("只能以只读方式连接。")
        await run_in_threadpool(panel.start, {"mode": "read", "pgia": False})
        state = await run_in_threadpool(PayloadState, panel.robot, name)
        await ws.send_json(state.info())
        while True:
            cmd = await asyncio.wait_for(ws.receive_json(), 180)
            if not isinstance(cmd, dict):
                raise ValueError("请求格式无效。")
            op = cmd.get("op")
            if op == "disconnect":
                break
            if op == "capture":
                reply = await run_in_threadpool(state.capture)
            elif op == "capture_pair":
                reply = await run_in_threadpool(state.capture_pair)
            elif op == "undo":
                reply = await run_in_threadpool(state.undo)
            elif op == "fit":
                reply = await run_in_threadpool(state.fit, cmd.get("previous"), "previous" in cmd)
            elif op == "suggest":
                reply = await run_in_threadpool(state.suggest, cmd.get("count", 3))
            elif op == "reset":
                reply = await run_in_threadpool(state.reset)
            elif op == "save":
                reply = await run_in_threadpool(state.save)
            else:
                raise ValueError("不支持的请求。")
            await ws.send_json(reply)
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        try:
            await ws.send_json({"error": friendly(exc)})
        except (RuntimeError, WebSocketDisconnect):
            pass
    finally:
        try:
            await run_in_threadpool(panel.close)
        except Exception:
            try:
                await ws.send_json({"error": "连接释放失败，请核对控制柜状态。"})
            except (RuntimeError, WebSocketDisconnect):
                pass
        try:
            await ws.close()
        except (RuntimeError, WebSocketDisconnect):
            pass
