"""Round trips for timestamped sources and the v2.1 writer."""

import json

import numpy as np
import pandas as pd
import pytest
from leforge.dataset_io import ImportProfile, detect_format, inspect_source
from leforge.dataset_io.common import Episode, encode_jpeg
from leforge.dataset_io.formats import read_episodes
from leforge.dataset_io.time_alignment import align
from leforge.dataset_io.v2_export import export_episodes, verify, write_video


def test_clock_alignment_rejects_gap_in_middle():
    with pytest.raises(ValueError, match="第 1 帧"):
        align({"a": [0, 200_000_000], "b": [0, 100_000_000, 200_000_000]}, 10, 25)


@pytest.mark.parametrize("storage", ["sqlite3", "mcap", "ros1"])
def test_rosbag_formats_timestamp_alignment(tmp_path, storage):
    pytest.importorskip("rosbags")
    from rosbags import rosbag1, rosbag2
    from rosbags.typesys import Stores, get_typestore

    ros1 = storage == "ros1"
    store = get_typestore(Stores.ROS1_NOETIC if ros1 else Stores.ROS2_HUMBLE)
    header_cls = store.types["std_msgs/msg/Header"]
    time = store.types["builtin_interfaces/msg/Time"](sec=0, nanosec=0)
    header = header_cls(seq=0, stamp=time, frame_id="") if ros1 else header_cls(stamp=time, frame_id="")
    type_name = "sensor_msgs/msg/JointState"
    joint = store.types[type_name]
    bag = tmp_path / ("sample.bag" if ros1 else "sample")
    writer = (
        rosbag1.Writer(bag)
        if ros1
        else rosbag2.Writer(bag, version=9, storage_plugin=rosbag2.StoragePlugin[storage.upper()])
    )
    serialize = store.serialize_ros1 if ros1 else store.serialize_cdr
    with writer:
        connections = [writer.add_connection(name, type_name, typestore=store) for name in ("/q", "/command")]
        image_type = "sensor_msgs/msg/CompressedImage"
        camera = writer.add_connection("/rgb", image_type, typestore=store)
        pixels = np.full((24, 32, 3), 100, dtype=np.uint8)
        image = store.types[image_type](header, "jpeg", np.frombuffer(encode_jpeg(pixels), dtype=np.uint8))
        empty = np.empty(0, np.float64)
        for i in range(5):
            item = joint(header, ["j"], np.array([float(i)]), empty, empty)
            for offset, connection in zip((0, 1_000_000), connections, strict=True):
                writer.write(connection, i * 100_000_000 + offset, serialize(item, type_name))
            writer.write(camera, i * 100_000_000 + 2_000_000, serialize(image, image_type))
    source = next(bag.glob("*.mcap")) if storage == "mcap" else bag
    profile = ImportProfile(state_key="/q", action_key="/command", image_keys={"/rgb": "up"})
    result = inspect_source(source, profile=profile, fps=10)
    assert result["preset"] == "rosbag"
    assert result["summary"]["mapped"]["frames"] == 4
    assert result["summary"]["mapped"]["first_action"] == [0]
    episode = next(read_episodes(source, "rosbag", profile, 10, ""))
    np.testing.assert_allclose(episode.images["up"][0], pixels, atol=1)


def test_v2_roundtrip_with_video_and_per_frame_tasks(tmp_path):
    values = np.array([[0.25, 1], [2.5, 3], [4.75, 5]], np.float32)
    images = [np.full((24, 32, 3), val, np.uint8) for val in (32, 127, 192)]
    ep = Episode(0, values, values + 2, {"up": images}, frame_tasks=["pick", "place", "place"])
    out = tmp_path / "v2"
    export_episodes(iter([ep]), out, fps=10, quality=95, features={}, robot_type="so_follower")
    assert verify(out)["ok"]
    assert detect_format(out) == "lerobot_v2"
    loaded = next(read_episodes(out, "lerobot_v2", ImportProfile(), 10, ""))
    np.testing.assert_array_equal(loaded.state, values)
    np.testing.assert_array_equal(loaded.action, ep.action)
    assert loaded.frame_tasks == ep.frame_tasks
    assert abs(loaded.images["up"][1].mean() - 127) <= 3


def test_video_manifest_uses_pts_and_measured_actions(tmp_path):
    images = [np.full((24, 32, 3), n, np.uint8) for n in (32, 127, 192)]
    write_video(tmp_path / "up.mp4", images, fps=10, quality=95)
    pd.DataFrame(
        {
            "timestamp_ns": [123, 100_000_123, 200_000_123],
            "state": [[3], [4], [5]],
            "action": [[10], [11], [12]],
        }
    ).to_parquet(tmp_path / "signals.parquet")
    (tmp_path / "video_dataset.json").write_text(
        json.dumps(
            {
                "fps": 10,
                "episodes": [
                    {"table": "signals.parquet", "videos": {"up": {"path": "up.mp4", "start_ns": 123}}}
                ],
            }
        )
    )
    result = inspect_source(tmp_path, profile=ImportProfile())
    assert result["preset"] == "video_with_actions"
    assert result["summary"]["mapped"]["frames"] == 3
    assert result["summary"]["mapped"]["first_action"] == [10]


def test_prepared_rlds_drops_final_observation_without_action(tmp_path):
    pytest.importorskip("tensorflow")
    tfds = pytest.importorskip("tensorflow_datasets")
    spec = tfds.features.FeaturesDict(
        {
            "steps": tfds.features.Dataset(
                {
                    "is_first": np.bool_,
                    "is_last": np.bool_,
                    "observation": {"state": tfds.features.Tensor(shape=(1,), dtype=np.float32)},
                    "action": tfds.features.Tensor(shape=(1,), dtype=np.float32),
                }
            ),
            "language_instruction": tfds.features.Text(),
        }
    )
    table = {
        "steps": [
            {"is_first": i == 0, "is_last": i == 2, "observation": {"state": [i]}, "action": [10 + i]}
            for i in range(3)
        ],
        "language_instruction": "move",
    }
    builder = tfds.dataset_builders.AdhocBuilder(
        name="leforge_test",
        version="1.0.0",
        features=spec,
        split_datasets={"train": [("episode", table)]},
        data_dir=tmp_path,
    )
    builder.download_and_prepare()
    root = tmp_path / "leforge_test/1.0.0"
    assert inspect_source(root)["preset"] == "rlds"
    episode = next(read_episodes(root, "rlds", ImportProfile(), 30, ""))
    assert episode.task == "move"
    np.testing.assert_array_equal(episode.action[:, 0], [10, 11])
