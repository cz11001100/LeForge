import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
import pytest
from leforge import ms6mt_data as d


def test_six_axis_sample_and_missing_mode():
    robot = Mock()
    robot.positions.return_value = {f"j{i}.pos": float(i) for i in range(1, 7)}
    robot.info = {"drag": 1}
    robot.arm.get_mode.side_effect = RuntimeError("unsupported")
    frame = d.teach_sample(robot, 0)
    assert frame["joints_deg"] == [1, 2, 3, 4, 5, 6]
    assert frame["controller_mode"] is None and frame["mode_error"] == "unsupported"
    robot.send_action.assert_not_called()


def test_save_preserves_observations_without_fabricating_jaw_or_actions(tmp_path, monkeypatch):
    monkeypatch.setattr(d, "TEACH_ROOT", tmp_path)
    samples = [{"elapsed_s": 1.0, "joints_deg": [0] * 6}, {"elapsed_s": 1.1, "joints_deg": [1] * 6}]
    result = d.save_teach(samples, "ms6mt", "test")
    saved = json.loads((tmp_path / result["path"].split("/")[-1]).read_text())
    assert saved["samples"] == samples and saved["gripper"] is None and saved["actions"] is None
    assert result["frames"] == 2
    with pytest.raises(ValueError): d.save_teach(samples[::-1], "ms6mt", "test")


def test_session_uses_read_only_connection_and_does_not_command(monkeypatch):
    robot = Mock()
    robot.positions.return_value = {f"j{i}.pos": float(i) for i in range(1, 7)}
    robot.arm.get_mode.return_value = 1
    robot.info = {"drag": 1}
    panel = Mock(robot=robot)
    monkeypatch.setattr(d, "Panel", lambda: panel)
    monkeypatch.setattr("leforge.utils.config.get_robot_record", lambda name: {"model": "ms6mt"})
    ws = AsyncMock()
    ws.headers = {"host": "localhost:8000", "origin": "http://localhost:8000"}
    ws.client = SimpleNamespace(host="127.0.0.1")
    ws.receive_json.side_effect = [{"op": "observe"}, {"op": "disconnect"}]
    asyncio.run(d.teach_observe(ws, "MS6MT"))
    panel.start.assert_called_once_with({"mode": "read", "pgia": False})
    panel.close.assert_called_once()
    robot.send_action.assert_not_called()
    robot.arm.set_free_drive_mode.assert_not_called()
