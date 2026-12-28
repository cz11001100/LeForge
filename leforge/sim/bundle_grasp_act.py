"""Package local ACT policies with one first-frame decision per episode."""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from leforge.grasp_act import CHECKPOINT_FILES, checkpoint_hashes, validate_pair


def bundle(
    specialist: Path,
    ordinary: Path,
    out: Path,
    open_space: Path | None = None,
    extended: Path | None = None,
    *,
    lateral_clearance: bool = False,
):
    if out.exists():
        raise FileExistsError(out)
    meta = json.loads((specialist / "grasp_act.json").read_text(encoding="utf-8"))
    if any(
        k in meta
        for k in ("ordinary_checkpoint", "open_space_checkpoint", "extended_checkpoint")
    ):
        raise ValueError("Expected a standalone specialist")
    if open_space is not None and extended is not None:
        raise ValueError("Choose a single reach specialist")
    if lateral_clearance:
        if extended is None:
            raise ValueError("Lateral routing requires the extended checkpoint")
        meta["lateral_clearance"] = True
    children = {"ordinary": ordinary}
    if open_space is not None:
        children["open_space"] = open_space
    if extended is not None:
        children["extended"] = extended
    for role, folder in children.items():
        child = json.loads((folder / "grasp_act.json").read_text(encoding="utf-8"))
        validate_pair(
            meta, child, open_space=role == "open_space", extended=role == "extended"
        )
        meta["training_seeds"] = sorted(
            set(meta["training_seeds"]) | set(child["training_seeds"])
        )
        meta[f"{role}_checkpoint"] = checkpoint_hashes(folder)
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent, prefix=".bundle-") as temp:
        checkpoint = Path(temp) / "checkpoint"
        for role in children:
            (checkpoint / role).mkdir(parents=True)
        for name in CHECKPOINT_FILES:
            if name != "grasp_act.json":
                shutil.copy2(specialist / name, checkpoint / name)
            for role, folder in children.items():
                shutil.copy2(folder / name, checkpoint / role / name)
        (checkpoint / "grasp_act.json").write_text(
            json.dumps(meta, indent=2), encoding="utf-8"
        )
        checkpoint.rename(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--specialist", type=Path, required=True)
    parser.add_argument("--ordinary", type=Path, required=True)
    choices = parser.add_mutually_exclusive_group()
    choices.add_argument("--open-space", type=Path)
    choices.add_argument("--extended", type=Path)
    parser.add_argument(
        "--lateral-clearance",
        action="store_true",
        help="Prefer short-reach ACT for close lateral pairs",
    )
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    bundle(
        args.specialist,
        args.ordinary,
        args.out,
        args.open_space,
        args.extended,
        lateral_clearance=args.lateral_clearance,
    )
