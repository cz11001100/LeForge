"""Read-only paired RGB audit. Reuse the video timing audit and check all low-dimensional rows."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import torch
from leforge.grasp_task import TASKS, checkpoint_task_inputs
from leforge.sim_runtime import sim_scene_kwargs
from lerobot.policies.act.configuration_act import ACTConfig
from lerobot.utils.constants import ACTION, OBS_ENV_STATE, OBS_STATE
from lerobot.utils.feature_utils import dataset_to_policy_features
from pilot_three_camera import dump, require
from verify_three_camera import audit_normalization


def audit_pair(path, seed):
    dataset = path / "dataset"
    stats = json.loads((dataset / "meta/stats.json").read_text())
    info = json.loads((dataset / "meta/info.json").read_text())
    manifest = json.loads((path / "manifest.json").read_text())
    verified = json.loads((path / "verification.json").read_text())
    features = dataset_to_policy_features(info["features"])
    cfg = ACTConfig(
        output_features={ACTION: features.pop(ACTION)},
        input_features=features,
        device="cpu",
    )
    data = pq.read_table(dataset / "data").sort_by("index")
    np.testing.assert_array_equal(
        data["index"].to_numpy(), np.arange(info["total_frames"])
    )
    batch = {
        k: torch.tensor(data[k].to_pylist(), dtype=torch.float32)
        for k in (OBS_STATE, OBS_ENV_STATE, ACTION)
    }
    for key, values in batch.items():
        for label, fn in (("mean", np.mean), ("std", np.std)):
            np.testing.assert_allclose(
                fn(values.double().numpy(), axis=0),
                stats[key][label],
                rtol=1e-5,
                atol=1e-5,
            )
    for i, (task, episode) in enumerate(zip(TASKS, verified["episodes"], strict=True)):
        kwargs = sim_scene_kwargs(instruction=task)
        code = checkpoint_task_inputs(path, cfg, kwargs, task)
        require(
            kwargs["cameras"] == manifest["camera_map"],
            "Mismatch between capture and inference",
        )
        mask = data["episode_index"].to_numpy() == i
        n = int(mask.sum())
        require(
            episode["seed"] == seed
            and episode["task"] == task
            and episode["frames"] == n,
            "Episode mismatch",
        )
        np.testing.assert_array_equal(
            batch[OBS_ENV_STATE][mask], np.tile(list(code.values()), (n, 1))
        )
        np.testing.assert_array_equal(
            data["frame_index"].to_numpy()[mask], np.arange(n)
        )
        np.testing.assert_array_equal(
            data["task_index"].to_numpy()[mask], np.full(n, i)
        )
        with np.load(path / f"episode-{i}/reference.npz") as ref:
            for k, name in ((OBS_STATE, "states"), (ACTION, "actions")):
                np.testing.assert_array_equal(batch[k][mask], ref[name])
            np.testing.assert_allclose(
                data["timestamp"].to_numpy()[mask], ref["times"], rtol=0, atol=1e-6
            )
        require(set(episode["video"]) == set(kwargs["cameras"]), "Missing camera")
        for stream in episode["video"].values():
            before, same, after = stream["mae_previous_same_next"]
            require(
                same < min(before, after) and stream["frames"] == n,
                "Prior video alignment check failed",
            )
    return {
        "seed": seed,
        "frames": data.num_rows,
        "max_action_roundtrip_error": audit_normalization(cfg, stats, batch),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pairs", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    torch.set_num_threads(1)
    seeds = json.loads((args.pairs / "plan.json").read_text())["seeds"]
    dump(args.out, [audit_pair(args.pairs / str(seed), seed) for seed in seeds])
