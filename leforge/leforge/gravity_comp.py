"""SO-101 重力补偿：URDF 重力矩计算 + 拉簧挂点/刚度求解。

单位约定：长度 mm、角度输入 deg（内部 rad）、力矩 N·m、刚度 N/mm。
挂点约定（关节局部系，z 为该关节转轴）：
  A 点固定在父侧连杆 —— 零位系极坐标 (r_a, phi_a)；
  B 点固连子侧连杆 —— 随关节角 q 旋转的极坐标 (r_b, phi_b)。
张力弹簧 F = k·max(0, L - L0)，对关节轴取矩，与重力矩叠加求残余。
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import HTTPException
from pydantic import BaseModel, Field

_URDF_PATH = Path(__file__).resolve().parent / "assets" / "so101_leader_new_calib.urdf"

JOINT_INFO: dict[str, dict[str, Any]] = {
    "shoulder_lift": {
        "label": "肩 Shoulder Lift",
        "default_range_deg": (-30.0, 100.0),
    },
    "elbow_flex": {
        "label": "肘 Elbow Flex",
        "default_range_deg": (-95.0, 95.0),
    },
    "wrist_flex": {
        "label": "腕 Wrist Flex",
        "default_range_deg": (-95.0, 95.0),
    },
}


class GravitySolveRequest(BaseModel):
    joint: str
    min_deg: float
    max_deg: float
    max_stretch: float = Field(default=3.0, ge=1.2, le=5.0)


def _rpy_to_R(r: float, p: float, y: float) -> np.ndarray:
    cr, sr = np.cos(r), np.sin(r)
    cp, sp = np.cos(p), np.sin(p)
    cy, sy = np.cos(y), np.sin(y)
    Rz = np.array([[cy, -sy, 0], [sy, cy, 0], [0, 0, 1]])
    Ry = np.array([[cp, 0, sp], [0, 1, 0], [-sp, 0, cp]])
    Rx = np.array([[1, 0, 0], [0, cr, -sr], [0, sr, cr]])
    return Rz @ Ry @ Rx


def _Rz(q: float | np.ndarray) -> np.ndarray:
    c, s = np.cos(q), np.sin(q)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


@lru_cache(maxsize=1)
def _model() -> tuple[dict[str, dict], dict[str, dict]]:
    root = ET.parse(_URDF_PATH).getroot()
    links: dict[str, dict] = {}
    for el in root.findall("link"):
        inr = el.find("inertial")
        mass, com = 0.0, np.zeros(3)
        if inr is not None and inr.find("mass") is not None:
            mass = float(inr.find("mass").get("value"))
            o = inr.find("origin")
            if o is not None:
                com = np.array([float(v) for v in o.get("xyz").split()])
        links[el.get("name")] = {"mass": mass, "com": com}

    joints: dict[str, dict] = {}
    for el in root.findall("joint"):
        origin = el.find("origin")
        xyz = (
            np.array([float(v) for v in origin.get("xyz").split()])
            if origin is not None
            else np.zeros(3)
        )
        rpy = (
            [float(v) for v in origin.get("rpy").split()]
            if origin is not None
            else [0.0, 0.0, 0.0]
        )
        limit = el.find("limit")
        lims = (
            (float(limit.get("lower")), float(limit.get("upper")))
            if limit is not None
            else None
        )
        joints[el.get("name")] = {
            "type": el.get("type"),
            "xyz": xyz,
            "R": _rpy_to_R(*rpy),
            "parent": el.find("parent").get("link"),
            "child": el.find("child").get("link"),
            "lim": lims,
        }
    return links, joints


def _link_poses(joints: dict[str, dict], qs: dict[str, float]) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    poses: dict[str, tuple[np.ndarray, np.ndarray]] = {}

    def walk(link: str, R: np.ndarray, t: np.ndarray) -> None:
        poses[link] = (R, t)
        for name, j in joints.items():
            if j["parent"] != link:
                continue
            Rn = R @ j["R"]
            tn = t + R @ j["xyz"]
            if j["type"] == "revolute":
                Rn = Rn @ _Rz(qs.get(name, 0.0))
            walk(j["child"], Rn, tn)

    walk("base_link", np.eye(3), np.zeros(3))
    return poses


def _descendant_links(joints: dict[str, dict], child: str) -> list[str]:
    out: list[str] = []
    stack = [child]
    while stack:
        link = stack.pop()
        out.append(link)
        for j in joints.values():
            if j["parent"] == link:
                stack.append(j["child"])
    return out


@lru_cache(maxsize=1)
def _descendants() -> dict[str, list[str]]:
    _, joints = _model()
    return {name: _descendant_links(joints, j["child"]) for name, j in joints.items()}


def gravity_torques(q_rad: dict[str, float]) -> dict[str, float]:
    """各转动关节重力矩[N·m]，其余关节取 q_rad 中给定值（默认 0）。"""
    links, joints = _model()
    poses = _link_poses(joints, q_rad)
    desc = _descendants()
    g = np.array([0.0, 0.0, -9.81])
    out: dict[str, float] = {}
    for name, j in joints.items():
        if j["type"] != "revolute":
            continue
        Rp, tp = poses[j["parent"]]
        R0 = Rp @ j["R"]
        tj = tp + Rp @ j["xyz"]
        axis = R0[:, 2]
        tau = 0.0
        for link in desc[name]:
            m = links[link]["mass"]
            if m <= 0:
                continue
            Rl, tl = poses[link]
            com_w = tl + Rl @ links[link]["com"]
            tau += float(np.dot(np.cross(com_w - tj, m * g), axis))
        out[name] = tau
    return out


def _child_dir_deg(joint: str) -> float | None:
    """子连杆方向在关节零位系中的角度[deg]（指向下一个转动关节）。"""
    _, joints = _model()
    child = joints[joint]["child"]
    for j in joints.values():
        if j["parent"] == child and j["type"] == "revolute":
            x, y = j["xyz"][0], j["xyz"][1]
            if abs(x) + abs(y) < 1e-9:
                continue
            return float(np.rad2deg(np.arctan2(y, x)))
    return None


def _gravity_curve(joint: str, degs: np.ndarray) -> np.ndarray:
    return np.array([gravity_torques({joint: float(np.deg2rad(d))})[joint] for d in degs])


def _spring_torque(
    theta_rad: np.ndarray,
    r_a: float,
    phi_a: float,
    r_b: float,
    phi_b: float,
    k: float,
    l0: float,
) -> tuple[np.ndarray, np.ndarray]:
    A = np.array([r_a * np.cos(np.deg2rad(phi_a)), r_a * np.sin(np.deg2rad(phi_a))])
    ang_b = np.deg2rad(phi_b) + theta_rad
    B = np.stack([r_b * np.cos(ang_b), r_b * np.sin(ang_b)], axis=1)
    d = A[None, :] - B
    L = np.linalg.norm(d, axis=1)
    ext = np.maximum(0.0, L - l0)
    f = d / np.maximum(L, 1e-9)[:, None] * (k * ext)[:, None]
    tau = (B[:, 0] * f[:, 1] - B[:, 1] * f[:, 0]) / 1000.0
    return tau, L


_R_GRID = (12.0, 16.0, 20.0, 25.0, 30.0)
_PHI_STEP = 15


def _solve_best(joint: str, degs: np.ndarray, tg: np.ndarray, max_stretch: float, l0_min: float = 10.0) -> dict:
    theta = np.deg2rad(degs)
    best: dict | None = None
    for r_a in _R_GRID:
        for phi_a in range(0, 360, _PHI_STEP):
            A = np.array([r_a * np.cos(np.deg2rad(phi_a)), r_a * np.sin(np.deg2rad(phi_a))])
            for r_b in _R_GRID:
                for phi_b in range(0, 360, _PHI_STEP):
                    ang_b = np.deg2rad(phi_b) + theta
                    B = np.stack([r_b * np.cos(ang_b), r_b * np.sin(ang_b)], axis=1)
                    d = A[None, :] - B
                    L = np.linalg.norm(d, axis=1)
                    if L.min() <= 1e-6:
                        continue
                    lo = max(L.max() / max_stretch, l0_min)
                    hi = L.min()
                    if hi <= lo:
                        continue
                    L0s = np.linspace(max(lo, 8.0), hi, 25)
                    ext = np.maximum(0.0, L[None, :] - L0s[:, None])
                    fx = d[None, :, 0] / L[None, :] * ext
                    fy = d[None, :, 1] / L[None, :] * ext
                    tu = (B[None, :, 0] * fy - B[None, :, 1] * fx) / 1000.0
                    den = np.sum(tu * tu, axis=1)
                    ok = den > 1e-12
                    k = -(tu @ tg) / np.where(ok, den, 1e9)
                    k = np.where(ok & (k > 0), k, 0.0)
                    res = tg[None, :] + k[:, None] * tu
                    rms = np.sqrt(np.mean(res * res, axis=1))
                    rms = np.where(k > 0, rms, 1e9)
                    i = int(np.argmin(rms))
                    if rms[i] >= 1e8:
                        continue
                    if best is None or rms[i] < best["rms"]:
                        best = {
                            "rms": float(rms[i]),
                            "max_residual": float(np.max(np.abs(res[i]))),
                            "k": float(k[i]),
                            "l0": float(L0s[i]),
                            "r_a": r_a,
                            "phi_a": phi_a,
                            "r_b": r_b,
                            "phi_b": phi_b,
                            "l_min": float(L.min()),
                            "l_max": float(L.max()),
                        }
    if best is None:
        raise HTTPException(
            status_code=422,
            detail="该工作区间内找不到可行弹簧解（伸长倍数约束过严或区间过宽）",
        )
    return best


@lru_cache(maxsize=64)
def _solve_cached(joint: str, min_deg: float, max_deg: float, max_stretch: float) -> dict[str, Any]:
    n = max(2, int(round((max_deg - min_deg) / 4.0)) + 1)
    degs = np.linspace(min_deg, max_deg, n)
    tg = _gravity_curve(joint, degs)
    best = _solve_best(joint, degs, tg, max_stretch)
    theta = np.deg2rad(degs)
    ts, L = _spring_torque(
        theta, best["r_a"], best["phi_a"], best["r_b"], best["phi_b"], best["k"], best["l0"]
    )
    residual = tg + ts
    zero_idx = int(np.argmin(np.abs(degs)))
    return {
        "joint": joint,
        "label": JOINT_INFO[joint]["label"],
        "range_deg": [min_deg, max_deg],
        "samples_deg": [round(float(d), 2) for d in degs],
        "gravity_torque_nm": [round(float(v), 4) for v in tg],
        "spring_torque_nm": [round(float(v), 4) for v in ts],
        "residual_nm": [round(float(v), 4) for v in residual],
        "spring": {
            "k_n_per_mm": round(best["k"], 3),
            "free_len_mm": round(best["l0"], 1),
            "length_min_mm": round(best["l_min"], 1),
            "length_max_mm": round(best["l_max"], 1),
            "max_stretch": round(best["l_max"] / best["l0"], 2),
            "anchor_a": {"r_mm": best["r_a"], "phi_deg": best["phi_a"]},
            "anchor_b": {"r_mm": best["r_b"], "phi_deg": best["phi_b"]},
        },
        "metrics": {
            "max_gravity_nm": round(float(np.max(np.abs(tg))), 4),
            "max_residual_nm": round(float(np.max(np.abs(residual))), 4),
            "rms_residual_nm": round(float(np.sqrt(np.mean(residual ** 2))), 4),
            "gravity_at_zero_nm": round(float(tg[zero_idx]), 4),
        },
        "child_dir_deg": _child_dir_deg(joint),
    }


def handle_gravity_joints() -> dict[str, Any]:
    _, joints = _model()
    joints_out = []
    for name, info in JOINT_INFO.items():
        lim = joints[name]["lim"]
        joints_out.append(
            {
                "name": name,
                "label": info["label"],
                "limit_deg": [round(float(np.rad2deg(lim[0])), 1), round(float(np.rad2deg(lim[1])), 1)],
                "default_range_deg": list(info["default_range_deg"]),
                "child_dir_deg": _child_dir_deg(name),
            }
        )
    return {"joints": joints_out}


def handle_gravity_solve(request: GravitySolveRequest) -> dict[str, Any]:
    if request.joint not in JOINT_INFO:
        raise HTTPException(status_code=422, detail=f"unknown joint: {request.joint}")
    if request.max_deg - request.min_deg < 10.0:
        raise HTTPException(status_code=422, detail="工作区间至少 10°")
    return _solve_cached(request.joint, request.min_deg, request.max_deg, request.max_stretch)
