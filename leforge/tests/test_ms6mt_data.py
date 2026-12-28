"""Offline only. Fixtures remain in temporary directories."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from leforge import ms6mt_data as d


class DataTests(unittest.TestCase):
    def setUp(self):
        root=tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.enterContext(patch.object(d,"ROOT",Path(root.name)/"ms6mt"))

    def test_observations(self):
        meta=d.save([(i/5,[i]*7,None,None) for i in range(5)],"fixture","monitor")
        name=meta["name"]
        self.assertIsNone(d.replay(name)["rows"][0]["action"])
        with self.assertRaises(ValueError):
            d.learn(name,1)
        targets=",".join(d.HEADER[:1]+d.TARGET)+"\n"+"\n".join(str(i/5)+",1,2,3,4,5,6,7" for i in range(5))
        with self.assertRaises(ValueError):
            d.ingest(dict(name=name,csv=targets.replace("0.2,","0.3,")))
        demo=d.ingest(dict(name=name,csv=targets))
        self.assertEqual(d.replay(demo["name"])["rows"][0]["action"][-1],7)

    def test_state(self):
        text=",".join(d.HEADER+d.TARGET)+"\n"+"\n".join(str(i/5)+",1,2,3,4,5,6,7,8,9,10,11,12,13,14" for i in range(6))
        meta=d.ingest(dict(task="fixture",csv=text))
        self.assertEqual(d.learn(meta["name"],2)["kind"],"MLP")
        self.assertEqual(len(d.learn(meta["name"],1,True)["pred"][0]),7)

    def test_vision(self):
        import torch
        torch.set_num_threads(2)
        rows=[(i/5,[i]*7,[i+1]*7,np.full((64,80,3),i*20,np.uint8)) for i in range(6)]
        meta=d.save(rows,"fixture","unit")
        name=meta["name"]
        self.assertTrue(d.replay(name)["rows"][0]["jpeg"])
        self.assertEqual(d.learn(name,1)["kind"],"ACT")
        self.assertEqual(len(d.learn(name,1,True)["pred"]),6)

    def test_schema(self):
        for value in ([0]*6,[1]*6+[101],[float("nan")]*7):
            with self.assertRaises(ValueError):
                d.check_pose(value)
        with self.assertRaises(ValueError):
            d.resolve("../outside")

    def test_capture(self):
        import asyncio
        from unittest.mock import AsyncMock, Mock
        from types import SimpleNamespace
        from starlette.websockets import WebSocketDisconnect
        from leforge.ms6mt_panel import _EXCLUSIVE
        import threading,time
        camera=SimpleNamespace(frame_lock=threading.Lock(),latest_frame=np.zeros((32,48,3),np.uint8),latest_timestamp=0)
        robot=Mock(cameras={"front":camera})
        robot.positions.return_value=dict(zip(d.KEYS,range(7)))
        with self.assertRaises(ValueError):
            d.sample_monitor(robot)
        def feedback():
            camera.latest_timestamp=time.perf_counter()
            return dict(zip(d.KEYS,range(7)))
        robot.positions.side_effect=feedback
        self.enterContext(patch("leforge.utils.config.get_robot_record",return_value={"model":"ms6mt"}))
        create=self.enterContext(patch("leforge.ms6mt_panel.create_robot",return_value=robot))
        for ending in ("save","discard",WebSocketDisconnect()):
            robot.reset_mock()
            ws=AsyncMock()
            ws.headers={"host":"localhost:8000","origin":"http://localhost:8000"}
            ws.client=SimpleNamespace(host="127.0.0.1")
            ws.receive_json.return_value=dict(op="record",task="fixture",camera=0)
            ws.receive_text.side_effect=["next","next",ending]
            asyncio.run(d.capture(ws,"MS6MT"))
            self.assertEqual(create.call_args.kwargs["ms6mt_mode"],"monitor")
            robot.send_action.assert_not_called()
            robot.disconnect.assert_called_once()
            self.assertFalse(_EXCLUSIVE.locked())
            packets=[c.args[0] for c in ws.send_json.call_args_list]
            if ending=="save":
                self.assertTrue(packets[-2]["released"],packets)
                meta=packets[-1]["saved"]
                self.assertTrue(meta["camera"])
                self.assertFalse(meta["labeled"])
                self.assertEqual(meta["frames"],3)
            else:
                self.assertFalse(any("saved" in p for p in packets))
