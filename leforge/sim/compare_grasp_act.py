"""Compare the RGB expert and local feature-based ACT on identical, unseen resets."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from check_grasp import SCENE, episode
from check_scene import load_scene, scene_variants
from collect_grasp import clean_hold
from grasp_cases import groups as case_groups
from leforge.grasp_act import GraspACT


class Trial:
    def __init__(self, env, actor, *, learned):
        self.env = env
        self.actor = actor
        self.learned = learned

    def reset(self):
        self.image = self.env.render("top")
        self.joints = self.env._world.joint_state()
        self.phase = "running"
        if self.learned:
            if not self.actor.reset(
                self.image, self.env.goals[self.env.instruction]["target"]
            ):
                self.phase = "miss"
        else:
            self.actor.reset()

    def act(self):
        if self.phase == "miss":
            return self.joints
        if self.learned:
            return self.actor.act(self.env._world.joint_state())
        action = self.actor.act(top_rgb=self.image)
        self.phase = self.actor.phase
        return action


def run_group(job):
    import torch
    from leforge.sim_expert_teleop import SimGraspExpert

    torch.set_num_threads(1)
    variant, color, seeds, path, seconds = job
    scene = load_scene(SCENE)
    env = scene.SO101Env(
        cameras={},
        instruction=f"grasp the {color} ball",
        randomize=variant["randomize"],
        grasp_assist=False,
        grasp_hold_seconds=seconds,
        # Preserve the same 280-step allowance for approach and settling.
        episode_length=280 + int(np.ceil(seconds * 30)),
    )
    rows = []
    try:
        act = Trial(env, GraspACT(path), learned=True)
        expert = Trial(
            env,
            SimGraspExpert(
                env,
                open_space=act.actor.open_space is not None,
                forward_grasps=act.actor.meta.get("forward_grasps", False),
                extended=act.actor.extended is not None
                or act.actor.meta.get("extended", False),
            ),
            learned=False,
        )
        if env.grasp_assist or not expert.actor.use_top_rgb:
            raise RuntimeError("Expected unassisted top RGB grasp")
        for seed in seeds:
            # Neither rollout can access the other controller's predictions.
            learned = episode(env, act, seed)
            reference = episode(env, expert, seed)
            if (
                learned["positions_cm"] != reference["positions_cm"]
                or not np.array_equal(act.image, expert.image)
                or not np.array_equal(act.joints, expert.joints)
            ):
                raise RuntimeError(
                    f"Unpaired reset at {variant['name']}/{color}/{seed}"
                )
            reference["pose_id"] = expert.actor.pose_id
            reference["clearance_m"] = expert.actor.clearance_m
            learned["pose_id"] = act.actor.pose_id
            learned["branch"] = act.actor.branch
            rows.append(
                {
                    "variant": variant["name"],
                    "split": variant["split"],
                    "seed": seed,
                    "target": learned["target"],
                    "rgb_sha256": hashlib.sha256(act.image.tobytes()).hexdigest(),
                    "joints_sha256": hashlib.sha256(act.joints.tobytes()).hexdigest(),
                    "act": learned,
                    "expert": reference,
                }
            )
    finally:
        env.close()
    return rows


def summarize(rows, key):
    outcomes = [r[key] for r in rows]
    held = [o for o in outcomes if o["outcome"] == "held"]
    return {
        "episodes": len(outcomes),
        **(
            {
                "held_10s": sum(o["ten_second"] is not None for o in outcomes),
                "held_clean_10s": sum(
                    bool(o["ten_second"] and o["ten_second"]["clean"]) for o in outcomes
                ),
            }
            if outcomes
            and all("ten_second" in o and o["required_steps"] >= 300 for o in outcomes)
            else {}
        ),
        "held": len(held),
        "held_clean": sum(bool(clean_hold(o)) for o in held),
        "collision_episodes": sum(bool(o["metrics"]["collisions"]) for o in outcomes),
        "limit_violation_episodes": sum(
            bool(o["metrics"]["limit_violations"]) for o in outcomes
        ),
        "other_ball_contact_episodes": sum(
            bool(o["metrics"]["other_ball_contact_steps"]) for o in outcomes
        ),
        "outcomes": dict(Counter(o["outcome"] for o in outcomes)),
        "assisted": sum(o["assisted"] for o in outcomes),
        "warnings": sum(o["warnings"] for o in outcomes),
        "corrections": sum(o["metrics"]["ball_state_corrections"] for o in outcomes),
        "max_initial_command_delta_deg": max(
            o["initial_command_delta_deg"] for o in outcomes
        ),
        "max_command_delta_deg": max(o["max_command_delta_deg"] for o in outcomes),
        "other_ball_shift_over_5mm": sum(
            o["max_other_ball_xy_shift_m"] > 0.005 for o in outcomes
        ),
        "max_other_ball_xy_shift_m": max(
            o["max_other_ball_xy_shift_m"] for o in outcomes
        ),
        "min_held_lift_m": min((o["min_held_lift_m"] for o in held), default=None),
        "max_hold_drift_m": max((o["hold_drift_m"] for o in held), default=None),
        "held_drift_over_5mm": sum(o["hold_drift_m"] > 0.005 for o in held),
        "held_within_5mm_both": sum(
            o["hold_drift_m"] <= 0.005 and o["max_other_ball_xy_shift_m"] <= 0.005
            for o in held
        ),
    }


def paired_changes(before, after):
    """Reject unmatched benchmarks before counting gains and regressions."""
    if any(before[k] != after[k] for k in ("mujoco", "hold_seconds", "grasp_assist")):
        raise ValueError("Different grasp evaluation conditions")

    def index(report):
        entries = {(r["variant"], r["target"], r["seed"]): r for r in report["rows"]}
        if len(entries) != len(report["rows"]):
            raise ValueError("Duplicate benchmark case")
        return entries

    old, new = index(before), index(after)
    if old.keys() != new.keys():
        raise ValueError("Different benchmark cases")
    for k in old:
        a, b = old[k], new[k]
        if (
            a["rgb_sha256"] != b["rgb_sha256"]
            or a["act"]["positions_cm"] != b["act"]["positions_cm"]
            or (
                "joints_sha256" in a
                and "joints_sha256" in b
                and a["joints_sha256"] != b["joints_sha256"]
            )
        ):
            raise ValueError(f"Different initial observations for {k}")

    def changes(success):
        flags = [(success(old[k]["act"]), success(new[k]["act"])) for k in old]
        return {
            "gained": sum(not a and b for a, b in flags),
            "lost": sum(a and not b for a, b in flags),
            "both": sum(a and b for a, b in flags),
            "neither": sum(not a and not b for a, b in flags),
        }

    return {
        "baseline_sha256": before["model_sha256"],
        "baseline_adapter_sha256": before["adapter_sha256"],
        "held": changes(lambda r: r["outcome"] == "held"),
        "held_clean": changes(clean_hold),
    }


def compare(model, seeds, split, workers, out, seconds=4, cases=None, baseline=None):
    import mujoco

    if not np.isfinite(seconds) or seconds < 4:
        raise ValueError("Hold must last at least four seconds")
    if out.exists():
        raise FileExistsError(out)
    meta = json.loads((model / "grasp_act.json").read_text(encoding="utf-8"))
    variants = scene_variants(SCENE, split)
    selected = (
        case_groups(cases, variants, batch=12)
        if cases is not None
        else [(v, c, seeds) for v in variants for c in ("red", "blue")]
    )
    if set(meta["training_seeds"]).intersection(
        i for _, _, batch in selected for i in batch
    ):
        raise ValueError("Evaluation seeds overlap training")
    jobs = [(v, c, batch, model, seconds) for v, c, batch in selected]
    groups = []
    total = sum(len(job[2]) for job in jobs)
    completed = 0
    with ProcessPoolExecutor(max_workers=min(workers, len(jobs))) as pool:
        for group in pool.map(run_group, jobs):
            groups.append(group)
            completed += len(group)
            print(f"paired {completed} / {total}", flush=True)
    rows = [r for group in groups for r in group]
    summary = {key: summarize(rows, key) for key in ("expert", "act")}
    report = {
        "mujoco": mujoco.__version__,
        "hold_seconds": seconds,
        "grasp_assist": False,
        "model_sha256": hashlib.sha256(
            (model / "model.safetensors").read_bytes()
        ).hexdigest(),
        "config": json.loads((model / "config.json").read_text(encoding="utf-8")),
        "adapter_sha256": hashlib.sha256(
            (model / "grasp_act.json").read_bytes()
        ).hexdigest(),
        "manifest_sha256": meta["manifest_sha256"],
        "summary": summary,
        "by_split": {
            name: {
                key: summarize([r for r in rows if r["split"] == name], key)
                for key in summary
            }
            for name in sorted({r["split"] for r in rows})
        },
        "rows": rows,
    }
    if baseline is not None:
        report["paired"] = paired_changes(
            json.loads(baseline.read_text(encoding="utf-8")), report
        )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(report, allow_nan=False, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    for group in groups:
        print(
            group[0]["variant"], group[0]["target"], summarize(group, "act")["outcomes"]
        )
    print(summary)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument(
        "--cases", type=Path, help="Explicit case list instead of the seed range"
    )
    parser.add_argument(
        "--baseline", type=Path, help="Previous JSON report on exactly the same resets"
    )
    parser.add_argument("--seed", default=30000, type=int)
    parser.add_argument(
        "--episodes", default=20, type=int, help="per variant and target"
    )
    parser.add_argument("--hold-seconds", default=4.0, type=float)
    parser.add_argument("--workers", default=4, type=int)
    parser.add_argument("--split", choices=["train", "holdout", "all"], default="all")
    args = parser.parse_args()
    if args.seed < 0 or min(args.episodes, args.workers) < 1:
        parser.error("Invalid seed, count or workers")
    if sys.platform.startswith("linux"):
        os.environ.setdefault("MUJOCO_GL", "egl")
    summary = compare(
        args.model,
        range(args.seed, args.seed + args.episodes),
        args.split,
        args.workers,
        args.out,
        args.hold_seconds,
        args.cases,
        args.baseline,
    )
    sys.exit(0 if all(s["held"] == s["episodes"] for s in summary.values()) else 1)
