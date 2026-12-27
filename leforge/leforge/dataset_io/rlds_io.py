"""Import prepared local TFDS RLDS data, one RLDS episode at a time."""

from pathlib import Path

import numpy as np

from .common import Episode, as_float_matrix, to_rgb_uint8


def looks_like(path: Path) -> bool:
    return (path / "dataset_info.json").is_file() and (path / "features.json").is_file()


def _builder(path):
    try:
        import tensorflow  # noqa: F401
        import tensorflow_datasets as tfds
    except ImportError as exc:
        raise ValueError("导入 RLDS 需要 tensorflow 和 tensorflow-datasets") from exc
    return tfds, tfds.builder_from_directory(str(path))


def _fields(features, prefix=""):
    for key, feature in features.items():
        path = f"{prefix}{key}"
        if hasattr(feature, "items"):
            yield from _fields(feature, f"{path}/")
        else:
            yield {"key": path, "shape": list(feature.shape), "dtype": str(feature.dtype)}


def inspect(path: Path) -> dict:
    _, builder = _builder(path)
    features = dict(builder.info.features.items())
    steps = features.get("steps")
    if steps is None or not hasattr(steps, "feature"):
        raise ValueError("TFDS 数据缺少 RLDS steps 字段")
    splits = {name: split.num_examples for name, split in builder.info.splits.items()}
    return {
        "episode_count": splits.get("train") or (next(iter(splits.values())) if len(splits) == 1 else None),
        "fields": list(_fields(steps.feature)),
        "warnings": [f"可用 TFDS 分组 {list(splits)}。请映射 steps 内字段，默认使用 train 或唯一分组。"],
    }


def _at(record, path):
    for segment in path.split("/"):
        record = record[segment]
    return record


def iter_episodes(path, profile, fps, task):
    tfds, builder = _builder(path)
    names = list(builder.info.splits)
    split = profile.tfds_split or ("train" if "train" in names else names[0] if len(names) == 1 else "")
    if split not in names:
        raise ValueError(f"请选择 tfds_split，可用 {names}")
    state_key = profile.state_key or "observation/state"
    action_key = profile.action_key or "action"
    cameras = profile.image_keys or {}
    dataset = builder.as_dataset(split=split, shuffle_files=False)
    for index, episode in enumerate(tfds.as_numpy(dataset)):
        state, actions = [], []
        images = {name: [] for name in cameras.values()}
        ended = False
        for step_index, step in enumerate(episode["steps"]):
            if ended or bool(step["is_first"]) != (step_index == 0):
                raise ValueError(f"RLDS 第 {index} 集回合边界无效")
            if step["is_last"]:
                ended = True
                continue  # RLDS marks this observation as the end of the previous action.
            state.append(_at(step, state_key))
            actions.append(_at(step, action_key))
            for key, name in cameras.items():
                images[name].append(to_rgb_uint8(_at(step, key)))
        if not ended or not actions:
            raise ValueError(f"RLDS 第 {index} 集缺少结束标记或有效动作")
        prompt = task or episode.get("language_instruction") or ""
        if isinstance(prompt, bytes):
            prompt = prompt.decode("utf-8")
        yield Episode(
            index,
            as_float_matrix(np.stack(state)),
            as_float_matrix(np.stack(actions)),
            images,
            str(prompt),
            fps,
        )
