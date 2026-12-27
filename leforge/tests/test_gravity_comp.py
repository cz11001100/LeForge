import numpy as np
import pytest
from fastapi import HTTPException

from leforge.gravity_comp import (
    GravitySolveRequest,
    gravity_torques,
    handle_gravity_joints,
    handle_gravity_solve,
)


def test_gravity_torques_at_zero():
    tau = gravity_torques({})
    # SO-101 零位（大臂水平）实测口径：肩 0.539 / 肘 0.453 / 腕 0.117 N·m
    assert tau["shoulder_lift"] == pytest.approx(0.539, abs=0.01)
    assert tau["elbow_flex"] == pytest.approx(0.453, abs=0.01)
    assert tau["wrist_flex"] == pytest.approx(0.117, abs=0.01)
    # 立轴 shoulder_pan 重力矩恒为 0
    assert abs(tau["shoulder_pan"]) < 1e-4


def test_joints_listing():
    data = handle_gravity_joints()
    names = [j["name"] for j in data["joints"]]
    assert names == ["shoulder_lift", "elbow_flex", "wrist_flex"]
    for j in data["joints"]:
        assert j["limit_deg"][0] < j["limit_deg"][1]
        assert j["default_range_deg"][0] < j["default_range_deg"][1]


@pytest.mark.parametrize(
    "joint,min_deg,max_deg",
    [("shoulder_lift", -30.0, 100.0), ("elbow_flex", -95.0, 95.0), ("wrist_flex", -95.0, 95.0)],
)
def test_solve_residual_is_small(joint, min_deg, max_deg):
    res = handle_gravity_solve(GravitySolveRequest(joint=joint, min_deg=min_deg, max_deg=max_deg))
    assert res["spring"]["k_n_per_mm"] > 0
    assert res["spring"]["free_len_mm"] > 0
    assert len(res["samples_deg"]) == len(res["gravity_torque_nm"])
    assert len(res["residual_nm"]) == len(res["samples_deg"])
    # 加弹簧后残余力矩必须显著小于原始重力矩
    assert res["metrics"]["max_residual_nm"] < 0.5 * res["metrics"]["max_gravity_nm"]
    # 残余曲线 = 重力 + 弹簧（数值上逐点成立）
    for g, s, r in zip(res["gravity_torque_nm"], res["spring_torque_nm"], res["residual_nm"]):
        assert r == pytest.approx(g + s, abs=2e-4)


def test_invalid_requests():
    with pytest.raises(HTTPException):
        handle_gravity_solve(GravitySolveRequest(joint="nope", min_deg=0, max_deg=50))
    with pytest.raises(HTTPException):
        handle_gravity_solve(GravitySolveRequest(joint="elbow_flex", min_deg=0, max_deg=5))
