"""Bundled SDK loader checks; never connects to a controller."""
import os
import platform
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.skipif(sys.platform != "linux" or platform.machine().lower() not in ("x86_64", "amd64"), reason="bundled Linux x86-64 SDK")
def test_bundled_sdk_loads_without_environment_override():
    env = os.environ.copy()
    env.pop("PALLAS_SDK_PYTHON", None)
    result = subprocess.run([sys.executable, "-c", "from lerobot.robots.ms6mt.robot import load_sdk; print(load_sdk().__file__)"],
                            env=env, text=True, capture_output=True, check=True, timeout=20)
    assert "/robots/ms6mt/sdk/SDK_V2.0.5338/X86_Linux/" in result.stdout


def test_explicit_sdk_path_does_not_silently_fall_back(tmp_path):
    env = os.environ.copy()
    env["PALLAS_SDK_PYTHON"] = str(tmp_path)
    result = subprocess.run([sys.executable, "-c", "from lerobot.robots.ms6mt.robot import load_sdk; load_sdk()"],
                            env=env, text=True, capture_output=True, timeout=20)
    assert result.returncode != 0
    assert str(Path(tmp_path)) in result.stderr


def test_platform_sdk_locations_are_distinct():
    from lerobot.robots.ms6mt.platforms.linux import sdk_root as linux_root
    from lerobot.robots.ms6mt.platforms.windows import sdk_root as windows_root

    assert (linux_root() / "PallasSDK" / "libPallasSDK.so").is_file()
    assert (windows_root() / "PallasSDK" / "PallasSDK.dll").is_file()
    assert linux_root() != windows_root()
