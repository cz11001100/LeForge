# Copyright 2026 The LeForge Authors.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Robot model registry: built-in models plus user-imported model manifests.

A *model* describes an arm family (SO-101, QKM MS6MT, a user's own arm):

- ``id`` / ``name``: slug + display name.
- ``kind``: ``serial`` (Feetech servo bus behind a USB-TTL adapter, calibrated
  on the calibration page), ``ethernet`` (SDK / control-cabinet arm, e.g. MS6MT)
  or ``other`` (anything else: CAN, ROS2, ... — metadata only, no web calib).
- ``motors``: serial arms only — joint name → servo id list. When omitted and
  a URDF is uploaded, the movable URDF joints fill this table (ids 1..N).
- ``calibration_targets``: optional per-joint range targets used to tick the
  "range complete" indicator on the calibration page.
- ``urdf`` / ``meshes``: optional 3D assets for the viewer.

Imported models live under ``~/.cache/huggingface/lerobot/robot_models/<id>/``
with a ``model.json`` manifest plus the uploaded URDF / mesh files.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .utils import config

_MODEL_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
_MODEL_KINDS = ("serial", "ethernet", "other")
_MESH_EXTS = (".stl", ".dae", ".obj", ".ply")
_MAX_URDF_BYTES = 5 * 1024 * 1024
_MAX_MESH_BYTES = 128 * 1024 * 1024

# Each built-in model owns its metadata. A broken optional model must not
# prevent the registry (and other models) from loading.
BUILTIN_MODEL_IDS = ("so101", "ms6mt")
DEFAULT_MODEL_IDS = ("so101",)
OPTIONAL_PRESET_IDS = ("ms6mt",)


def _load_builtin_models() -> dict[str, dict[str, Any]]:
    models = {}
    for model_id in BUILTIN_MODEL_IDS:
        path = Path(__file__).with_name("builtin_models") / f"{model_id}.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.get("id") != model_id:
                raise ValueError("invalid built-in model metadata")
            models[model_id] = data
        except (OSError, ValueError):
            logging.exception("Could not load built-in robot model %s", model_id)
    return models


BUILTIN_MODELS: dict[str, dict[str, Any]] = _load_builtin_models()


def _models_root() -> Path:
    return Path(config.ROBOT_MODELS_PATH)


def _load_imported(model_dir: Path) -> dict[str, Any] | None:
    manifest_path = model_dir / "model.json"
    if not manifest_path.is_file():
        return None
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    data["id"] = model_dir.name
    data["builtin"] = False
    data.setdefault("kind", "serial")
    return data


def _preset_enabled(model_id: str) -> bool:
    if (_models_root() / model_id / "preset.enabled").is_file():
        return True
    # Upgrades must keep a previously configured arm available without migration.
    return any(record.get("model") == model_id for record in config.list_robot_records())


def enable_preset(model_id: str) -> dict[str, Any]:
    """Enable a bundled integration without accepting a user-supplied driver."""
    if model_id not in OPTIONAL_PRESET_IDS or model_id not in BUILTIN_MODELS:
        raise ValueError("未知或不可用的机械臂扩展")
    target = _models_root() / model_id
    target.mkdir(parents=True, exist_ok=True)
    (target / "preset.enabled").touch(exist_ok=True)
    return dict(BUILTIN_MODELS[model_id])


def list_models() -> list[dict[str, Any]]:
    """Built-in models first, then imported ones sorted by id."""
    models: list[dict[str, Any]] = [
        dict(model) for model_id, model in BUILTIN_MODELS.items()
        if model_id in DEFAULT_MODEL_IDS or _preset_enabled(model_id)
    ]
    root = _models_root()
    if root.is_dir():
        for child in sorted(root.iterdir()):
            if child.is_dir() and child.name not in BUILTIN_MODEL_IDS:
                loaded = _load_imported(child)
                if loaded is not None:
                    models.append(loaded)
    return models


def get_model(model_id: str) -> dict[str, Any] | None:
    if not isinstance(model_id, str) or not model_id:
        return None
    if model_id in BUILTIN_MODEL_IDS:
        if model_id not in DEFAULT_MODEL_IDS and not _preset_enabled(model_id):
            return None
        model = BUILTIN_MODELS.get(model_id)
        return dict(model) if model is not None else None
    model_dir = _models_root() / model_id
    if not model_dir.is_dir():
        return None
    return _load_imported(model_dir)


def is_known_model(model_id: str | None) -> bool:
    return bool(model_id) and get_model(model_id) is not None


def model_kind(model_id: str | None) -> str:
    """Connection/calibration family of a model; unknown ids default to serial."""
    model = get_model(model_id or "")
    if model is None:
        return "serial"
    return model.get("kind") if model.get("kind") in _MODEL_KINDS else "serial"


def _clean_rel_name(filename: str | None) -> str:
    name = os.path.basename(str(filename or "")).strip()
    if not name or name in (".", ".."):
        raise ValueError("文件名不合法")
    return name


def urdf_joint_names(text: str) -> list[str]:
    """Movable joint names of a URDF, in document order."""
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError(f"URDF 不是合法的 XML: {exc}") from exc
    names: list[str] = []
    for joint in root.iter("joint"):
        if (joint.get("type") or "").strip().lower() == "fixed":
            continue
        name = (joint.get("name") or "").strip()
        if name:
            names.append(name)
    return names


def _validate_motors(motors: Any) -> list[dict[str, Any]]:
    if not isinstance(motors, list) or not motors:
        raise ValueError("串口机型需要 URDF（自动识别关节）或提供 motors 关节电机表")
    out: list[dict[str, Any]] = []
    names: set[str] = set()
    ids: set[int] = set()
    for item in motors:
        if not isinstance(item, dict):
            raise ValueError("motors 的每一项必须是 {name, id, model?}")
        name = str(item.get("name", "")).strip()
        if not name:
            raise ValueError("电机缺少 name")
        mid = item.get("id")
        if isinstance(mid, bool) or not isinstance(mid, int) or not (0 <= mid <= 253):
            raise ValueError(f"电机 {name} 的 id 必须是 0–253 的整数")
        if name in names:
            raise ValueError(f"电机名重复: {name}")
        if mid in ids:
            raise ValueError(f"电机 ID 重复: {mid}")
        names.add(name)
        ids.add(mid)
        out.append({"name": name, "id": mid, "model": str(item.get("model") or "sts3215")})
    return out


def _validate_targets(targets: Any) -> dict[str, dict[str, float]]:
    if targets is None:
        return {}
    if not isinstance(targets, dict):
        raise ValueError("calibration_targets 必须是 {teleop?: {...}, robot?: {...}}")
    out: dict[str, dict[str, float]] = {}
    for side in ("teleop", "robot"):
        table = targets.get(side)
        if table is None:
            continue
        if not isinstance(table, dict):
            raise ValueError(f"calibration_targets.{side} 必须是 关节名→行程目标 的字典")
        cleaned: dict[str, float] = {}
        for joint, value in table.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
                raise ValueError(f"calibration_targets.{side}.{joint} 必须是正数")
            cleaned[str(joint)] = float(value)
        if cleaned:
            out[side] = cleaned
    return out


def import_model(
    manifest: dict[str, Any],
    *,
    urdf_name: str | None = None,
    urdf_bytes: bytes | None = None,
    meshes: dict[str, bytes] | None = None,
) -> dict[str, Any]:
    """Validate and persist an imported model. Raises ValueError / FileExistsError."""
    if not isinstance(manifest, dict):
        raise ValueError("manifest 必须是 JSON 对象")

    model_id = str(manifest.get("id", "")).strip()
    if not _MODEL_ID_RE.match(model_id):
        raise ValueError("型号 ID 需为 2–32 位小写字母开头的字母/数字/下划线，例如 my_arm")
    if model_id in BUILTIN_MODEL_IDS:
        raise ValueError(f"型号 {model_id} 是内置型号，不能覆盖")
    target_dir = _models_root() / model_id
    if target_dir.exists():
        raise FileExistsError(f"型号 {model_id} 已存在")

    name = str(manifest.get("name", "")).strip()
    if not name:
        raise ValueError("缺少型号显示名称 name")

    kind = str(manifest.get("kind", "serial")).strip()
    if kind not in _MODEL_KINDS:
        raise ValueError("kind 只能是 serial（USB TTL 串口）、ethernet（以太网 SDK）或 other（其他连接）")

    targets = _validate_targets(manifest.get("calibration_targets"))

    saved_urdf: str | None = None
    saved_meshes: list[str] = []
    files: dict[str, bytes] = {}
    urdf_text: str | None = None

    if urdf_bytes is not None:
        urdf_clean = _clean_rel_name(urdf_name)
        if not urdf_clean.lower().endswith(".urdf"):
            raise ValueError("URDF 文件必须使用 .urdf 后缀")
        if len(urdf_bytes) > _MAX_URDF_BYTES:
            raise ValueError("URDF 文件超过 5MB 上限")
        urdf_text = urdf_bytes.decode("utf-8", "replace")
        if "<robot" not in urdf_text:
            raise ValueError("URDF 内容里找不到 <robot> 根节点")
        saved_urdf = urdf_clean
        files[urdf_clean] = urdf_bytes

    motors_raw = manifest.get("motors")
    if kind == "serial":
        if (motors_raw is None or motors_raw == []) and urdf_text is not None:
            motors_raw = [{"name": n, "id": i + 1} for i, n in enumerate(urdf_joint_names(urdf_text))]
        motors = _validate_motors(motors_raw)
    else:
        motors = []  # ethernet/other models carry no bus motor table

    for raw_name, content in (meshes or {}).items():
        mesh_name = _clean_rel_name(raw_name)
        if not mesh_name.lower().endswith(_MESH_EXTS):
            raise ValueError(f"不支持网格后缀: {mesh_name}")
        if len(content) > _MAX_MESH_BYTES:
            raise ValueError(f"网格 {mesh_name} 超过 128MB 上限")
        if mesh_name in files:
            raise ValueError(f"上传文件重名: {mesh_name}")
        saved_meshes.append(mesh_name)
        files[mesh_name] = content

    model = {
        "id": model_id,
        "name": name,
        "kind": kind,
        "builtin": False,
        "description": str(manifest.get("description", "") or ""),
        "motors": motors,
        "calibration_targets": targets,
        "urdf": saved_urdf,
        "meshes": sorted(saved_meshes),
        "imported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }

    root = _models_root()
    root.mkdir(parents=True, exist_ok=True)
    staging = root / f".{model_id}.importing"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    try:
        (staging / "model.json").write_text(
            json.dumps(model, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        for fname, content in files.items():
            (staging / fname).write_bytes(content)
        staging.replace(target_dir)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    return model


def delete_model(model_id: str) -> None:
    if model_id in BUILTIN_MODEL_IDS:
        raise ValueError(f"不能删除内置型号 {model_id}")
    target_dir = _models_root() / model_id
    if not target_dir.is_dir():
        raise FileNotFoundError(model_id)
    shutil.rmtree(target_dir)


def model_file_path(model_id: str, filename: str) -> Path | None:
    """Path of an imported file (URDF/mesh) inside the model directory, if it exists."""
    if model_id in BUILTIN_MODEL_IDS or not _MODEL_ID_RE.match(model_id):
        return None
    base = os.path.basename(str(filename or ""))
    if not base or base in (".", ".."):
        return None
    target = (_models_root() / model_id / base).resolve()
    root = (_models_root() / model_id).resolve()
    if root not in target.parents:
        return None
    return target if target.is_file() else None
