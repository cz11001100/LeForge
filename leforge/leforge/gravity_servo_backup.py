"""Crash-recoverable backup for temporary STS3215 position P changes."""
from __future__ import annotations

import json
import os
from pathlib import Path

BACKUP = Path.home() / '.config' / 'leforge' / 'gravity_servo_backup.json'


def pending():
    if not BACKUP.exists():
        return None
    data = json.loads(BACKUP.read_text())
    if data.get('version') != 1 or not isinstance(data.get('values'), dict) or not data['values']:
        raise RuntimeError('舵机备份文件无效，请勿运行补偿，需人工检查备份文件')
    return data


def save_backup(port, config_file, values):
    if BACKUP.exists():
        raise RuntimeError('存在未恢复的舵机参数备份')
    BACKUP.parent.mkdir(parents=True, exist_ok=True)
    data = {'version': 1, 'port': port, 'config_file': config_file, 'values': values}
    tmp = BACKUP.with_suffix('.tmp')
    with open(tmp, 'w', encoding='utf-8') as f:
        os.chmod(tmp, 0o600)
        json.dump(data, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, BACKUP)
    fd = os.open(BACKUP.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def restore(bus, port, config_file):
    data = pending()
    if not data:
        return False
    if data['port'] != port or data['config_file'] != config_file:
        raise RuntimeError('存在其他串口或标定配置的待恢复备份；请连接原机械臂并选择原配置')
    values = data['values']
    if not set(values).issubset({'shoulder_lift', 'elbow_flex', 'wrist_flex'}) or any(type(v) is not int or not 0 <= v <= 255 for v in values.values()):
        raise RuntimeError('舵机备份内容无效，需人工检查')
    bus.disable_torque(list(values))
    for motor, value in values.items():
        bus.write('P_Coefficient', motor, value, normalize=False, num_retry=2)
        if bus.read('P_Coefficient', motor, normalize=False, num_retry=2) != value:
            raise RuntimeError(f'{motor} P 系数恢复读回不一致，备份已保留')
    BACKUP.unlink()
    fd = os.open(BACKUP.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    return True
