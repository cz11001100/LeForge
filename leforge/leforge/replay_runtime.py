# Copyright 2025 The HuggingFace Inc. team. All rights reserved.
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

"""LeRobot replay wrapper that publishes SimRobot camera frames for the web UI."""

from __future__ import annotations

import logging
import time
from pathlib import Path

logger = logging.getLogger(__name__)

_PREVIEW_DIR = Path.home() / ".cache" / "huggingface" / "lerobot" / "inference_preview"
_PREVIEW_INTERVAL_S = 0.2


def _install_sim_preview(robot) -> None:
    if getattr(robot.config, "type", None) != "sim":
        return
    try:
        import cv2
        import numpy as np
    except ImportError:
        logger.warning("cv2/numpy unavailable; replay preview disabled")
        return

    original = robot.get_observation
    last_write = 0.0

    def get_observation():
        nonlocal last_write
        obs = original()
        now = time.monotonic()
        if now - last_write < _PREVIEW_INTERVAL_S:
            return obs
        last_write = now
        _PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
        for name in robot.cameras:
            frame = obs.get(name)
            if frame is None:
                continue
            try:
                bgr = cv2.cvtColor(np.asarray(frame), cv2.COLOR_RGB2BGR)
                ok, buf = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, 85])
                if ok:
                    tmp = _PREVIEW_DIR / f"{name}.tmp"
                    tmp.write_bytes(buf.tobytes())
                    tmp.replace(_PREVIEW_DIR / f"{name}.jpg")
            except Exception:
                logger.debug("Replay preview write failed for %s", name, exc_info=True)
        return obs

    robot.get_observation = get_observation
    logger.info("SimRobot replay preview publisher started")


def main() -> None:
    import lerobot.scripts.lerobot_replay as lr

    original_make_robot = lr.make_robot_from_config

    def make_robot_with_preview(config):
        robot = original_make_robot(config)
        _install_sim_preview(robot)
        return robot

    lr.make_robot_from_config = make_robot_with_preview
    lr.main()


if __name__ == "__main__":
    main()
