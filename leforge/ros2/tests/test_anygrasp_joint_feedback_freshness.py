"""Verify read failures cannot publish stale joint data as fresh feedback."""
import sys
import threading
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

pytest.importorskip('rclpy')
from builtin_interfaces.msg import Time  # noqa: E402
from diagnostic_msgs.msg import DiagnosticStatus  # noqa: E402

PACKAGE = Path(__file__).resolve().parents[1]
SDK = PACKAGE / 'src' / 'ms6mt_robot_sdk'
if not (SDK / 'ms6mt_robot_sdk' / 'driver_node.py').is_file():
    pytest.skip('SDK source not installed', allow_module_level=True)
sys.path.insert(0, str(SDK))
from ms6mt_robot_sdk.driver_node import MS6MTRealDriver  # noqa: E402


def runtime(side, velocity_reader):
    return NS(side=side, connected=True, robot=NS(get_joint_velocities=velocity_reader),
              robot_id=1, joints=[7.] * 6, velocities=[5.] * 6, last_error='',
              last_force_error='', read_failures=0, powered=True, emi_active=False,
              force_mode_active=False, jog_active=False)


def make_driver(position_reader, velocity_reader=lambda: [0.1] * 6):
    joint_messages, diagnostics = [], []
    left = runtime('left', velocity_reader)
    right = runtime('right', velocity_reader)
    driver = NS(_runtimes={'left': left, 'right': right}, JOINT_COUNT=6,
                READ_FAILURES_TO_DISCONNECT=3,
                _state_tick=0, _velocity_every=6, _goal_locks={},
                motion_enabled=False,
                _current_positions=position_reader,
                _joint_names=lambda side: [f'{side}_J{i}_Joint' for i in range(1, 7)],
                _joint_pub=NS(publish=joint_messages.append),
                _diagnostics_pub=NS(publish=diagnostics.append),
                get_clock=lambda: NS(now=lambda: NS(to_msg=lambda: Time(sec=42))))
    return driver, joint_messages, diagnostics


def test_failed_arm_position_not_republished_as_fresh():
    def read(runtime):
        if runtime.side == 'right':
            raise RuntimeError('controller timeout')
        return [0.2] * 6

    driver, msgs, diagnostics = make_driver(read)
    MS6MTRealDriver._publish_state(driver)
    assert msgs[0].name == [f'left_J{i}_Joint' for i in range(1, 7)]
    assert list(msgs[0].position) == [0.2] * 6
    assert driver._runtimes['right'].read_failures == 1
    right_status = next(s for s in diagnostics[0].status if s.name == 'ms6mt/right')
    assert right_status.level == DiagnosticStatus.WARN
    assert 'stale position withheld' in right_status.message


def test_failed_velocity_is_not_presented_as_fresh():
    def fail_velocity():
        raise RuntimeError('velocity timeout')
    driver, msgs, _ = make_driver(lambda runtime: [0.2] * 6, fail_velocity)
    MS6MTRealDriver._publish_state(driver)
    assert len(msgs[0].name) == 12
    assert list(msgs[0].velocity) == []


def test_autoreconnect_disabled_when_connection_not_requested():
    driver = NS(_connection_requested=False, _shutdown_requested=False, _lock=threading.RLock(),
                _runtimes={'right': NS(connected=False, reconnect_after=0)},
                _reconnect_side=lambda side: pytest.fail('unexpected connection'))
    MS6MTRealDriver._auto_reconnect(driver)
