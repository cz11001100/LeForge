"""Build or execute an isolated SO-101 training and evaluation job on a GPU instance.

`pack` uses only the standard library. `run` belongs on the remote machine.
No SSH configuration, credentials, local machine paths or Hub uploads are needed
inside the archive. The reference policy is rerun on the same renderer as ACT.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN = Path("sim/out/grasp-act/v7")
SCENE = Path("sim/so101-tabletop-mujoco")
FILES = ("config.json", "grasp_act.json", "model.safetensors")
SCRIPTS = (
    "cloud_grasp",
    "train_grasp_act",
    "collect_grasp",
    "compare_grasp_act",
    "bundle_grasp_act",
    "check_grasp",
    "check_scene",
    "grasp_cases",
)
MODULES = (
    "__init__",
    "__version__",
    "grasp_act",
    "sim_ball_grasp",
    "sim_expert_teleop",
    "sim_runtime",
    "keyboard_ee",
)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def inputs(root, collect):
    yield Path("LICENSE")
    yield Path("lerobot/LICENSE")
    for name in SCRIPTS:
        yield Path("sim", name + ".py")
    for name in MODULES:
        yield Path("leforge/leforge", name + ".py")
    for path in sorted((root / "lerobot/src/lerobot").rglob("*.py")):
        yield path.relative_to(root)
    for name in (
        "env.py",
        "variants.json",
        "layout.json",
        "so101_tabletop.xml",
        "textures/wood.png",
        "robotstudio_so101/so101.xml",
        "robotstudio_so101/LICENSE",
    ):
        yield SCENE / name
    for path in sorted((root / SCENE / "robotstudio_so101/assets").glob("*.stl")):
        yield path.relative_to(root)
    for folder in (
        "forward-model",
        "act-v7a",
        "act-v7a/ordinary",
        "act-v7a/open_space",
    ):
        for name in FILES:
            yield RUN / folder / name
    yield RUN / "reach-train.json"
    yield RUN.parent / "v6/cases-910000.json"
    if not collect:
        demos = RUN / "reach-demos"
        manifest = read(root / demos / "manifest.json")
        if (
            not manifest.get("extended")
            or manifest["split"] != "train"
            or manifest["hold_seconds"] != 20
        ):
            raise ValueError("Expected the verified 20s extended-reach training set")
        yield demos / "manifest.json"
        files = [row["file"] for row in manifest["rows"] if "file" in row]
        if (
            len(files) != manifest["accepted"]
            or len(set(files)) != len(files)
            or not files
        ):
            raise ValueError("Invalid demonstration count")
        for name in files:
            if Path(name).name != name or not name.endswith(".npz"):
                raise ValueError("Invalid demonstration filename")
            yield demos / name


def pack(root, out, collect):
    out.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(out, "x:gz", compresslevel=2) as tar:
        for name in inputs(root, collect):
            path = root / name
            if not path.is_file() or path.resolve() != path:
                raise ValueError(f"Missing or linked input {name}")
            tar.add(path, arcname=name.as_posix(), recursive=False)
    print(f"{out.name} {out.stat().st_size} bytes sha256={digest(out)}")


def commands(workers, collect):
    folder = RUN.as_posix()
    before, after = f"{folder}/act-v7a", "results/act-v7b"
    data = f"{folder}/reach-demos"
    cases = (RUN.parent / "v6/cases-910000.json").as_posix()
    opts = ["--workers", str(workers), "--hold-seconds", "20"]
    if collect:
        yield (
            "collect",
            [
                "collect_grasp",
                "--episodes",
                "0",
                "--extended",
                "--extra-cases",
                f"{folder}/reach-train.json",
                *opts,
                "--out",
                data,
            ],
        )
    yield (
        "train",
        [
            "train_grasp_act",
            "--data",
            data,
            "--device",
            "cuda",
            "--steps",
            "30000",
            "--yaw-range",
            "75",
            "--noise",
            "0.035",
            "--seed",
            "42",
            "--out",
            "results/reach-model",
        ],
    )
    yield (
        "bundle",
        [
            "bundle_grasp_act",
            "--specialist",
            f"{folder}/forward-model",
            "--ordinary",
            f"{before}/ordinary",
            "--extended",
            "results/reach-model",
            "--out",
            after,
        ],
    )
    regular = ["--split", "all", "--seed", "1100000", "--episodes", "30"]
    for name, model, args, baseline in [
        ("baseline-300", before, regular, []),
        ("paired-300", after, regular, ["--baseline", "results/baseline-300.json"]),
        ("far-400", after, ["--cases", cases], []),
        (
            "fresh-1000",
            after,
            ["--split", "all", "--seed", "1300000", "--episodes", "100"],
            [],
        ),
    ]:
        yield (
            name,
            [
                "compare_grasp_act",
                "--model",
                model,
                *args,
                *opts,
                *baseline,
                "--out",
                f"results/{name}.json",
            ],
        )


def check_report(path, count):
    report = read(path)
    if (
        report["grasp_assist"]
        or report["hold_seconds"] != 20
        or len(report["rows"]) != count
    ):
        raise ValueError(f"Unexpected evaluation conditions in {path}")
    for role in ("act", "expert"):
        s = report["summary"][role]
        if (
            s["episodes"] != count
            or s["assisted"]
            or sum(s["outcomes"].values()) != count
        ):
            raise ValueError(f"Incomplete or assisted {role} evaluation")
    return report["summary"]["act"]


def execute(workers):
    # Only the remote launcher creates this job marker.
    if not (ROOT / ".cloud-job").is_file():
        raise RuntimeError("Run only in an isolated cloud job directory")
    os.chdir(ROOT)
    collect = not (RUN / "reach-demos/manifest.json").exists()
    env = dict(
        os.environ,
        PYTHONPATH=os.pathsep.join(
            str(ROOT / p) for p in ("leforge", "lerobot/src", "sim")
        ),
        OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
        MKL_NUM_THREADS="1",
        LP_NUM_THREADS="1",
        HF_HUB_OFFLINE="1",
        PYTHONUNBUFFERED="1",
    )
    env.setdefault("MUJOCO_GL", "egl")
    preflight = """import torch,mujoco,cv2
from check_grasp import SCENE
from check_scene import load_scene
from leforge.sim_expert_teleop import SimGraspExpert
from train_grasp_act import ACTPolicy
if not torch.cuda.is_available(): raise RuntimeError("CUDA unavailable")
if mujoco.__version__ != '4.2.0': raise RuntimeError("Use MuJoCo 4.2.0 for the benchmark")
e=load_scene(SCENE).SO101Env(cameras={},grasp_assist=False)
try:
    e.reset(seed=1200000)
    frame=e.render('top')
    if not frame.any(): raise RuntimeError('Empty renderer')
    print(torch.cuda.get_device_name(),torch.__version__,mujoco.__version__,frame.shape)
finally:
    e.close()
"""
    subprocess.run([sys.executable, "-c", preflight], env=env, check=True)
    results = Path("results")
    results.mkdir(exist_ok=False)
    for name, args in commands(workers, collect):
        print("Starting", name, flush=True)
        cmd = [sys.executable, f"sim/{args[0]}.py", *args[1:]]
        with (results / f"{name}.log").open("x") as log:
            result = subprocess.run(
                cmd, check=False, env=env, stdout=log, stderr=subprocess.STDOUT
            )
        # The comparator exits 1 for a scored failure. Never swallow a crash.
        if (
            args[0] == "compare_grasp_act"
            and result.returncode in (0, 1)
            and Path(args[-1]).is_file()
        ):
            print(
                name, check_report(Path(args[-1]), int(name.split("-")[-1])), flush=True
            )
        else:
            result.check_returncode()
    hashes = {
        p.relative_to(results).as_posix(): digest(p)
        for p in results.rglob("*")
        if p.is_file()
    }
    (results / "sha256.json").write_text(json.dumps(hashes, indent=2), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="mode", required=True)
    build = subs.add_parser("pack")
    build.add_argument("--out", type=Path, required=True)
    build.add_argument(
        "--collect",
        action="store_true",
        help="Resimulate fixed training cases in the cloud instead of transferring NPZs",
    )
    run = subs.add_parser("run")
    run.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    if args.mode == "pack":
        pack(ROOT, args.out, args.collect)
    else:
        if not 1 <= args.workers <= 10:
            parser.error("Expected 1 to 10 workers")
        execute(args.workers)


if __name__ == "__main__":
    main()
