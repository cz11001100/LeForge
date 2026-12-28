"""Check a local SO-101 scene with fixed seeds, without a policy or hardware."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "leforge"))

from leforge.sim_runtime import scene_profile, scene_variants  # noqa: E402


def probe(env, seed: int) -> dict:
    first, info = env.reset(seed=seed)
    second, reward, terminated, truncated, _ = env.step(first["agent_pos"].copy())
    for obs in (first, second):
        if not env.observation_space.contains(obs):
            raise ValueError("观测超出环境声明的范围")
        for name, image in obs["pixels"].items():
            if not image.any():
                raise ValueError(f"相机 {name} 返回全黑图像")
    return {
        "target": info["target_ball"],
        "positions_cm": info["ball_positions_cm"],
        "joints": second["agent_pos"].tolist(),
        "frames": {
            name: hashlib.sha256(frame.tobytes()).hexdigest() for name, frame in second["pixels"].items()
        },
        "reward": float(reward),
        "terminated": bool(terminated),
        "truncated": bool(truncated),
    }


def load_scene(scene: Path):
    spec = importlib.util.spec_from_file_location("leforge_local_scene", scene / "env.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--scene",
        type=Path,
        default=HERE / "so101-tabletop-mujoco",
        help="受信任的本地 SO-101 场景目录，将运行其中的 env.py",
    )
    parser.add_argument("--split", choices=("train", "holdout", "all"), default="all")
    parser.add_argument("--task", help="只检查指定指令，默认遍历全部任务")
    parser.add_argument("--seed", type=int, default=1000)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    scene = args.scene.expanduser().resolve()
    profile = scene_profile(str(scene))
    if not profile.tasks or (args.task and args.task not in profile.tasks):
        parser.error(f"请检查 layout.json 的任务定义，可选指令 {profile.tasks}")
    variants = scene_variants(scene, args.split)
    if sys.platform.startswith("linux"):
        os.environ.setdefault("MUJOCO_GL", "egl")
    import mujoco

    module = load_scene(scene)
    rows = []
    for task in [args.task] if args.task else profile.tasks:
        for variant in variants:
            env = module.SO101Env(
                instruction=task,
                randomize=variant.get("randomize", {}),
                observation_height=96,
                observation_width=128,
            )
            try:
                first = probe(env, args.seed)
                same = first == probe(env, args.seed)
                rows.append(
                    {
                        "task": task,
                        "variant": variant["name"],
                        "split": variant["split"],
                        "repeatable": same,
                        **first,
                    }
                )
            finally:
                env.close()
    ok = all(row["repeatable"] for row in rows)
    report = {
        "ok": ok,
        "scene": scene.name,
        "seed": args.seed,
        "mujoco": mujoco.__version__,
        "gl": os.getenv("MUJOCO_GL"),
        "rows": rows,
    }
    output = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(output + "\n", encoding="utf-8")
        print(f"{sum(row['repeatable'] for row in rows)}/{len(rows)} 组重复一致，报告已写入 {args.out}")
    else:
        print(output)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
