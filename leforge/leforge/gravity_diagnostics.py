"""STS feedback capture. Register readings are not calibrated joint torque."""
from __future__ import annotations

import csv
import io
import math
from statistics import median
import os
from pathlib import Path
import uuid
import threading
import time
from datetime import datetime, timezone
from typing import Any

JOINTS = ('shoulder_lift', 'elbow_flex', 'wrist_flex')
REGISTERS = ('Present_Speed', 'Present_Current', 'Present_Load', 'Present_Temperature', 'Present_Voltage')
MAX_SECONDS = 180
INTERVAL = 0.1
_MAX_ROWS = 1800
ARCHIVE_DIR = Path.home() / '.config' / 'leforge' / 'diagnostics'
_lock = threading.Lock()
_rows: list[dict[str, Any]] = []
_meta: dict[str, Any] = {}


def begin(port: str, config: str, powered_joint: str | None = None) -> None:
    global _rows, _meta
    with _lock:
        _rows = []
        _meta = {'port': port, 'config_file': config, 'started_utc': datetime.now(timezone.utc).isoformat(),
                 'mode': 'powered_hold' if powered_joint else 'passive', 'powered_joint': powered_joint,
                 'end_reason': None, 'error': None, 'field_errors': {r: 0 for r in REGISTERS}}


def append(row: dict[str, Any], errors: list[str]) -> None:
    with _lock:
        if len(_rows) < _MAX_ROWS:
            _rows.append(row)
        for name in errors:
            _meta['field_errors'][name] += 1


def finish(reason: str, error: str | None = None) -> None:
    with _lock:
        _meta.update(end_reason=reason, error=error)


def repeatability(rows, joint):
    """Screen two supported / reduced-support cycles in raw register units."""
    windows = []
    for start in (0, 5, 10, 15):
        candidates = []
        for tick in range(15, 36):
            left = start + tick / 10
            part = [r for r in rows if left <= r['elapsed_s'] < left + 1.5]
            if len(part) < 13 or any('Present_Load' not in r['values'][joint] for r in part):
                continue
            loads = [r['values'][joint]['Present_Load'] for r in part]
            angles = [r['values'][joint]['position_deg'] for r in part]
            drift = max(max(v) - min(v) for m in JOINTS
                        if (v := [r['values'][m]['position_deg'] for r in part]))
            spread = max(loads) - min(loads)
            if drift > 0.3 or spread > 4:
                continue
            score = (spread, drift, -left)
            candidates.append((score, {'start': left, 'end': left + 1.5, 'load': median(loads),
                                       'angle': round(median(angles), 2), 'spread': spread}))
        if not candidates:
            return {'verdict': f'第 {start // 5 + 1} 段缺少稳定的 1.5 秒，请复测'}
        windows.append(min(candidates, key=lambda item: item[0])[1])
    a, b, c, d = [w['load'] for w in windows]
    first, second = b - a, d - c
    tolerance = max(2, 0.25 * max(abs(first), abs(second)))
    if any(max(vals) - min(vals) > 1.5 for m in JOINTS
           if (vals := [r['values'][m]['position_deg'] for r in rows])):
        verdict = '姿态变化过大，请加强支撑后复测'
    elif max(w['spread'] for w in windows) > tolerance:
        verdict = '分段内负载波动较大，请复测'
    elif min(abs(first), abs(second)) < 4 or first * second <= 0:
        verdict = '两次变化太小或方向不一致'
    elif abs(first - second) > tolerance or abs(a - c) > tolerance or abs(b - d) > tolerance:
        verdict = '两次负载变化或基线不一致'
    else:
        verdict = '初步重复，需跨姿态复核'
    return {'passed': verdict.startswith('初步重复'), 'windows': windows, 'changes': [first, second], 'verdict': verdict}


def snapshot() -> dict[str, Any]:
    with _lock:
        rows = list(_rows)
        meta = dict(_meta)
        meta['field_errors'] = dict(_meta.get('field_errors', {}))
    result = {'supported': True, 'latest': rows[-1]['values'] if rows else {}, 'count': len(rows), 'duration_s': round(rows[-1]['elapsed_s'], 2) if rows else 0,
              'meta': meta, 'joints': {}}
    for motor in JOINTS:
        entry: dict[str, Any] = {}
        for field in ('position_deg', 'Present_Speed', 'Present_Current', 'Present_Load', 'Present_Temperature', 'Present_Voltage'):
            data = [r['values'][motor].get(field) for r in rows]
            values = [v for v in data if isinstance(v, (int, float)) and math.isfinite(v)]
            entry[field] = {'count': len(values), 'min': min(values) if values else None,
                            'max': max(values) if values else None}
        result['joints'][motor] = entry
    if meta.get('powered_joint') and meta.get('end_reason') == 'time_limit':
        result['repeatability'] = repeatability(rows, meta['powered_joint'])
    return result


def export_csv() -> str:
    with _lock:
        rows = list(_rows)
        meta = dict(_meta)
    out = io.StringIO(newline='')
    writer = csv.writer(out)
    fields = ['elapsed_s', 'position_read_ms', 'joint', 'position_deg', 'powered_joint', 'hold_reference_deg']
    for reg in REGISTERS:
        fields.extend([reg + '_raw', reg + '_read_ms'])
    fields += ['started_utc', 'port', 'config_file', 'note']
    writer.writerow(fields)
    for row in rows:
        for motor in JOINTS:
            values = row['values'][motor]
            data = [row['elapsed_s'], row['position_read_ms'], motor, values.get('position_deg'), meta.get('powered_joint') or '', row.get('hold_reference_deg', '')]
            for reg in REGISTERS:
                data.extend([values.get(reg), row['read_ms'].get(reg)])
            writer.writerow(data + [meta.get('started_utc'), meta.get('port'), meta.get('config_file'),
                                    ('powered_single_joint_hold' if meta.get('powered_joint') else 'passive_torque_disabled') + '_raw_feedback_not_joint_torque'])
    return out.getvalue()



def archive() -> str | None:
    """Preserve completed captures independently of the in-memory next session."""
    with _lock:
        if not _rows:
            return None
        started = _meta.get('started_utc', '')
        kind = _meta.get('mode', 'diagnostic')
    safe_time = ''.join(c for c in started if c.isdigit())[:14]
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    target = ARCHIVE_DIR / f"{safe_time}-{kind}-{uuid.uuid4().hex[:8]}.csv"
    with open(target, 'x', encoding='utf-8', newline='') as handle:
        os.chmod(target, 0o600)
        handle.write(export_csv())
        handle.flush()
        os.fsync(handle.fileno())
    with _lock:
        _meta['archive_path'] = str(target)
    return str(target)


def run(bus: Any, stop: threading.Event, port: str, config: str, powered_joint: str | None = None, reference_deg: float | None = None) -> None:
    """Record passive feedback or a previously enabled single-joint hold."""
    start = time.monotonic()
    next_tick = start
    try:
        while not stop.is_set():
            if time.monotonic() - start >= (20 if powered_joint else MAX_SECONDS):
                finish('time_limit')
                return
            # A repeated check prevents knowingly continuing after external torque enable.
            enabled = bus.sync_read('Torque_Enable', list(bus.motors), normalize=False, num_retry=1)
            expected = {m: int(m == powered_joint) for m in bus.motors}
            if set(enabled) != set(bus.motors) or any(int(enabled[m]) != expected[m] for m in expected):
                raise RuntimeError('舵机力矩状态异常或状态不完整，诊断已停止')
            pos = bus.sync_read('Present_Position', JOINTS, normalize=True, num_retry=1)
            if powered_joint and (reference_deg is None or abs(float(pos[powered_joint]) - reference_deg) > 2.0):
                raise RuntimeError('保持关节偏离初始角度超过 2°，诊断已停止')
            position_time = time.monotonic()
            row = {'elapsed_s': round(position_time - start, 4), 'position_read_ms': 0.0, 'hold_reference_deg': reference_deg if powered_joint else '',
                   'values': {j: {'position_deg': float(pos[j])} for j in JOINTS}, 'read_ms': {}}
            failures = []
            for register in REGISTERS:
                try:
                    reading = bus.sync_read(register, JOINTS, normalize=False, num_retry=0)
                    stamp = time.monotonic()
                    if set(reading) != set(JOINTS):
                        raise ValueError('incomplete register reading')
                    for j in JOINTS:
                        row['values'][j][register] = int(reading[j])
                    row['read_ms'][register] = round((stamp - position_time) * 1000, 2)
                except Exception:  # missing data is exported as blank, never as zero
                    failures.append(register)
            if powered_joint:
                temperature = row['values'][powered_joint].get('Present_Temperature')
                if temperature is None:
                    raise RuntimeError('温度读取失败，通电诊断已停止')
                if temperature >= 50:
                    raise RuntimeError('舵机温度达到 50°C，诊断已停止')
            append(row, failures)
            next_tick += INTERVAL
            remaining = next_tick - time.monotonic()
            if remaining > 0:
                stop.wait(remaining)
            else:
                next_tick = time.monotonic()
        finish('stopped')
    except Exception as exc:
        finish('error', str(exc))
        raise
