"""Compare scene checks across hosts and fit joint tracking from paired recordings."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from check_scene import HERE, load_scene


def compare(reference: dict, candidate: dict, joint_atol: float, position_atol: float) -> dict:
    for field in ("scene", "seed"):
        if reference[field] != candidate[field]:
            raise ValueError(f"两份报告的 {field} 不一致")

    def indexed(report):
        rows = {(row["task"], row["split"], row["variant"]): row for row in report["rows"]}
        if not rows or len(rows) != len(report["rows"]):
            raise ValueError("报告为空或包含重复的任务变体")
        return rows

    left, right = indexed(reference), indexed(candidate)
    if left.keys() != right.keys():
        raise ValueError("两份报告的任务变体集合不一致")
    rows = []
    for key, base in sorted(left.items()):
        other = right[key]
        joint_error = np.max(np.abs(np.asarray(base["joints"]) - other["joints"]))
        pos_error = max(
            np.max(np.abs(np.asarray(position) - other["positions_cm"][name]))
            for name, position in base["positions_cm"].items()
        )
        progress = ("target", "reward", "terminated", "truncated")
        rows.append(
            {
                "task": key[0],
                "split": key[1],
                "variant": key[2],
                "joint_max_error_deg": float(joint_error),
                "object_max_error_cm": float(pos_error),
                "frame_match": base["frames"] == other["frames"],
                "physics_match": bool(
                    joint_error <= joint_atol
                    and pos_error <= position_atol
                    and base["repeatable"]
                    and other["repeatable"]
                    and all(base[field] == other[field] for field in progress)
                ),
            }
        )
    return {
        "physics_match": all(row["physics_match"] for row in rows),
        "frames_match": all(row["frame_match"] for row in rows),
        "joint_atol_deg": joint_atol,
        "position_atol_cm": position_atol,
        "reference": {key: reference.get(key) for key in ("mujoco", "gl")},
        "candidate": {key: candidate.get(key) for key in ("mujoco", "gl")},
        "rows": rows,
    }


def read_episode(root: Path, episode: int, limit: int) -> tuple[np.ndarray, np.ndarray]:
    import pyarrow.parquet as pq

    tables = []
    for file in sorted((root / "data").glob("chunk-*/*.parquet")):
        table = pq.read_table(
            file,
            columns=["frame_index", "observation.state", "action"],
            filters=[("episode_index", "=", episode)],
        )
        if len(table):
            tables.append(table.to_pandas())
    if not tables:
        raise ValueError(f"{root} 没有 episode {episode}")
    import pandas as pd

    data = pd.concat(tables).sort_values("frame_index").iloc[:limit]
    if len(data) < 3 or not np.array_equal(data["frame_index"], np.arange(len(data))):
        raise ValueError(f"episode {episode} 至少需要 3 帧连续数据")
    state = np.stack(data["observation.state"]).astype(np.float64)
    action = np.stack(data["action"]).astype(np.float64)
    if (
        state.shape != action.shape
        or state.shape[1] != 6
        or not (np.isfinite(state).all() and np.isfinite(action).all())
    ):
        raise ValueError("输入须为连续有限的 SO-101 六列状态和绝对位置指令")
    return state, action


def replay(env, mujoco, state, action, gain, damping, delay):
    env.initial_joints = state[0].copy()
    env.reset(seed=0)
    world = env._world
    model, data = world.model, world.data
    actuators = world.actuators
    dofs = model.jnt_dofadr[model.actuator_trnid[actuators, 0]]
    gain0 = model.actuator_gainprm[actuators, 0].copy()
    bias0 = model.actuator_biasprm[actuators, 1].copy()
    damping0 = model.dof_damping[dofs].copy()
    output = [world.joint_state()]
    try:
        model.actuator_gainprm[actuators, 0] = gain0 * gain
        model.actuator_biasprm[actuators, 1] = bias0 * gain
        model.dof_damping[dofs] = damping0 * damping
        for i in range(len(action) - 1):
            target = state[0] if i < delay else action[i - delay]
            data.ctrl[actuators] = world.to_ctrl(target)
            mujoco.mj_step(model, data, nstep=world.substeps)
            output.append(world.joint_state())
    finally:
        model.actuator_gainprm[actuators, 0] = gain0
        model.actuator_biasprm[actuators, 1] = bias0
        model.dof_damping[dofs] = damping0
    return np.stack(output)


def fit(args) -> dict:
    from scipy.optimize import minimize

    reader = load_scene(args.scene)
    import mujoco

    meta = json.loads((args.dataset / "meta/info.json").read_text(encoding="utf-8"))
    expected = [
        "shoulder_pan.pos",
        "shoulder_lift.pos",
        "elbow_flex.pos",
        "wrist_flex.pos",
        "wrist_roll.pos",
        "gripper.pos",
    ]
    for key in ("observation.state", "action"):
        if meta["features"][key].get("names") != expected:
            raise ValueError(f"{key} 的列需按 SO-101 顺序命名 {expected}")
    train = read_episode(args.dataset, args.train, args.frames)
    holdout = read_episode(args.dataset, args.holdout, args.frames)
    if np.ptp(train[1][:, :5], axis=0).max() < 2:
        raise ValueError("拟合片段的关节指令变化太小，无法估计响应参数")
    env = reader.SO101Env(fps=int(meta["fps"]), cameras={}, randomize={"joints": 0.0})

    def error(episode, gain, damping, delay):
        state, action = episode
        return (replay(env, mujoco, state, action, gain, damping, delay) - state)[1:]

    def metrics(episode, gain, damping, delay):
        delta = error(episode, gain, damping, delay)
        return {
            "mae": np.mean(np.abs(delta), axis=0).tolist(),
            "rmse": np.sqrt(np.mean(np.square(delta), axis=0)).tolist(),
        }

    try:
        candidates = []

        def cost(weights, delay):
            residual = error(train, *weights, delay)[:, :5]
            return float(np.sum(np.hypot(1.0, residual) - 1.0))

        for delay in range(args.max_delay + 1):
            weights = min(
                ((gain, damping) for gain in (0.6, 1, 1.4, 2) for damping in (0.5, 1, 1.5, 3)),
                key=lambda weights, delay=delay: cost(weights, delay),
            )
            candidates.append((cost(weights, delay), delay, weights))
        for _, delay, weights in sorted(candidates)[:2]:
            # Contacts can make finite differences noisy. Refine the lowest-cost
            # coarse candidates with a bounded derivative-free search.
            result = minimize(
                cost,
                weights,
                args=(delay,),
                method="Powell",
                bounds=[(0.4, 2.5), (0.2, 4.0)],
                options={"maxfev": 60, "xtol": 0.01},
            )
            candidates.append((float(result.fun), delay, tuple(result.x)))
        _, delay, (gain, damping) = min(candidates, key=lambda result: result[0])
        return {
            "dataset": str(args.dataset),
            "train_episode": args.train,
            "holdout_episode": args.holdout,
            "joint_names": expected,
            "units": ["deg"] * 5 + ["gripper_0_100"],
            "fit": {
                "gain_multiplier": float(gain),
                "damping_multiplier": float(damping),
                "delay_frames": delay,
                "delay_ms": delay * 1000 / meta["fps"],
            },
            "train": {"baseline": metrics(train, 1, 1, 0), "fitted": metrics(train, gain, damping, delay)},
            "holdout": {
                "baseline": metrics(holdout, 1, 1, 0),
                "fitted": metrics(holdout, gain, damping, delay),
            },
        }
    finally:
        env.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    compare_cmd = modes.add_parser("compare")
    compare_cmd.add_argument("reference", type=Path)
    compare_cmd.add_argument("candidate", type=Path)
    compare_cmd.add_argument("--joint-atol", type=float, default=0.01)
    compare_cmd.add_argument("--position-atol", type=float, default=0.02)
    fit_cmd = modes.add_parser("fit")
    fit_cmd.add_argument("--dataset", type=Path, required=True)
    fit_cmd.add_argument("--scene", type=Path, default=HERE / "so101-tabletop-mujoco")
    fit_cmd.add_argument("--train", type=int, required=True)
    fit_cmd.add_argument("--holdout", type=int, required=True)
    fit_cmd.add_argument("--frames", type=int, default=300)
    fit_cmd.add_argument("--max-delay", type=int, default=5)
    for command in (compare_cmd, fit_cmd):
        command.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    if args.mode == "compare":
        result = compare(
            json.loads(args.reference.read_text()),
            json.loads(args.candidate.read_text()),
            args.joint_atol,
            args.position_atol,
        )
    else:
        if args.train == args.holdout or args.frames < 3 or args.max_delay < 0:
            parser.error("请选择不同的训练与留出回合，至少 3 帧，延迟上限不能为负")
        result = fit(args)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(args.out)
    return 0 if result.get("physics_match", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
