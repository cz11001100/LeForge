import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from leforge import ms6mt_feedback as f


def make_robot():
    robot = Mock()
    robot.positions.return_value = {f'j{i}.pos': float(i) for i in range(1, 7)}
    robot.info = {'ip': 'test', 'sdk': 'test', 'firmware': 'test', 'power': 1, 'home': 1, 'moving': 0, 'drag': 0, 'recording': 0}
    robot.arm.get_joint_torque.return_value = [1., 2., 3., 4., 5., 6.]
    robot.arm.get_joint_current.return_value = [.1, .2, .3, .4, .5, .6]
    robot.arm.get_state.return_value = [1, 1, 0, 0, 0]
    robot.arm.get_payload.return_value = [0.] * 10
    robot.arm.get_mount_pos.return_value = [0.] * 6
    robot.controller.get_status.return_value = [0, 0, 0, 1, 0, 2]
    robot.controller.check_error.return_value = []
    return robot


def test_sampling_is_sequential_and_read_only():
    robot = make_robot()
    s = f.sample(robot)
    assert s['position_deg']['values'] == [1., 2., 3., 4., 5., 6.]
    assert s['torque_nm']['values'] == [1., 2., 3., 4., 5., 6.]
    assert s['current_a']['values'] == [.1, .2, .3, .4, .5, .6]
    assert s['position_deg']['ended'] <= s['torque_nm']['started'] <= s['current_a']['started']
    assert s['state_before'] == s['state_after']
    robot.send_action.assert_not_called()
    robot.arm.set_free_drive_mode.assert_not_called()
    robot.controller.login.assert_not_called()
    robot.arm.set_payload.assert_not_called()


def test_missing_vector_and_motion_excluded():
    robot = make_robot()
    robot.arm.get_joint_torque.side_effect = RuntimeError('unsupported')
    samples = [f.sample(robot, True) for _ in range(6)]
    summary = f.summarize(samples)
    assert summary['stats']['torque_nm'] is None
    assert summary['valid_samples']['torque_nm'] == 0
    assert not summary['eligible_for_comparison']
    robot.arm.get_joint_torque.side_effect = None
    robot.arm.get_state.return_value = [1, 1, 2, 0, 0]
    samples = [f.sample(robot, True) for _ in range(6)]
    assert not f.summarize(samples)['eligible_for_comparison']


def test_ready_state_is_accepted_only_with_stable_pose():
    robot = make_robot()
    robot.info['moving'] = 1
    robot.arm.get_state.return_value = [1, 1, 1, 0, 0]
    samples = [f.sample(robot, True) for _ in range(6)]
    assert f.summarize(samples)['eligible_for_comparison']
    samples[-1]['position_deg']['values'][0] += 1
    assert not f.summarize(samples)['eligible_for_comparison']


def test_compare_only_similar_pose_and_state():
    robot = make_robot()
    s1 = f.summarize([f.sample(robot, True) for _ in range(6)])
    robot.arm.get_joint_torque.return_value = [1.1, 2., 3., 4., 5., 6.]
    s2 = f.summarize([f.sample(robot, True) for _ in range(6)])
    c = f.compare([{'number': 1, 'summary': s1}, {'number': 2, 'summary': s2}])[0]
    assert c['comparable']
    assert c['mean_difference_vs_first']['torque_nm'][0] == pytest.approx(.1)
    robot.positions.return_value['j1.pos'] += 1
    s3 = f.summarize([f.sample(robot, True) for _ in range(6)])
    c = f.compare([{'number': 1, 'summary': s1}, {'number': 2, 'summary': s3}])[0]
    assert not c['comparable']


def test_session_saves_each_segment_without_commands(monkeypatch, tmp_path):
    robot = make_robot()
    panel = Mock(robot=robot)
    monkeypatch.setattr(f, 'Panel', lambda: panel)
    monkeypatch.setattr(f, 'ROOT', tmp_path)
    monkeypatch.setattr(f, 'DURATION', .08)
    monkeypatch.setattr(f, 'INTERVAL', .01)
    monkeypatch.setattr('leforge.utils.config.get_robot_record', lambda name: {'model': 'ms6mt'})
    ws = AsyncMock()
    ws.headers = {'host': 'localhost:8000', 'origin': 'http://localhost:8000'}
    ws.client = SimpleNamespace(host='127.0.0.1')
    ws.receive_json.side_effect = [{'op': 'connect'}, {'op': 'capture'}, {'op': 'capture'}, {'op': 'disconnect'}]
    asyncio.run(f.feedback(ws, 'MS6MT'))
    panel.start.assert_called_once_with({'mode': 'read', 'pgia': False})
    panel.close.assert_called_once()
    assert len(list(tmp_path.glob('*.json'))) == 2
    payload = json.loads(next(tmp_path.glob('*.json')).read_text())
    assert len(payload['samples']) >= 5
    assert payload['metadata']['no_control_authority'] is True
    packets = [c.args[0] for c in ws.send_json.call_args_list]
    assert packets[-1]['comparison'][0]['comparable']
    robot.send_action.assert_not_called()
    robot.arm.set_free_drive_mode.assert_not_called()
    robot.controller.login.assert_not_called()


def test_local_save_permissions_and_source_data(monkeypatch, tmp_path):
    monkeypatch.setattr(f, 'ROOT', tmp_path)
    samples = [f.sample(make_robot(), True) for _ in range(5)]
    path = f.save('test', 1, samples, f.summarize(samples), {'robot': 'test'})
    assert (tmp_path / path.split('/')[-1]).stat().st_mode & 0o777 == 0o600
    assert json.loads((tmp_path / path.split('/')[-1]).read_text())['samples'] == samples


def test_application_exposes_feedback_websocket(monkeypatch):
    from fastapi.testclient import TestClient
    from leforge.server import app
    robot = make_robot()
    panel = Mock(robot=robot)
    monkeypatch.setattr(f, 'Panel', lambda: panel)
    monkeypatch.setattr(f, '_LOCAL', {'testclient', 'testserver'})
    monkeypatch.setattr('leforge.utils.config.get_robot_record', lambda name: {'model': 'ms6mt'})
    with TestClient(app) as client:
        with client.websocket_connect('/ws/ms6mt-feedback/MS6MT', headers={'origin': 'http://testserver'}) as ws:
            ws.send_json({'op': 'connect'})
            assert ws.receive_json()['ready'] is True
            ws.send_json({'op': 'disconnect'})
    panel.start.assert_called_once_with({'mode': 'read', 'pgia': False})
    panel.close.assert_called_once()
    robot.arm.set_free_drive_mode.assert_not_called()


def test_missing_controller_status_prevents_comparison():
    robot = make_robot()
    robot.controller.get_status.side_effect = RuntimeError('unavailable')
    samples = [f.sample(robot, True) for _ in range(6)]
    result = f.summarize(samples)
    assert not result['eligible_for_comparison']
    assert result['controller_status'] is None
    assert samples[0]['controller_status_error'] == 'unavailable'


def test_configuration_read_only_and_change_blocks_comparison():
    robot = make_robot()
    before = f.configuration(robot)
    assert before['values']['payload'] == [0.] * 10
    robot.arm.set_payload.assert_not_called()
    robot.arm.set_mount_pos.assert_not_called()
    summary = f.summarize([f.sample(robot, True) for _ in range(6)])
    summary['configuration_stable'] = True
    summary['configuration_before'] = before
    import copy
    other = copy.deepcopy(summary)
    other['configuration_before']['values']['payload'][0] = 1.
    result = f.compare([{'number': 1, 'summary': summary}, {'number': 2, 'summary': other}])
    assert not result[0]['comparable']
