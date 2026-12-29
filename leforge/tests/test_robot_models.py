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
"""Tests for the robot-model registry and its HTTP endpoints."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

URDF = b'<robot name="my_arm"><link name="base"/></robot>'
STL = b"solid base\nendsolid base\n"


def _isolate_robots(tmp_lerobot_home, monkeypatch: pytest.MonkeyPatch) -> None:
    from leforge.utils import config as cfg

    robots_dir = tmp_lerobot_home / "robots"
    robots_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(cfg, "ROBOTS_PATH", str(robots_dir))


def _manifest(**overrides):
    manifest = {
        "id": "my_arm",
        "name": "My Arm",
        "kind": "serial",
        "motors": [
            {"name": "joint1", "id": 1},
            {"name": "joint2", "id": 2},
        ],
    }
    manifest.update(overrides)
    return manifest


def test_builtin_models_listed(tmp_lerobot_home) -> None:
    from leforge import robot_models

    ids = [m["id"] for m in robot_models.list_models()]
    assert ids == ["so101"]
    assert robot_models.get_model("ms6mt") is None
    robot_models.enable_preset("ms6mt")
    assert [m["id"] for m in robot_models.list_models()] == ["so101", "ms6mt"]
    so101 = robot_models.get_model("so101")
    assert so101 and so101["kind"] == "serial" and len(so101["motors"]) == 6
    assert robot_models.model_kind("ms6mt") == "ethernet"
    assert robot_models.is_known_model("so101")
    assert not robot_models.is_known_model("nope")


def test_import_model_endpoint_and_files(tmp_lerobot_home, client: TestClient) -> None:
    res = client.post(
        "/robot-models/import",
        data={"manifest": json.dumps(_manifest())},
        files=[
            ("urdf", ("my_arm.urdf", URDF, "application/xml")),
            ("meshes", ("base.stl", STL, "model/stl")),
        ],
    )
    assert res.status_code == 200, res.text
    model = res.json()["model"]
    assert model["id"] == "my_arm"
    assert model["kind"] == "serial"
    assert model["urdf"] == "my_arm.urdf"
    assert model["meshes"] == ["base.stl"]
    assert model["motors"][0]["name"] == "joint1"

    listed = client.get("/robot-models").json()["models"]
    assert any(m["id"] == "my_arm" and not m.get("builtin") for m in listed)

    detail = client.get("/robot-models/my_arm").json()["model"]
    assert detail["name"] == "My Arm"

    served = client.get("/robot-models/my_arm/files/my_arm.urdf")
    assert served.status_code == 200 and b"<robot" in served.content
    assert client.get("/robot-models/my_arm/files/../model.json").status_code == 404

    # Duplicate import is a conflict.
    dup = client.post("/robot-models/import", data={"manifest": json.dumps(_manifest())})
    assert dup.status_code == 409

    # Custom model can be deleted; built-in cannot.
    assert client.delete("/robot-models/my_arm").status_code == 200
    assert client.get("/robot-models/my_arm").status_code == 404
    assert client.delete("/robot-models/so101").status_code == 400


def test_import_model_validation(tmp_lerobot_home, client: TestClient) -> None:
    def post(manifest=None, **kw):
        return client.post(
            "/robot-models/import",
            data={"manifest": json.dumps(manifest if manifest is not None else kw.pop("m", _manifest()))},
            **kw,
        )

    # Missing manifest field.
    assert client.post("/robot-models/import").status_code == 400
    # Bad id, bad kind, missing motors for serial model.
    assert post(_manifest(id="Bad Id")).status_code == 400
    assert post(_manifest(kind="can")).status_code == 400
    assert post(_manifest(motors=[])).status_code == 400
    assert post(_manifest(motors=[{"name": "a", "id": 1}, {"name": "a", "id": 2}])).status_code == 400
    # Built-in id cannot be overwritten.
    assert post(_manifest(id="so101")).status_code == 400
    # URDF must look like a URDF.
    bad_urdf = post(
        _manifest(),
        files=[("urdf", ("x.urdf", b"not a robot", "application/xml"))],
    )
    assert bad_urdf.status_code == 400
    # Ethernet models need no motor table.
    eth = post(_manifest(id="eth_arm", name="Eth Arm", kind="ethernet", motors=None))
    assert eth.status_code == 200, eth.text
    assert eth.json()["model"]["kind"] == "ethernet"
    other = post(_manifest(id="can_arm", name="CAN Arm", kind="other", motors=None))
    assert other.status_code == 200, other.text
    assert other.json()["model"]["kind"] == "other"


ARM_URDF = b"""<robot name="arm">
  <joint name="base_fixed" type="fixed"/>
  <joint name="shoulder_pan" type="revolute"/>
  <joint name="shoulder_lift" type="continuous"/>
</robot>
"""


def test_serial_motors_derived_from_urdf(tmp_lerobot_home, client: TestClient) -> None:
    manifest = _manifest(id="urdf_arm", name="URDF Arm")
    manifest.pop("motors")
    res = client.post(
        "/robot-models/import",
        data={"manifest": json.dumps(manifest)},
        files=[("urdf", ("urdf_arm.urdf", ARM_URDF, "application/xml"))],
    )
    assert res.status_code == 200, res.text
    motors = res.json()["model"]["motors"]
    assert [m["name"] for m in motors] == ["shoulder_pan", "shoulder_lift"]
    assert [m["id"] for m in motors] == [1, 2]

    # Broken XML with <robot in it cannot derive joints.
    broken = client.post(
        "/robot-models/import",
        data={"manifest": json.dumps({**manifest, "id": "broken_arm"})},
        files=[("urdf", ("broken.urdf", b"<robot name='x'><joint", "application/xml"))],
    )
    assert broken.status_code == 400


def test_robot_record_model_update_and_clean(tmp_lerobot_home, monkeypatch) -> None:
    from leforge.utils import config as cfg

    _isolate_robots(tmp_lerobot_home, monkeypatch)
    from leforge.robot_models import enable_preset
    enable_preset("ms6mt")
    cfg.save_robot_record("r1", {}, allow_create=True)
    assert cfg.get_robot_record("r1")["model"] == "so101"

    cfg.save_robot_record("r1", {"model": "ms6mt"}, allow_create=False)
    assert cfg.get_robot_record("r1")["model"] == "ms6mt"
    assert cfg.is_robot_record_clean(cfg.get_robot_record("r1")) is False

    # Unknown model ids are ignored (record keeps its previous model).
    cfg.save_robot_record("r1", {"model": "nope"}, allow_create=False)
    assert cfg.get_robot_record("r1")["model"] == "ms6mt"


def test_robot_endpoint_rejects_unknown_model(tmp_lerobot_home, monkeypatch, client: TestClient) -> None:
    _isolate_robots(tmp_lerobot_home, monkeypatch)
    res = client.post("/robots/r2?create=true", json={"model": "nope"})
    assert res.status_code == 400
    added = client.post("/robot-models/presets/ms6mt")
    assert added.status_code == 200
    ok = client.post("/robots/r2?create=true", json={"model": "ms6mt"})
    assert ok.status_code == 200 and ok.json()["robot"]["model"] == "ms6mt"
    patched = client.post("/robots/r2", json={"model": "so101"})
    assert patched.status_code == 200 and patched.json()["robot"]["model"] == "so101"


def test_legacy_ms6mt_record_is_available_after_upgrade(tmp_lerobot_home, monkeypatch, client):
    from leforge.utils import config as cfg
    _isolate_robots(tmp_lerobot_home, monkeypatch)
    (tmp_lerobot_home / "robots" / "existing.json").write_text('{"model":"ms6mt"}')
    ids = [model["id"] for model in client.get("/robot-models").json()["models"]]
    assert ids == ["so101", "ms6mt"]
    assert cfg.get_robot_record("existing")["model"] == "ms6mt"
    assert client.get("/robot-models/ms6mt").status_code == 200


def test_new_install_can_add_ms6mt_without_changing_so101(tmp_lerobot_home, client):
    before = client.get("/robot-models").json()["models"]
    assert [model["id"] for model in before] == ["so101"]
    assert client.get("/robot-models/ms6mt").status_code == 404
    assert client.post("/robot-models/presets/unknown").status_code == 400
    assert client.post("/robot-models/presets/ms6mt").status_code == 200
    after = client.get("/robot-models").json()["models"]
    assert [model["id"] for model in after] == ["so101", "ms6mt"]
    assert after[0] == before[0]
    assert client.post("/robot-models/presets/ms6mt").status_code == 200
