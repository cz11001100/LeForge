"""An optional arm must not take down the SO-101 workflows."""
import subprocess
import sys


def _run(code):
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_so101_import_does_not_load_ms6mt():
    _run('''
import sys
from lerobot.robots.so_follower import SO101FollowerConfig
from lerobot.robots import RobotConfig
assert "lerobot.robots.ms6mt" not in sys.modules
assert SO101FollowerConfig(port="test").type in ("so100_follower", "so101_follower")
''')


def test_server_starts_when_ms6mt_import_fails():
    _run('''
import sys
import importlib.abc
class BlockMS6MT(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.startswith(("leforge.ms6mt", "lerobot.robots.ms6mt")):
            raise ImportError("simulated broken MS6MT")
sys.meta_path.insert(0, BlockMS6MT())
from leforge.server import app
from fastapi.testclient import TestClient
response = TestClient(app).get("/robot-models")
assert response.status_code == 200
assert any(model["id"] == "so101" for model in response.json()["models"])
assert "lerobot.robots.ms6mt" not in sys.modules
''')


def test_broken_builtin_metadata_keeps_other_arm(monkeypatch):
    from pathlib import Path
    from leforge import robot_models
    original = Path.read_text

    def read_text(path, *args, **kwargs):
        if path.name == "ms6mt.json":
            return "{broken"
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text)
    models = robot_models._load_builtin_models()
    assert "so101" in models
    assert "ms6mt" not in models
    assert "ms6mt" in robot_models.BUILTIN_MODEL_IDS


def test_ms6mt_hardware_and_simulation_fail_independently():
    for blocked, absent, present in (
        ("leforge.ms6mt_jog", "/ws/ms6mt/{name}", "/ws/simulation/ms6mt"),
        ("leforge.ms6mt_sim_api", "/ws/simulation/ms6mt", "/ws/ms6mt/{name}"),
    ):
        _run(f'''
import sys
import importlib.abc
class BlockOne(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == {blocked!r}:
            raise ImportError("simulated component failure")
sys.meta_path.insert(0, BlockOne())
from leforge.server import app
def all_paths(routes):
    for route in routes:
        if hasattr(route, "path"):
            yield route.path
        if hasattr(route, "original_router"):
            yield from all_paths(route.original_router.routes)
paths = set(all_paths(app.routes))
assert {absent!r} not in paths
assert {present!r} in paths
assert "/robot-models" in paths
from leforge.robot_factory import create_robot_config
assert create_robot_config(backend="hardware", follower_port="test").port == "test"
assert create_robot_config(backend="sim").id == "leforge_sim"
''')


def test_legacy_workflow_entrypoints_reject_unknown_models_and_backends(client):
    # Validate before any connection, process, or hardware session is started.
    for endpoint, payload in (
        ("/move-arm", {}),
        ("/start-recording", {"dataset_repo_id": "local/test", "single_task": "test"}),
        ("/start-replay", {"repo_id": "local/test"}),
        ("/start-inference", {"policy_ref": "example"}),
    ):
        for backend, model in (("unknown_arm", "so101"), ("hardware", "unknown_arm"), ("sim", "ms6mt")):
            response = client.post(endpoint, json={**payload, "backend": backend, "robot_model": model})
            assert response.status_code == 422, (endpoint, response.text)
            expected = "backend" if backend == "unknown_arm" else "robot_model"
            assert any(error["loc"][-1] == expected for error in response.json()["detail"])


def test_ms6mt_adapter_failure_does_not_load_for_so101_real_or_sim():
    _run('''
import sys
import importlib.abc
class BlockMSAdapter(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.startswith(("leforge.robot_backends.ms6mt", "lerobot.robots.ms6mt")):
            raise ImportError("simulated MS6MT adapter failure")
sys.meta_path.insert(0, BlockMSAdapter())
from leforge.robot_factory import create_robot_config, robot_cli_args
assert create_robot_config(backend="hardware", follower_port="test").port == "test"
assert create_robot_config(backend="sim").id == "leforge_sim"
assert "--robot.type=so101_follower" in robot_cli_args(backend="hardware")
assert "--robot.type=sim" in robot_cli_args(backend="sim")
''')
