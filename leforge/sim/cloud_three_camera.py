"""Build a code-only pilot bundle or check CUDA and MuJoCo EGL on a provisioned host.

No network, training, or batch jobs. Run the two demonstration scripts explicitly.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCENE = Path("sim/so101-tabletop-mujoco")


def inputs(root):
    yield Path("LICENSE")
    for name in ("LICENSE", "pyproject.toml", "setup.py", "MANIFEST.in", "README.md"):
        yield Path("lerobot") / name
    for path in sorted((root / "lerobot/src/lerobot").rglob("*.py")):
        yield path.relative_to(root)
    for module in (
        "__init__",
        "__version__",
        "robot_factory",
        "sim_runtime",
        "grasp_task",
        "sim_expert_teleop",
        "sim_ball_grasp",
        "keyboard_ee",
    ):
        yield Path("leforge/leforge") / f"{module}.py"
    for script in (
        "cloud_three_camera",
        "pilot_three_camera",
        "verify_three_camera",
        "series_three_camera",
        "batch_three_camera",
        "check_scene",
        "check_grasp",
        "collect_grasp",
        "grasp_cases",
    ):
        yield Path("sim") / f"{script}.py"
    for path in (
        "env.py",
        "variants.json",
        "layout.json",
        "so101_tabletop.xml",
        "textures/wood.png",
        "robotstudio_so101/so101.xml",
        "robotstudio_so101/LICENSE",
    ):
        yield SCENE / path
    for path in sorted((root / SCENE / "robotstudio_so101/assets").glob("*.stl")):
        yield path.relative_to(root)


def pack(out):
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(out, "x:gz", compresslevel=2) as bundle:
        info = tarfile.TarInfo("source-revision.txt")
        info.size = len(revision)
        bundle.addfile(info, io.BytesIO(revision))
        for name in inputs(ROOT):
            path = ROOT / name
            if path.resolve() != path or not path.is_file():
                raise ValueError(f"Missing or linked pilot input: {name}")
            item = tarfile.TarInfo(name.as_posix())
            item.size = path.stat().st_size
            with path.open("rb") as f:
                bundle.addfile(item, f)
    with out.open("rb") as f:
        print(
            out.name, out.stat().st_size, hashlib.file_digest(f, "sha256").hexdigest()
        )


def preflight(cameras=None):
    os.environ.update(MUJOCO_GL="egl", PYOPENGL_PLATFORM="egl", HF_HUB_OFFLINE="1")
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA unavailable. No CPU fallback for cloud collection.")
    import mujoco

    if mujoco.__version__ != "4.2.0":
        raise RuntimeError(f"Expected MuJoCo 4.2.0, found {mujoco.__version__}")

    import av
    import numpy as np
    import verify_three_camera  # noqa: F401 -- verify dependency imports before any recording
    from check_scene import load_scene
    from leforge.sim_runtime import DEFAULT_TABLETOP_CAMERAS
    from OpenGL import GL

    av.codec.Codec("libx264", "w")
    expected = cameras or DEFAULT_TABLETOP_CAMERAS
    env = load_scene(ROOT / SCENE).SO101Env(grasp_assist=False, cameras=expected)
    try:
        obs, _ = env.reset(seed=1400000)
        renderer = GL.glGetString(GL.GL_RENDERER).decode()
        if "nvidia" not in renderer.lower():
            raise RuntimeError(f"Expected NVIDIA EGL, found {renderer}")
        frames = obs["pixels"]
        if (
            env.cameras != expected
            or set(frames) != set(expected)
            or any(
                x.dtype != np.uint8 or x.shape != (480, 640, 3) or not x.any()
                for x in frames.values()
            )
        ):
            raise RuntimeError("Invalid camera input")
        print(
            json.dumps(
                {
                    "device": torch.cuda.get_device_name(),
                    "renderer": renderer,
                    "torch": torch.__version__,
                    "mujoco": mujoco.__version__,
                    "python": sys.version.split()[0],
                    "av": av.__version__,
                    "cameras": env.cameras,
                    "free_bytes": shutil.disk_usage(ROOT).free,
                }
            )
        )
    finally:
        env.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="mode", required=True)
    subs.add_parser("pack").add_argument("--out", type=Path, required=True)
    subs.add_parser("preflight")
    args = parser.parse_args()
    if args.mode == "pack":
        pack(args.out)
    else:
        preflight()
