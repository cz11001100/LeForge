import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import numpy as np

from leforge.ms6mt_panel import Twin, twin_session

DEG = [-89.993, -90.014, -90.001, -25.006, 89.994, -.016]


class TwinTest(unittest.TestCase):
    def test_projection(self):
        t = Twin()
        arm = t.project(DEG + [None])
        self.assertEqual(len(arm), 7)
        # ARM Jog screenshot, no tool/user offset. Remove the virtual stand.
        flange_mm = np.array(arm[5][:3]) * 1000 - [0, 0, 46]
        np.testing.assert_allclose(flange_mm, [-134.924, -539.858, 629.365], atol=.05, rtol=0)
        closed, opened = [np.array(t.project(DEG + [g])) for g in (0, 100)]
        np.testing.assert_allclose(arm, opened[:7])
        np.testing.assert_allclose(np.linalg.norm(opened[7:, :3]-closed[7:, :3], axis=1), .05)
        for bad in (DEG, DEG + [101], [float('nan')] * 7):
            with self.assertRaises(ValueError):
                t.project(bad)

    def test_stream(self):
        for messages in (["read","next","disconnect"], ["read","step"], ["control"]):
            ws = AsyncMock()
            ws.headers = {"host":"localhost:8000","origin":"http://localhost:8000"}
            ws.client = SimpleNamespace(host="127.0.0.1")
            ws.receive_text.side_effect = messages
            robot = Mock(info={"mode":"read"})
            robot.positions.side_effect = [dict(enumerate(p)) for p in (DEG, [0.]*6)]
            with patch("leforge.utils.config.get_robot_record", return_value={"model":"ms6mt"}), patch(
                    "leforge.ms6mt_panel.create_robot", return_value=robot) as factory:
                asyncio.run(twin_session(ws, "MS6MT"))
            packets = [call.args[0] for call in ws.send_json.call_args_list]
            robot.send_action.assert_not_called()
            if messages[0] == "read":
                factory.assert_called_once_with(backend="ms6mt", ms6mt_mode="read", ms6mt_pgia=False, cameras={})
                robot.disconnect.assert_called_once()
                self.assertEqual(packets[0]["pose"], DEG + [None])
            else:
                factory.assert_not_called()
            if messages[-1] == "disconnect":
                self.assertNotEqual(packets[0]["bodies"], packets[1]["bodies"])
                self.assertEqual(packets[-1], {"released": True})
            else:
                self.assertIn("error", packets[-1])
