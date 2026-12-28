"""Record one red/blue pair for local synchronization checks. No training or bulk mode."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path
from time import perf_counter

if sys.platform.startswith("linux"):
    os.environ.setdefault("MUJOCO_GL", "egl")

import cv2
import mujoco
import numpy as np
from check_grasp import SCENE
from leforge.grasp_task import (
    LIFT_SCHEMA,
    TASK_SCHEMA,
    TASKS,
    task_feature,
    task_values,
)
from leforge.robot_factory import create_robot_config
from leforge.sim_expert_teleop import SimGraspExpert, _first_env
from leforge.sim_runtime import DEFAULT_TABLETOP_CAMERAS, sim_scene_kwargs
from lerobot.configs.video import RGBEncoderConfig
from lerobot.datasets import LeRobotDataset
from lerobot.robots.sim_robot import SimRobot
from lerobot.utils.constants import ACTION, OBS_ENV_STATE, OBS_STATE, OBS_STR
from lerobot.utils.feature_utils import build_dataset_frame, hw_to_dataset_features

FPS = 30
HOLD_SECONDS = 1.5
STEP_LIMIT = 280 + int(FPS * HOLD_SECONDS)
REPO_ID = "local/so101_rgb_pilot"
ROOT = SCENE.parents[1]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def dump(path, obj):
    path.write_text(json.dumps(obj, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def source_hashes():
    paths = [
        SCENE / name
        for name in (
            "env.py",
            "layout.json",
            "so101_tabletop.xml",
            "robotstudio_so101/so101.xml",
        )
    ]
    paths.extend(
        ROOT / "leforge/leforge" / name
        for name in ("sim_ball_grasp.py", "sim_expert_teleop.py", "grasp_task.py")
    )
    return {
        str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in paths
    }


def thumbnail(rgb):
    return cv2.resize(rgb, (80, 60), interpolation=cv2.INTER_AREA)


def features_for(robot):
    return {
        **hw_to_dataset_features(robot.observation_features, OBS_STR, True),
        **hw_to_dataset_features(robot.action_features, ACTION, True),
        OBS_ENV_STATE: task_feature(),
    }


def capture(robot, ds, folder, task, seed, cameras=DEFAULT_TABLETOP_CAMERAS):
    from OpenGL import GL

    robot.start_episode(seed=seed)
    env = _first_env(robot)
    expert = SimGraspExpert(env, forward_grasps=True, extended=True)
    world = env._world
    require(
        expert.use_top_rgb and not env.grasp_assist and not env.action_smooth,
        "Unexpected expert/assist",
    )
    require(
        env.cameras == cameras and env.instruction == task,
        "Camera or task mismatch",
    )
    # LeRobot fills video codec metadata when the first episode is finalized.
    for key, feature in features_for(robot).items():
        actual = ds.features[key]
        require(
            actual["dtype"] == feature["dtype"]
            and tuple(actual["shape"]) == tuple(feature["shape"])
            and actual["names"] == feature["names"],
            f"Feature drift in {key}",
        )
    initial = {k: getattr(world.data, k).copy() for k in ("qpos", "qvel", "ctrl")}
    ball_xy = {
        name: world.data.xpos[body, :2].round(5).tolist()
        for name, body in world.ball_bodies.items()
    }
    phases, times, states, commands = [], [], [], []
    small = {k: [] for k in env.cameras}
    hashes = {k: [] for k in env.cameras}
    targets = task_values(task)
    expert.reset()
    started = perf_counter()
    while not robot.episode_ended:
        i = len(commands)
        require(i == env._steps and i < STEP_LIMIT, "Invalid step")
        obs = robot.get_observation()
        before = build_dataset_frame(ds.features, {**obs, **targets}, OBS_STR)
        np.testing.assert_array_equal(before[OBS_STATE], world.joint_state())
        times.append(world.data.time)
        for name in env.cameras:
            rgb = before[robot.cameras[name]]
            require(rgb.shape == (480, 640, 3) and rgb.dtype == np.uint8, "Invalid RGB")
            small[name].append(thumbnail(rgb))
            hashes[name].append(hashlib.sha256(rgb).hexdigest())
        values = expert.act(top_rgb=obs["up"])
        require(expert.phase != "miss", "No visual grasp plan")
        phases.append(expert.phase)
        sent = robot.send_action(dict(zip(robot.action_features, values, strict=True)))
        command = build_dataset_frame(ds.features, sent, ACTION)
        np.testing.assert_array_equal(command[ACTION], np.asarray(values, np.float32))
        np.testing.assert_array_equal(
            world.data.ctrl[world.actuators], world.to_ctrl(command[ACTION])
        )
        states.append(before[OBS_STATE])
        commands.append(command[ACTION])
        ds.add_frame({**before, **command, "task": task})
        if (i + 1) % 60 == 0:
            print(task, i + 1, expert.phase, flush=True)
    metrics = {k: float(v[0]) for k, v in robot.latest.metrics.items()}
    require(
        robot.latest.is_success[0]
        and metrics["stable_grasp"]
        and not world.data.warning.number.any()
        and not any(
            metrics[k]
            for k in (
                "ball_state_corrections",
                "grasp_assist_used",
                "collisions",
                "other_ball_contact_steps",
                "limit_violations",
            )
        ),
        "Invalid capture",
    )
    n = len(commands)
    np.testing.assert_allclose(times, np.arange(n) / FPS, atol=1e-9, rtol=0)
    ds.save_episode(parallel_encoding=False)
    elapsed = perf_counter() - started
    # These references are deliberately outside the training dataset.
    np.savez_compressed(
        folder / "reference.npz",
        **initial,
        times=times,
        states=states,
        actions=commands,
        final=world.joint_state(),
        phase=phases,
        **small,
        **{f"sha_{k}": v for k, v in hashes.items()},
    )
    return {
        "task": task,
        "seed": seed,
        "frames": n,
        "metrics": metrics,
        "seconds_with_encoding": elapsed,
        "renderer": GL.glGetString(GL.GL_RENDERER).decode(),
        "randomize": env.randomize,
        "initial_rgb_sha256": {k: v[0] for k, v in hashes.items()},
        "initial_balls_xy_m": ball_xy,
    }


def record(out, seed, *, lift_view=False, split="pilot"):
    cv2.setNumThreads(1)
    sources = source_hashes()
    out.mkdir(parents=True, exist_ok=False)
    schema = LIFT_SCHEMA if lift_view else TASK_SCHEMA
    cameras = schema.get("cameras", DEFAULT_TABLETOP_CAMERAS)
    dump(out / "grasp_task.json", schema)
    episodes = []
    ds = None
    started = perf_counter()
    try:
        for idx, task in enumerate(TASKS):
            cfg = create_robot_config(backend="sim", sim_env=str(SCENE), sim_task=task)
            cfg.env.make_env_kwargs = sim_scene_kwargs(
                instruction=task,
                cameras=cameras,
                episode_length=STEP_LIMIT,
                grasp_assist=False,
                action_smooth=0,
                extra={"grasp_hold_seconds": HOLD_SECONDS},
            )
            robot = SimRobot(cfg)
            try:
                robot.connect()
                if ds is None:
                    ds = LeRobotDataset.create(
                        REPO_ID,
                        root=out / "dataset",
                        robot_type=robot.robot_type,
                        features=features_for(robot),
                        fps=FPS,
                        use_videos=True,
                        streaming_encoding=True,
                        encoder_queue_maxsize=3,
                        encoder_threads=1,
                        rgb_encoder=RGBEncoderConfig(
                            vcodec="h264", preset="fast", crf=23
                        ),
                    )
                folder = out / f"episode-{idx}"
                folder.mkdir()
                row = capture(robot, ds, folder, task, seed, cameras)
                episodes.append(row)
                dump(folder / "capture.json", row)
                print(task, row["frames"], "saved", flush=True)
            finally:
                robot.disconnect()
    finally:
        if ds is not None:
            ds.finalize()
    write_manifest(out, episodes, sources, cameras=cameras, split=split)
    print("Run elapsed seconds", perf_counter() - started)


def write_manifest(
    out, episodes, sources, *, cameras=DEFAULT_TABLETOP_CAMERAS, split="pilot"
):
    require(
        episodes[0]["initial_rgb_sha256"] == episodes[1]["initial_rgb_sha256"],
        "Unpaired initial images",
    )
    # An isolated pilot bundle carries the source revision, never the local Git database.
    revision = ROOT / "source-revision.txt"
    if revision.is_file():
        head = revision.read_text(encoding="utf-8").strip()
    else:
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        ).stdout.strip()
    dump(
        out / "manifest.json",
        {
            "episodes": episodes,
            "variant": "center",
            "split": split,
            "fps": FPS,
            "hold_seconds": HOLD_SECONDS,
            "grasp_assist": False,
            "camera_map": cameras,
            "resolution_hw": [480, 640],
            "expert": {"forward_grasps": True, "extended": True},
            "git_head": head,
            "sha256": sources,
            "mujoco": mujoco.__version__,
            "python": platform.python_version(),
            "versions": {k: version(k) for k in ("lerobot", "torch", "av")},
            "capture_seconds": sum(row["seconds_with_encoding"] for row in episodes),
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=1400000)
    parser.add_argument("--lift-view", action="store_true")
    args = parser.parse_args()
    record(args.out.resolve(), args.seed, lift_view=args.lift_view)
