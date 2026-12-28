"""No SDK, physical camera, controller or saved robot configuration required."""
import unittest
import numpy as np

from leforge.ms6mt_sim import HOME, TRAY, Table


class TableTests(unittest.TestCase):
    def setUp(self):
        self.s = Table()

    def test_init_and_isolation(self):
        np.testing.assert_allclose(self.s.pose(), HOME)
        self.assertEqual(len(self.s.frame()["bodies"]), 13)
        goal = [*HOME[:6],30]
        goal[1] += 5
        self.s.command({"op":"target","pose":goal})
        self.s.step(700)
        np.testing.assert_allclose(self.s.pose(),goal,atol=.05)
        np.testing.assert_allclose(Table().pose(),HOME)

    def test_step_and_pause(self):
        self.s.command({"op":"demo"})
        self.s.step(300)
        self.s.command({"op":"pause"})
        before = self.s.frame()
        self.s.step(300)
        self.assertEqual(before,self.s.frame())
        self.s.command({"op":"cancel"})
        self.assertFalse(self.s.queue)
        self.s.command({"op":"reset"})
        np.testing.assert_allclose(self.s.pose(),HOME)

    def test_end_effector(self):
        start = self.s.d.site_xpos[0].copy()
        for i in range(3):
            self.s.command({"op":"translate","axis":i,"mm":-10})
        self.s.step(500)
        np.testing.assert_allclose(self.s.d.site_xpos[0],start-.01,atol=.0001)

    def test_validation(self):
        for q in ([0]*6, [0]*6+[101], [200]*7, [float("nan")]*7):
            with self.assertRaises(ValueError):
                self.s.command({"op":"target","pose":q})
        for op in ("on","off","claim","confirm","connect","record"):
            with self.assertRaises(ValueError):
                self.s.command({"op":op})

    def test_physical_grasp(self):
        self.s.demo()
        heights = np.zeros(4)
        for i in range(1300):
            self.s.step(13+i%15)
            heights = np.maximum(heights,self.s.d.xpos[-4:,2])
        self.assertTrue(np.all(heights>.15),heights)
        self.assertEqual(self.s.frame()["score"],4)
        np.testing.assert_allclose(self.s.d.xpos[-4:,:2],TRAY,atol=.01)
        np.testing.assert_allclose(self.s.pose(),HOME,atol=.05)
