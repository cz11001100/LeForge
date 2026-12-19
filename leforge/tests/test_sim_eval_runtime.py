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

from __future__ import annotations

import json

import numpy as np

from leforge.sim_eval_runtime import _three_view_frame, _write_eval_info


def test_three_view_frame_concatenates_in_policy_order() -> None:
    frames = {
        "up": np.zeros((4, 6, 3), dtype=np.uint8),
        "side": np.ones((4, 6, 3), dtype=np.uint8),
        "wrist": np.full((4, 6, 3), 2, dtype=np.uint8),
    }
    view = _three_view_frame(frames)
    assert view.shape == (4, 18, 3)
    assert np.all(view[:, :6] == 0)
    assert np.all(view[:, 6:12] == 1)
    assert np.all(view[:, 12:] == 2)
    assert _three_view_frame({"up": frames["up"]}) is None


def test_write_eval_info_matches_sim_eval_reader_schema(tmp_path) -> None:
    rows = [
        {"episode": 0, "task": "grasp the red ball", "success": True, "reward": 1.0, "steps": 2, "max_lift_m": 0.06},
        {"episode": 1, "task": "grasp the red ball", "success": False, "reward": 0.0, "steps": 2, "max_lift_m": 0.0},
    ]
    info = _write_eval_info(tmp_path, rows, ["/tmp/episode_0.mp4"], 1.25)

    assert info["overall"]["n_episodes"] == 2
    assert info["overall"]["n_success"] == 1
    assert info["overall"]["pc_success"] == 50.0
    assert info["per_task"][0]["metrics"]["env_metrics"] == rows
    assert json.loads((tmp_path / "eval_info.json").read_text()) == info
