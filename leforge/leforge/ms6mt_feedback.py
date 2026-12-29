"""Read-only, sequential MS6MT feedback capture; never commands motion or modes."""
from __future__ import annotations

import asyncio
import json
import math
import os
import secrets
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from .ms6mt_panel import Panel, _LOCAL, friendly, router

ROOT = Path.home() / '.config' / 'leforge' / 'ms6mt_feedback'
DURATION = 8.0
INTERVAL = .2
MAX_SEGMENTS = 3


def _vector(call):
    start = time.monotonic()
    try:
        values = list(call())
        if len(values) != 6 or any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) for x in values):
            raise ValueError('反馈不是六个有限数值')
        return {'values': [float(x) for x in values], 'started': start, 'ended': time.monotonic(), 'error': None}
    except Exception as exc:
        return {'values': None, 'started': start, 'ended': time.monotonic(), 'error': friendly(exc)}


def sample(robot, include_controller_status=False):
    """Read sequentially; timestamps expose skew. No sensor calibration implied."""
    started = time.monotonic()
    def read_positions():
        values = robot.positions()
        return [values[f'j{i}.pos'] for i in range(1, 7)]
    positions = _vector(read_positions)
    state = {k: robot.info.get(k) for k in ('power', 'home', 'moving', 'drag', 'recording')}
    torque = _vector(lambda: robot.arm.get_joint_torque(-1, timeout=600))
    current = _vector(lambda: robot.arm.get_joint_current(-1, timeout=600))
    try:
        raw_state_after = list(robot.arm.get_state(timeout=600))
        if len(raw_state_after) < 5 or any(type(x) is not int for x in raw_state_after[:5]):
            raise ValueError('机器人状态字段不完整')
        state_after = dict(zip(('power', 'home', 'moving', 'drag', 'recording'), raw_state_after[:5], strict=True))
        state_error = None
    except Exception as exc:
        state_after, state_error = None, friendly(exc)
    safety = alarms = safety_error = alarms_error = None
    if include_controller_status:
        try:
            safety = list(robot.controller.get_status(timeout=600))
            if len(safety) < 6 or any(type(v) is not int for v in safety):
                raise ValueError('控制柜状态字段不完整')
        except Exception as exc:
            safety_error = friendly(exc)
        try:
            alarms = robot.controller.check_error(timeout=600)
            if not isinstance(alarms, list) or any(not isinstance(v, (str, int)) or isinstance(v, bool) for v in alarms):
                raise ValueError('报警字段无效')
        except Exception as exc:
            alarms, alarms_error = None, friendly(exc)
    return {'started': started, 'ended': time.monotonic(), 'host_unix_s': time.time(),
            'position_deg': positions, 'torque_nm': torque, 'current_a': current,
            'state_before': state, 'state_after': state_after, 'state_error': state_error,
            'controller_status': safety, 'controller_status_error': safety_error,
            'alarms': alarms, 'alarms_error': alarms_error}


def configuration(robot):
    """Record raw controller settings, never guess units, frames or write values."""
    result = {'values': {}, 'errors': {}, 'host_unix_s': time.time()}
    for key, method, length in (('payload', 'get_payload', 10), ('mount_pose', 'get_mount_pos', 6)):
        try:
            values = list(getattr(robot.arm, method)(timeout=600))
            if len(values) != length or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in values):
                raise ValueError('参数数量或数值无效')
            result['values'][key] = [float(v) for v in values]
        except Exception as exc:
            result['values'][key] = None
            result['errors'][key] = friendly(exc)
    return result


def _stats(samples, key):
    rows = [s[key]['values'] for s in samples if s[key]['values'] is not None]
    if not rows:
        return None
    return [{'mean': statistics.fmean(col), 'std': statistics.pstdev(col),
             'min': min(col), 'max': max(col), 'range': max(col)-min(col)}
            for col in zip(*rows, strict=True)]


def summarize(samples):
    stats = {k: _stats(samples, k) for k in ('position_deg', 'torque_nm', 'current_a')}
    validity = {k: sum(s[k]['values'] is not None for s in samples) for k in stats}
    state_keys = ('power', 'home', 'moving', 'drag', 'recording')
    states = [s['state_before'] for s in samples] + [s['state_after'] for s in samples if s['state_after'] is not None]
    uniform = bool(samples) and len(states) == len(samples)*2 and all(all(type(st.get(k)) is int for k in state_keys) for st in states) and all(st == states[0] for st in states)
    stationary = uniform and states[0]['moving'] in (0, 1)
    pose_span = max((row['range'] for row in stats['position_deg']), default=float('inf')) if stats['position_deg'] else float('inf')
    controller_states = [s['controller_status'] for s in samples]
    alarms = [s['alarms'] for s in samples]
    controller_stable = bool(samples) and all(v is not None and v == controller_states[0] for v in controller_states)
    alarms_stable = bool(samples) and all(v is not None and v == alarms[0] for v in alarms)
    comparable = (len(samples) >= 5 and stationary and controller_stable and alarms_stable and all(v == len(samples) for v in validity.values()) and pose_span <= .1)
    elapsed = samples[-1]['ended']-samples[0]['started'] if samples else 0
    errors = {k: list(dict.fromkeys(s[k]['error'] for s in samples if s[k]['error']))[:3] for k in stats}
    return {'samples': len(samples), 'elapsed_s': elapsed, 'valid_samples': validity, 'field_errors': errors,
            'stable_state': uniform, 'stationary_reported': stationary, 'controller_stable': controller_stable,
            'alarms_stable': alarms_stable, 'controller_status': controller_states[0] if controller_stable else None,
            'alarms': alarms[0] if alarms_stable else None,
            'pose_span_deg': None if not math.isfinite(pose_span) else pose_span,
            'reference_state': states[0] if uniform else None,
            'eligible_for_comparison': comparable, 'stats': stats,
            'criteria': '仅为数据筛选：至少5帧、两次状态均为停止或准备运动且一致、控制柜状态与报警完整且一致、三项反馈完整、六轴角度波动不超过0.1°；不代表测量精度或安全判定。'}


def compare(segments):
    if len(segments) < 2:
        return None
    reference = segments[0]['summary']
    out = []
    for seg in segments[1:]:
        s = seg['summary']
        if not reference['eligible_for_comparison'] or not s['eligible_for_comparison']:
            out.append({'segment': seg['number'], 'comparable': False, 'reason': '存在缺失或姿态、状态未满足静止筛选条件'})
            continue
        if ('configuration_before' in reference or 'configuration_before' in s) and (not reference.get('configuration_stable') or not s.get('configuration_stable') or reference['configuration_before']['values'] != s['configuration_before']['values']):
            out.append({'segment': seg['number'], 'comparable': False, 'reason': '安装姿态或当前负载配置不可读取或发生变化'})
            continue
        angle_difference = max(abs(x['mean']-y['mean']) for x,y in zip(reference['stats']['position_deg'],s['stats']['position_deg'],strict=True))
        if angle_difference > .1 or reference['reference_state'] != s['reference_state'] or reference['controller_status'] != s['controller_status'] or reference['alarms'] != s['alarms']:
            out.append({'segment': seg['number'], 'comparable': False, 'reason': '两段平均角度差超过0.1°，或控制柜状态不同'})
            continue
        changes = {k: [b['mean']-a['mean'] for a,b in zip(reference['stats'][k], s['stats'][k], strict=True)] for k in ('position_deg','torque_nm','current_a')}
        out.append({'segment': seg['number'], 'comparable': True, 'mean_difference_vs_first': changes})
    return out


def save(session, number, samples, summary, metadata, config_before=None, config_after=None):
    ROOT.mkdir(parents=True, exist_ok=True)
    name = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ')}_{session}_{number}.json"
    path = ROOT / name
    payload = {'version': 1, 'session': session, 'segment': number, 'metadata': metadata,
               'created_utc': datetime.now(timezone.utc).isoformat(), 'summary': summary, 'samples': samples,
               'configuration_before': config_before, 'configuration_after': config_after,
               'note': '顺序读取而非同步采样；力矩、电流是SDK报告值，不能视为已校准的真实关节力矩。'}
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False, allow_nan=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return str(path)


@router.websocket('/ws/ms6mt-feedback/{name}')
async def feedback(ws: WebSocket, name: str):
    from .utils.config import get_robot_record, is_valid_robot_name
    host = ws.headers.get('host', '')
    if not ws.client or ws.client.host not in _LOCAL or host.split(':')[0] not in _LOCAL or ws.headers.get('origin') != 'http://' + host:
        await ws.close(code=1008)
        return
    await ws.accept()
    panel = Panel()
    segments = []
    session = secrets.token_hex(6)
    try:
        record = get_robot_record(name) if is_valid_robot_name(name) else None
        if not record or record.get('model') != 'ms6mt':
            raise ValueError('请选择已保存的 MS6MT。')
        first = await asyncio.wait_for(ws.receive_json(), 8)
        if first != {'op': 'connect'}:
            raise ValueError('只能以只读方式连接。')
        await run_in_threadpool(panel.start, {'mode': 'read', 'pgia': False})
        metadata = {'robot': name, 'ip': panel.robot.info.get('ip'), 'sdk': panel.robot.info.get('sdk'),
                    'firmware': panel.robot.info.get('firmware'), 'no_control_authority': True,
                    'no_gripper': True, 'capture_duration_target_s': DURATION}
        await ws.send_json({'ready': True, 'metadata': metadata, 'session': session})
        while True:
            cmd = await asyncio.wait_for(ws.receive_json(), 180)
            if cmd == {'op': 'disconnect'}:
                break
            if cmd != {'op': 'capture'} or len(segments) >= MAX_SEGMENTS:
                raise ValueError('仅允许采集不超过三段。')
            before = await run_in_threadpool(configuration, panel.robot)
            rows = []
            start = time.monotonic()
            while time.monotonic() - start < DURATION:
                frame = await run_in_threadpool(sample, panel.robot, True)
                rows.append(frame)
                await asyncio.wait_for(ws.send_json({'progress': {'segment': len(segments)+1, 'count': len(rows),
                                                                  'elapsed_s': time.monotonic()-start,
                                                                  'state': frame['state_after'],
                                                                  'error': frame['position_deg']['error']}}), 3)
                if frame['position_deg']['values'] is None:
                    break
                await asyncio.sleep(INTERVAL)
            after = await run_in_threadpool(configuration, panel.robot)
            summary = summarize(rows)
            config_complete = all(before['values'].get(k) is not None for k in ('payload', 'mount_pose'))
            config_stable = config_complete and before['values'] == after['values']
            summary['configuration_stable'] = config_stable
            summary['configuration_before'] = before
            summary['configuration_after'] = after
            if not config_stable:
                summary['eligible_for_comparison'] = False
            number = len(segments)+1
            path = await run_in_threadpool(save, session, number, rows, summary, metadata, before, after)
            segments.append({'number': number, 'summary': summary, 'path': path})
            await ws.send_json({'segment': segments[-1], 'comparison': compare(segments)})
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        try:
            await ws.send_json({'error': friendly(exc)})
        except (RuntimeError, WebSocketDisconnect):
            pass
    finally:
        try:
            await run_in_threadpool(panel.close)
        except Exception:
            try:
                await ws.send_json({'error': '连接释放失败，请核对控制柜状态。'})
            except (RuntimeError, WebSocketDisconnect):
                pass
        try:
            await ws.close()
        except (RuntimeError, WebSocketDisconnect):
            pass
