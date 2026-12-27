"""Headless 6R MuJoCo fixture and scripted policy for exercising the protocol.

The policy knows the initial target pose. The object moves only by physics.
No Psi assets or learned weights are used.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from xml.etree import ElementTree as ET

import mujoco
import numpy as np


@lru_cache(maxsize=2)
def _model(shape: str) -> mujoco.MjModel:
    tree = ET.parse(Path(__file__).with_name("arm.xml"))
    if shape == "cylinder":
        target = tree.find(".//geom[@name='object']")
        target.set("type", "cylinder")
        target.set("size", "0.020 0.022")
    elif shape != "cube":
        raise ValueError(f"Unexpected target {shape}")
    return mujoco.MjModel.from_xml_string(
        ET.tostring(tree.getroot(), encoding="unicode")
    )


def _ik(x: float, y: float, z: float, yaw: float) -> np.ndarray:
    """Level grasp with finger centers at (x, y, z), matching arm.xml."""
    a, b = 0.25, 0.24
    r, down = np.hypot(x, y), 0.24 - (z + 0.10)
    base = np.arctan2(y, x)
    elbow = np.arccos((r**2 + down**2 - a**2 - b**2) / (2 * a * b))
    shoulder = np.arctan2(down, r) - np.arctan2(
        b * np.sin(elbow), a + b * np.cos(elbow)
    )
    return np.array([base, shoulder, elbow, -shoulder - elbow, 0.0, yaw - base])


def _ramp(t: np.ndarray, start: float, end: float) -> np.ndarray:
    s = np.clip((t - start) / (end - start), 0, 1)
    return s**2 * (3 - 2 * s)


class Proxy:
    shapes = ("cube", "cylinder")
    name = "scripted_6r"
    grip_unit = "half_opening_m"

    def __init__(self, dt: float):
        self.dt = dt

    def reset(self, seed: int, shape: str) -> np.ndarray:
        self.model = m = _model(shape)
        self.substeps = round(self.dt / m.opt.timestep)
        if self.substeps < 1 or not np.isclose(self.dt, self.substeps * m.opt.timestep):
            raise ValueError("dt must be a positive multiple of the MuJoCo timestep")
        self.data = d = mujoco.MjData(m)
        self.target = m.geom("object").id
        self.pads = {m.geom("left_pad").id, m.geom("right_pad").id}
        rng = np.random.default_rng(seed)
        x, y, yaw = rng.uniform([0.29, -0.09, -0.5], [0.39, 0.09, 0.5])
        self.home = _ik(0.27, -0.12, 0.18, 0)
        self.above = _ik(x, y, 0.18, yaw)
        self.pick = _ik(x, y, 0.026, yaw)
        d.qpos[:6] = self.home
        d.qpos[6:8] = 0.044
        d.ctrl[:] = d.qpos[:8]
        obj = d.joint("target_free").qpos
        obj[:2] = [x, y]
        obj[3:] = [np.cos(yaw / 2), 0, 0, np.sin(yaw / 2)]
        self.z0 = float(obj[2])
        mujoco.mj_forward(m, d)
        return self.home.copy()

    def predict(
        self, step: int, observation: np.ndarray, horizon: int
    ) -> tuple[np.ndarray, np.ndarray]:
        """Replan the approach, descent, pinch and lift from noisy feedback."""
        t = (step + np.arange(horizon + 1))[:, None] * self.dt
        nominal = self.home + _ramp(t, 0, 1.0) * (self.above - self.home)
        nominal += (_ramp(t, 1, 2) - _ramp(t, 2.6, 3.6)) * (self.pick - self.above)
        residual = 0.5 * (observation - nominal[0]) * np.exp(-(t[1:] - t[0]) / 0.25)
        grip = 0.044 - 0.032 * _ramp(t[1:, 0], 2.1, 2.45)
        return nominal[1:] + residual, grip

    def step(
        self, target: np.ndarray, grip: float
    ) -> tuple[np.ndarray, np.ndarray, float, bool]:
        m, d = self.model, self.data
        d.ctrl[:6] = np.clip(target, *m.actuator_ctrlrange[:6].T)
        d.ctrl[6:] = grip
        mujoco.mj_step(m, d, nstep=self.substeps)
        contact = any(
            self.target in c.geom and bool(self.pads.intersection(c.geom))
            for c in d.contact
        )
        lift = float(d.joint("target_free").qpos[2] - self.z0)
        return d.ctrl[:6].copy(), d.qpos[:6].copy(), lift, contact

    def close(self) -> None:
        pass
