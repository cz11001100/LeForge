"""Local EnvHub entry point for the SO-101 bin scene."""

import importlib.util
import sys
from functools import partial
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "so101-tabletop-mujoco" / "env.py"
spec = importlib.util.spec_from_file_location("_leforge_bin_tabletop", BASE)
tabletop = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = tabletop
spec.loader.exec_module(tabletop)

LEROBOT_SIM = tabletop.LEROBOT_SIM
SO101Env = partial(tabletop.SO101Env, scene=HERE / "so101_bin.xml")
make_env = partial(tabletop.make_env, scene=HERE / "so101_bin.xml")
