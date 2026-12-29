"""Platform-specific Pallas SDK locations."""
from __future__ import annotations

import importlib
import os
import platform
import sys
import threading
from pathlib import Path

_SDK_LOCK = threading.Lock()


def load_sdk():
    """Load one SDK version per process, with an explicit override if supplied."""
    location = os.environ.get("PALLAS_SDK_PYTHON")
    if location:
        root = Path(location).expanduser().resolve()
    else:
        machine = platform.machine().lower()
        if machine not in ("x86_64", "amd64"):
            raise RuntimeError(f"内置 Pallas SDK 只支持 x86-64，当前架构为 {machine}；请通过 PALLAS_SDK_PYTHON 配置兼容版本。")
        module = {"linux": "linux", "win32": "windows"}.get(sys.platform)
        if module is None:
            raise RuntimeError(f"内置 Pallas SDK 不支持 {sys.platform}；请通过 PALLAS_SDK_PYTHON 配置兼容版本。")
        root = importlib.import_module(f"{__name__}.{module}").sdk_root()
    pkg = root / "PallasSDK"
    lib = pkg / ("PallasSDK.dll" if sys.platform == "win32" else "libPallasSDK.so")
    if not (pkg / "__init__.py").is_file() or not lib.is_file():
        raise FileNotFoundError(f"未找到 {lib}。请检查内置 MS6MT SDK 或将 PALLAS_SDK_PYTHON 指向含 PallasSDK 的目录。")
    with _SDK_LOCK:
        if "PallasSDK" in sys.modules:
            sdk = sys.modules["PallasSDK"]
            if Path(sdk.__file__).resolve().parent != pkg:
                raise RuntimeError("已有另一版本的 PallasSDK，请重启服务。")
            return sdk
        sys.path.insert(0, str(root))
        old = os.environ.get("PALLAS_SDK_LIB")
        os.environ["PALLAS_SDK_LIB"] = str(lib)
        try:
            return importlib.import_module("PallasSDK")
        finally:
            sys.path.remove(str(root))
            if old is None:
                os.environ.pop("PALLAS_SDK_LIB", None)
            else:
                os.environ["PALLAS_SDK_LIB"] = old
