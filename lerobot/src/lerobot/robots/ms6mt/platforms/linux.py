"""Ubuntu/Linux x86-64 Pallas SDK bundle."""
from pathlib import Path


def sdk_root():
    return Path(__file__).resolve().parent.parent / "sdk" / "SDK_V2.0.5338" / "X86_Linux" / "module_python_V3.7+"
