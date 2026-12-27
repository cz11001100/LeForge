"""Run from the repository root with python -m sim.chunk_transition."""

from __future__ import annotations

import argparse
import math
from datetime import datetime
from pathlib import Path

from .core import METHODS, Window

OUTPUT = Path(__file__).resolve().parents[1] / "out" / "chunk_transition"


def main() -> None:
    parser = argparse.ArgumentParser(description="Action chunk transition reproduction")
    sub = parser.add_subparsers(dest="experiment", required=True)
    analytic = sub.add_parser("analytic", help="Table 3 and the fixed-window scan")
    analytic.add_argument(
        "--plot", action="store_true", help="Render figures 2, 3, 4, 7 with matplotlib"
    )
    analytic.add_argument("--out", type=Path, default=OUTPUT / "analytic")

    report = sub.add_parser(
        "report", help="Summarize completed MuJoCo trials in Markdown"
    )
    report.add_argument("--plot", action="store_true", help="Add a comparison figure")
    report.add_argument("directory", type=Path)

    grasp = sub.add_parser(
        "grasp", help="Paired MuJoCo trials, default is a small 6R smoke test"
    )
    grasp.add_argument(
        "--paper", action="store_true", help="Run all 26 groups, 100 episodes each"
    )
    grasp.add_argument("--methods", nargs="+", choices=METHODS)
    grasp.add_argument(
        "--noise",
        nargs="+",
        type=float,
        help="Joint observation standard deviations in rad",
    )
    grasp.add_argument("--episodes", type=int, help="Episodes per group (default 2)")
    grasp.add_argument("--seed", type=int, default=0)
    grasp.add_argument("--fixed-k", type=int, default=5)
    grasp.add_argument("--k-min", type=int, default=2)
    grasp.add_argument("--k-max", type=int, default=8)
    grasp.add_argument("--gain", type=float, default=20.0)
    grasp.add_argument("--horizon", type=int, default=32)
    grasp.add_argument("--replan", type=int, default=8)
    grasp.add_argument(
        "--max-steps", type=int, default=750, help="Shorten episodes for debugging"
    )
    grasp.add_argument(
        "--checkpoint",
        type=Path,
        help="Use a local LeRobot ACT checkpoint and SO-101 red ball",
    )
    grasp.add_argument("--device", default="cpu", help="Torch device for ACT")
    grasp.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.experiment == "analytic":
        from .analytic import run

        run(args.out, args.plot)
        print(args.out.resolve())
        return

    if args.experiment == "report":
        from .results import report as make_report

        make_report(args.directory, args.plot)
        print((args.directory / "report.md").resolve())
        return

    from .benchmark import ProtocolConfig, paper_groups, run

    if args.seed < 0 or (args.episodes is not None and args.episodes < 1):
        parser.error("Require seed >= 0 and episodes >= 1")
    if (
        not 1 <= args.max_steps <= 750
        or not 1 <= args.replan <= args.horizon
        or args.fixed_k < 1
    ):
        parser.error(
            "Require 1 <= max-steps <= 750, 1 <= replan <= horizon and fixed-k >= 1"
        )
    try:
        window = Window(args.k_min, args.k_max, args.gain, args.fixed_k)
    except ValueError as exc:
        parser.error(str(exc))
    if args.paper:
        if (
            args.methods
            or args.noise
            or args.episodes
            or args.checkpoint
            or window != Window(fixed=args.fixed_k)
            or (args.max_steps, args.horizon, args.replan) != (750, 32, 8)
        ):
            parser.error(
                "--paper fixes the 6R scene, methods, noise grid, episodes and adaptive control schedule"
            )
        groups, episodes = paper_groups(), 100
    else:
        groups = [
            (m, s) for s in args.noise or [0.0] for m in args.methods or ["raw", "full"]
        ]
        episodes = args.episodes or 2
        if len(set(groups)) != len(groups) or any(
            not math.isfinite(s) or s < 0 for _, s in groups
        ):
            parser.error("Require unique groups and finite nonnegative noise levels")
    cfg = ProtocolConfig(
        horizon=args.horizon,
        replan=args.replan,
        max_steps=args.max_steps,
        window=window,
    )
    out = args.out or OUTPUT / f"grasp_{datetime.now():%Y%m%d_%H%M%S_%f}"
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        parser.error(f"Use a new or empty output directory: {out}")
    checkpoint = args.checkpoint.expanduser().resolve() if args.checkpoint else None
    if checkpoint:
        if not (checkpoint / "model.safetensors").is_file():
            parser.error(f"No local model.safetensors in {checkpoint}")
        from .so101 import SO101Act

        backend = SO101Act(cfg.dt, checkpoint, args.device)
    else:
        from .proxy import Proxy

        backend = Proxy(cfg.dt)
    print(
        f"{backend.name} | {len(groups)} groups x {episodes} episodes | {out.resolve()}",
        flush=True,
    )
    try:
        run(backend, cfg, out, groups, episodes, args.seed, checkpoint)
    finally:
        backend.close()


if __name__ == "__main__":
    main()
