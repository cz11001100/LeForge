"""Train SAC inside MuJoCo and evaluate the policy on fixed holdout seeds."""

from __future__ import annotations

import argparse
import json
import os
import signal
from pathlib import Path
from tempfile import TemporaryDirectory

import gymnasium as gym
import numpy as np
from check_scene import HERE, load_scene, scene_profile, scene_variants


class SO101StateEnv(gym.Env):
    """State-based policy with ground-truth world positions and joint increments."""

    def __init__(self, scene: Path, task: str, variants: list[dict], max_steps: int):
        self.module = load_scene(scene)
        self.task = task
        self.variants = {item["name"]: item for item in variants}
        self.max_steps = max_steps
        self.action_space = gym.spaces.Box(-1, 1, shape=(6,), dtype=np.float32)
        self.observation_space = gym.spaces.Box(-np.inf, np.inf, shape=(20,), dtype=np.float32)
        self.env = None
        self.variant = None

    def reset(self, *, seed=None, options=None):
        super().reset(seed=seed)
        variant = (options or {}).get("variant")
        if variant is None:
            variant = str(self.np_random.choice(tuple(self.variants)))
        if variant != self.variant:
            self.close()
            self.env = self.module.SO101Env(
                instruction=self.task,
                episode_length=self.max_steps,
                randomize=self.variants[variant].get("randomize", {}),
                cameras={},
                observation_width=128,
                observation_height=128,
            )
            self.variant = variant
        episode_seed = seed if seed is not None else int(self.np_random.integers(0, 2**32))
        obs, info = self.env.reset(seed=episode_seed)
        state, self.previous_potential = self._state(obs)
        return state, info

    def _state(self, obs):
        world = self.env._world
        body = world.ball_bodies[self.env._target_ball]
        dof = world.model.body_dofadr[body]
        ball = world.data.xpos[body]
        hand = world.data.site_xpos[self.env._grasp_site]
        destination = ball.copy()
        if self.env._goal == "place_in_bin":
            destination[:] = world.data.site_xpos[self.env._bin_interior]
        elif self.env._goal == "place_on_plate":
            destination[:] = world.data.xpos[self.env._plate]
        lift = np.clip((ball[2] - self.env._ball_z0) / 0.05, 0, 1)
        lift_progress = min(1, self.env._max_lift / 0.05)
        reach_cost = np.linalg.norm(hand - ball)
        carry_cost = np.linalg.norm(ball - destination)
        potential = -reach_cost + 0.4 * lift_progress + 0.25 * lift - lift_progress * carry_cost
        state = np.concatenate(
            [
                obs["agent_pos"] / [180, 180, 180, 180, 180, 100],
                ball,
                world.data.qvel[dof : dof + 3],
                hand,
                destination,
                [lift_progress, self.env._placement_steps / 5],
            ]
        ).astype(np.float32)
        return state, float(potential)

    def step(self, action):
        world = self.env._world
        target = world.joint_state() + np.clip(action, -1, 1) * [5, 5, 5, 6, 8, 10]
        lower = np.rad2deg(world.lo[:5]) - world.joint_offsets[:5]
        upper = np.rad2deg(world.hi[:5]) - world.joint_offsets[:5]
        self.target = np.clip(target, [*lower, 0], [*upper, 100]).astype(np.float32)
        obs, sparse_reward, done, timeout, info = self.env.step(self.target)
        state, potential = self._state(obs)
        reward = sparse_reward + potential - self.previous_potential - 0.001
        self.previous_potential = potential
        return state, reward, done, timeout, info

    def close(self):
        if self.env is not None:
            self.env.close()
            self.env = None
        self.variant = None


def evaluate(model, env, seeds, *, untrained=False) -> list[dict]:
    rows = []
    for variant in env.variants:
        for seed in seeds:
            state, _ = env.reset(seed=seed, options={"variant": variant})
            total = 0.0
            done = timeout = False
            while not (done or timeout):
                action = (
                    np.zeros(6, dtype=np.float32)
                    if untrained
                    else model.predict(state, deterministic=True)[0]
                )
                state, reward, done, timeout, info = env.step(action)
                total += reward
            rows.append(
                {
                    "variant": variant,
                    "seed": seed,
                    "success": bool(info["is_success"]),
                    "return": total,
                    "max_lift_m": info["metrics"]["max_lift_m"],
                }
            )
    return rows


def checkpoint(model, root: Path, config: dict):
    dest = root / f"step_{model.num_timesteps:09d}"
    if dest.exists():
        return dest
    with TemporaryDirectory(dir=root, prefix=".checkpoint-") as tmp:
        stage = Path(tmp) / "ready"
        stage.mkdir()
        model.save(stage / "policy.zip")
        model.save_replay_buffer(stage / "replay.pkl")
        (stage / "config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
        stage.rename(dest)
    return dest


def export_rollouts(model, env, count: int, seed: int, root: Path):
    from lerobot.configs.video import RGBEncoderConfig
    from lerobot.datasets import LeRobotDataset

    joints = env.module.LEROBOT_SIM["action_names"]
    vector = {"dtype": "float32", "shape": (6,), "names": joints}
    features = {
        "action": vector,
        "observation.state": vector,
        "next.reward": {"dtype": "float32", "shape": (1,), "names": None},
        "next.done": {"dtype": "bool", "shape": (1,), "names": None},
        "next.success": {"dtype": "bool", "shape": (1,), "names": None},
        "observation.images.up": {
            "dtype": "video",
            "shape": (128, 128, 3),
            "names": ["height", "width", "channels"],
        },
    }
    rows = []
    with TemporaryDirectory(dir=root.parent, prefix=".rollouts-") as tmp:
        stage = Path(tmp) / "dataset"
        dataset = LeRobotDataset.create(
            "local/sac_train_rollouts",
            30,
            root=stage,
            features=features,
            robot_type="so_follower",
            rgb_encoder=RGBEncoderConfig(vcodec="h264", preset="fast", crf=23),
        )
        try:
            variants = list(env.variants)
            for index in range(count):
                variant = variants[index % len(variants)]
                state, _ = env.reset(seed=seed + index, options={"variant": variant})
                done = timeout = False
                while not (done or timeout):
                    action, _ = model.predict(state, deterministic=True)
                    joints_before = env.env._world.joint_state()
                    image = env.env.render("top")
                    state, _, done, timeout, info = env.step(action)
                    dataset.add_frame(
                        {
                            "task": env.task,
                            "action": env.target.copy(),
                            "observation.state": joints_before,
                            "observation.images.up": image,
                            "next.reward": np.array([float(done)], dtype=np.float32),
                            "next.done": np.array([done or timeout], dtype=bool),
                            "next.success": np.array([done], dtype=bool),
                        }
                    )
                dataset.save_episode(parallel_encoding=False)
                rows.append({"variant": variant, "seed": seed + index, "success": bool(info["is_success"])})
        finally:
            dataset.finalize()
        (stage / "meta/online_rollouts.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
        stage.rename(root)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", type=Path, default=HERE / "so101-bin-mujoco")
    parser.add_argument("--task")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--steps", type=int, default=20_000, help="本次执行的新增交互步数")
    parser.add_argument("--checkpoint-every", type=int, default=5_000)
    parser.add_argument("--learning-starts", type=int, default=1_000)
    parser.add_argument("--max-steps", type=int, default=200)
    parser.add_argument("--eval-episodes", type=int, default=5, help="每种留出变体的评测集数")
    parser.add_argument("--export-episodes", type=int, default=0)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--resume", action="store_true", help="从同一 --out 最新的本地可信快照恢复")
    args = parser.parse_args()
    if (
        min(args.steps, args.max_steps, args.checkpoint_every, args.eval_episodes) <= 0
        or args.export_episodes < 0
    ):
        parser.error("步数和评测集数须为正，导出集数不能为负")
    if not 0 <= args.seed < 2**31:
        parser.error("种子须在 [0, 2^31) 范围内")
    try:
        from stable_baselines3 import SAC
    except ImportError as exc:
        parser.error(f"请先安装 stable-baselines3>=2.7,<2.8：{exc}")

    if os.name != "nt":
        os.environ.setdefault("MUJOCO_GL", "egl")
    scene = args.scene.resolve()
    profile = scene_profile(str(scene))
    task = args.task or profile.default_task
    if task not in profile.tasks:
        parser.error(f"可选任务 {profile.tasks}")
    split = scene_variants(scene, "all")
    train = SO101StateEnv(scene, task, [v for v in split if v["split"] == "train"], args.max_steps)
    holdout = SO101StateEnv(scene, task, [v for v in split if v["split"] == "holdout"], args.max_steps)
    config = {
        "scene": str(scene),
        "task": task,
        "seed": args.seed,
        "max_steps": args.max_steps,
        "variants": split,
        "learning_starts": args.learning_starts,
    }
    existing = sorted(args.out.glob("step_*/config.json"))
    if args.resume and not existing:
        parser.error("未找到可恢复的快照")
    if existing and not args.resume:
        parser.error("输出目录已有快照，请使用 --resume 或选择新目录")
    args.out.mkdir(parents=True, exist_ok=True)
    seeds = range(args.seed + 20_000, args.seed + 20_000 + args.eval_episodes)
    interrupted = False

    def stop(_sig, _frame):
        nonlocal interrupted
        interrupted = True

    old_handler = signal.signal(signal.SIGINT, stop)
    try:
        if existing:
            saved = existing[-1]
            if json.loads(saved.read_text(encoding="utf-8")) != config:
                parser.error("恢复运行时，场景、任务、变体、种子和训练参数须与快照一致")
            model = SAC.load(saved.parent / "policy.zip", env=train, device="cpu")
            model.load_replay_buffer(saved.parent / "replay.pkl")
            model.get_env().seed(args.seed + model.num_timesteps)
        else:
            model = SAC(
                "MlpPolicy",
                train,
                seed=args.seed,
                device="cpu",
                learning_starts=args.learning_starts,
                buffer_size=100_000,
                batch_size=128,
                policy_kwargs={"net_arch": [128, 128]},
            )
        initial = model.num_timesteps
        baseline = evaluate(model, holdout, seeds, untrained=initial == 0)
        while not interrupted and model.num_timesteps < initial + args.steps:
            steps = min(args.checkpoint_every, initial + args.steps - model.num_timesteps)
            model.learn(steps, reset_num_timesteps=False, callback=lambda _locals, _globals: not interrupted)
            checkpoint(model, args.out, config)
            print(f"steps={model.num_timesteps} gradient_updates={model._n_updates}", flush=True)
        report = {
            "env_steps": model.num_timesteps,
            "gradient_updates": model._n_updates,
            "initial_steps": initial,
            "stopped": interrupted,
            "baseline": baseline,
            "holdout": [] if interrupted else evaluate(model, holdout, seeds),
        }
        if args.export_episodes and not interrupted:
            path = args.out / f"training_rollouts_{model.num_timesteps:09d}"
            export_rollouts(model, train, args.export_episodes, args.seed + 10_000, path)
            report["dataset"] = str(path)
        (args.out / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
    finally:
        signal.signal(signal.SIGINT, old_handler)
        train.close()
        holdout.close()
