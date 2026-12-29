"""Vendor configuration inspection never commands an arm."""
from types import SimpleNamespace
from unittest.mock import Mock

from leforge.ms6mt_jog import Manual


def manual():
    r, c = Mock(), Mock()
    r.get_limit.return_value = [-170., 170.]
    robot = SimpleNamespace(mode="read", jaw=None, config=SimpleNamespace(pgia=False),
                            arm=r, controller=c, info={"sdk": "v2", "firmware": "test"})
    return Manual(SimpleNamespace(robot=robot)), r, c


def test_readiness_reads_config_without_changing_robot():
    obj, r, c = manual()
    r.get_mode.return_value = 0
    r.get_mount_pos.return_value = [0., 0., 0., 0., 180., 0.]
    r.get_payload.return_value = [1.] + [0.] * 9
    out = obj.gravity_readiness()
    assert out["values"]["control_mode"] == 0
    assert out["values"]["mount_pose"][4] == 180.
    assert len(out["values"]["payload"]) == 10
    assert out["errors"] == {}
    c.login.assert_not_called()
    r.attach.assert_not_called()
    r.set_free_drive_mode.assert_not_called()
    r.set_payload.assert_not_called()
    r.set_mount_pos.assert_not_called()
    c.set_power_enable.assert_not_called()


def test_invalid_and_unavailable_values_remain_unknown():
    obj, r, _ = manual()
    r.get_mode.return_value = 3
    r.get_mount_pos.return_value = [float("nan")] * 6
    r.get_payload.side_effect = RuntimeError("unsupported")
    out = obj.gravity_readiness()
    assert all(v is None for v in out["values"].values())
    assert set(out["errors"]) == {"control_mode", "mount_pose", "payload"}
    r.set_free_drive_mode.assert_not_called()


def test_readiness_routed_by_both_websocket_handlers():
    import asyncio
    import threading
    from leforge.ms6mt_jog import _commands
    from leforge.ms6mt_jog_linux import commands

    async def exercise(handler):
        reply_seen = asyncio.Event()
        calls = []
        arm = SimpleNamespace(owned=False, stop_requested=threading.Event(),
                              status=lambda: {}, gravity_readiness=lambda: {"values": {"control_mode": 0}})
        async def send_json(packet):
            calls.append(packet)
            if "gravity_readiness" in packet:
                reply_seen.set()
        sent = False
        async def receive_json():
            nonlocal sent
            if not sent:
                sent = True
                return {"op": "gravity_readiness"}
            await reply_seen.wait()
            return {"op": "close"}
        ws = SimpleNamespace(send_json=send_json, receive_json=receive_json)
        await asyncio.wait_for(handler(ws, arm), 3)
        assert any(packet.get("gravity_readiness", {}).get("values", {}).get("control_mode") == 0 for packet in calls)
    asyncio.run(exercise(_commands))
    asyncio.run(exercise(commands))
