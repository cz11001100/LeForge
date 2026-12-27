"""Empirical servo-position offsets; not a measurement of joint torque."""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path

import numpy as np

PROFILE_DIR = Path.home() / '.config' / 'leforge' / 'gravity_profiles'
JOINTS = ('shoulder_lift', 'elbow_flex')


def calibration_hash(cal):
    data = {m: {'id': int(cal[m].id), 'drive_mode': int(cal[m].drive_mode),
                'homing_offset': int(cal[m].homing_offset), 'range_min': int(cal[m].range_min),
                'range_max': int(cal[m].range_max)} for m in cal}
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _path(port, config):
    key = hashlib.sha256(json.dumps([port, config]).encode()).hexdigest()
    return PROFILE_DIR / (key + '.json')


def fit(samples, port, config, fingerprint, directions):
    if len(samples) < 6:
        raise ValueError('至少需要 6 个不同姿态的样本')
    if set(directions) != set(JOINTS) or any(directions[j] not in (-1, 1) for j in JOINTS):
        raise ValueError('需要确认肩、肘的运动方向')
    x = np.array([[s['positions'][j] for j in JOINTS] for s in samples], dtype=float)
    y = np.array([[s['offsets'][j] for j in JOINTS] for s in samples], dtype=float)
    wrist = np.array([[s['positions']['wrist_flex'], s['positions']['wrist_roll']] for s in samples], dtype=float)
    if not (np.isfinite(x).all() and np.isfinite(y).all() and np.isfinite(wrist).all()) or (np.abs(y) > 2).any():
        raise ValueError('样本含无效数据或偏置超过 ±2°')
    if (np.ptp(x, axis=0) < 20).any():
        raise ValueError('肩、肘采样范围各需至少 20°')
    if (np.ptp(wrist, axis=0) > 10).any():
        raise ValueError('采样期间腕关节变化不能超过 10°')
    # Fit a regularized local plane. The design must span two dimensions.
    center = x.mean(axis=0)
    scale = np.maximum(np.ptp(x, axis=0), 1)
    design = np.column_stack([np.ones(len(x)), (x - center) / scale])
    if np.linalg.matrix_rank(design) < 3 or np.linalg.cond(design) > 20:
        raise ValueError('姿态分布不足：肩、肘要分别变化，避免全部采在一条轨迹上')
    coefficients = np.linalg.lstsq(design, y, rcond=None)[0]
    error = np.sqrt(np.mean((design @ coefficients - y) ** 2, axis=0))
    if max(error) > 0.5:
        raise ValueError('拟合误差超过 0.5°，请检查重复姿态和采样一致性')
    return {'version': 1, 'port': port, 'config_file': config, 'calibration_hash': fingerprint,
            'directions': directions, 'samples': samples, 'center': center.tolist(), 'scale': scale.tolist(),
            'coefficients': coefficients.tolist(), 'wrist_center': wrist.mean(axis=0).tolist(),
            'rmse_deg': error.tolist()}


def _inside_hull(points, point):
    points = sorted(set(map(tuple, points)))
    if len(points) < 3:
        return False
    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower = []
    for p in points:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0: lower.pop()
        lower.append(p)
    upper = []
    for p in reversed(points):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0: upper.pop()
        upper.append(p)
    hull = lower[:-1] + upper[:-1]
    return len(hull) >= 3 and all(cross(hull[i], hull[(i + 1) % len(hull)], point) >= -1e-8 for i in range(len(hull)))


def evaluate(profile, positions):
    x = np.array([positions[j] for j in JOINTS], dtype=float)
    # Local coverage, not just a bounding box: no commands away from samples.
    if any(abs(positions[j] - profile['wrist_center'][i]) > 10 for i, j in enumerate(('wrist_flex', 'wrist_roll'))):
        return None
    if min(np.linalg.norm(x - np.array([s['positions'][j] for j in JOINTS])) for s in profile['samples']) > 15:
        return None
    points = np.array([[s['positions'][j] for j in JOINTS] for s in profile['samples']])
    if not _inside_hull(points, x):
        return None
    row = np.r_[1.0, (x - profile['center']) / profile['scale']]
    values = row @ np.array(profile['coefficients'])
    return {j: float(np.clip(values[i], -2, 2)) for i, j in enumerate(JOINTS)}


def save(profile):
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    path = _path(profile['port'], profile['config_file'])
    tmp = path.with_suffix('.tmp')
    with open(tmp, 'w') as f:
        json.dump(profile, f, allow_nan=False)
        f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path)


def load(port, config):
    path = _path(port, config)
    return json.loads(path.read_text()) if path.exists() else None
