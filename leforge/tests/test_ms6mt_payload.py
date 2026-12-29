import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import numpy as np
import pytest

from leforge import ms6mt_payload as p


def poses(seed=0, n=8):
    rng = np.random.default_rng(seed)
    return rng.uniform([-120, -60, -60, -120, -90, -90], [120, 60, 60, 120, 90, 90], size=(n, 6))


def samples(mass=1.35, com=(0.02, -0.01, 0.11), noise=0.0, seed=0, n=8, bias=None):
    rng = np.random.default_rng(seed + 1)
    rows = []
    for q in poses(seed, n):
        tau = p.bare_gravity(np.radians(q)) + p.payload_torque(q, mass, com)
        if noise:
            tau = tau + rng.normal(0, noise, 6)
        if bias is not None:
            tau = tau + bias
        rows.append({'q_deg': q.tolist(), 'torque_nm': tau.tolist()})
    return rows


def make_robot(pose_deg=(1., 2., 3., 4., 5., 6.), torque=(1., 2., 3., 4., 5., 6.)):
    robot = Mock()
    robot.positions.return_value = {f'j{i}.pos': float(v) for i, v in enumerate(pose_deg, 1)}
    robot.info = {'ip': 'test', 'sdk': 'test', 'firmware': 'test',
                  'power': 1, 'home': 1, 'moving': 0, 'drag': 0, 'recording': 0}
    robot.arm.get_joint_torque.return_value = list(torque)
    robot.arm.get_joint_current.return_value = [.1] * 6
    robot.arm.get_state.return_value = [1, 1, 0, 0, 0]
    robot.arm.get_payload.return_value = [0., 0., 0., 0., 0., 0., 0., 0., 0., 0.]
    return robot


def test_model_gravity_and_regressor():
    home = [0., 0., 0., 0., 0., 0.]
    bare = p.bare_gravity(np.radians(home))
    assert bare.shape == (6,)
    assert bare[0] == pytest.approx(0.)  # J1 axis is vertical; gravity has no moment about it
    assert abs(bare[1]) > 10 and abs(bare[2]) > 5
    regressor = p.payload_regressor(np.radians(home))
    assert regressor.shape == (6, 4)
    assert regressor[0] == pytest.approx(np.zeros(4), abs=1e-9)
    predicted = p.payload_torque(home, 1.35, (0.02, -0.01, 0.11))
    assert predicted == pytest.approx(regressor @ np.r_[1.35, 1.35 * np.array([0.02, -0.01, 0.11])])
    with pytest.raises(ValueError):
        p.payload_torque([0] * 5, 1., [0, 0, 0])
    with pytest.raises(ValueError):
        p.payload_torque(home, 1., [0, 0])


def test_fit_recovers_known_payload_with_noise():
    report = p.fit_payload(samples(noise=0.02))
    assert report['accepted'] is True
    assert report['issues'] == []
    assert report['warnings'] == []
    assert report['poses'] == 8
    assert report['mass_kg'] == pytest.approx(1.35, abs=0.01)
    assert report['com_m'] == pytest.approx([0.02, -0.01, 0.11], abs=0.005)
    assert report['com_mm'] == pytest.approx(np.array(report['com_m']) * 1000)
    assert report['rms_nm'] < 0.1
    assert report['fit_ratio'] > 0.99
    assert report['mass_std_kg'] < 0.01
    assert len(report['com_std_m']) == 3
    assert len(report['bias_nm']) == 6 and len(report['joint_weights']) == 6
    assert 'J6_Link' in report['frame']
    assert len(report['samples']) == 8
    assert report['gripper_sanity']['consistent'] is True


def test_fit_requires_enough_poses():
    with pytest.raises(ValueError):
        p.fit_payload(samples(n=4))
    with pytest.raises(ValueError):
        p.fit_payload([{'q_deg': [0] * 6, 'torque_nm': [float('nan')] * 6}] * 5)


def test_fit_rejects_degenerate_poses():
    one = samples()[0]
    report = p.fit_payload([one] * 5)
    assert report['accepted'] is False
    assert 'pose_spread' in report['issues']


def test_fit_rejects_negative_mass():
    rows = []
    for row in samples():
        q = row['q_deg']
        tau = p.bare_gravity(np.radians(q)) - p.payload_torque(q, 1.35, (0.02, -0.01, 0.11))
        rows.append({'q_deg': q, 'torque_nm': tau.tolist()})
    report = p.fit_payload(rows)
    assert report['accepted'] is False
    assert report['mass_kg'] < 0
    assert 'mass_nonpositive' in report['issues']


def test_fit_rejects_large_residual():
    report = p.fit_payload(samples(noise=5.0))
    assert report['accepted'] is False
    assert 'residual' in report['issues']


def test_fit_absorbs_constant_joint_bias():
    bias = np.array([0., 3., 0., 0., 0., 0.])
    report = p.fit_payload(samples(bias=bias))
    assert report['accepted'] is True
    assert report['mass_kg'] == pytest.approx(1.35, abs=0.01)
    assert report['com_m'] == pytest.approx([0.02, -0.01, 0.11], abs=0.005)
    assert report['bias_nm'][1] == pytest.approx(3.0, abs=0.02)
    assert all(abs(v) < 0.02 for i, v in enumerate(report['bias_nm']) if i != 1)
    assert report['bias_std_nm'][1] >= 0


def test_fit_detects_single_joint_bias_without_bias_model():
    bias = np.array([0., 3., 0., 0., 0., 0.])
    report = p.fit_payload(samples(bias=bias), fit_bias=False)
    assert report['accepted'] is False
    assert 'mass_shift' in report['issues']
    assert report['worst_omitted_joint'] == 2
    assert report['mass_shift_kg'] > report['mass_shift_limit_kg']


def test_fit_relative_to_previous_payload():
    previous = {'mass_kg': 1.09, 'com_m': [0.0632, 0.0, 0.00757]}
    report = p.fit_payload(samples(), previous_payload=previous)
    assert report['accepted'] is True
    assert report['mass_kg'] == pytest.approx(1.35, abs=1e-6)
    assert report['com_m'] == pytest.approx([0.02, -0.01, 0.11], abs=1e-6)
    assert report['previous_payload']['mass_kg'] == pytest.approx(1.09)
    assert report['delta_payload']['mass_kg'] == pytest.approx(0.26, abs=1e-6)
    assert any('增量' in w for w in report['warnings'])
    zero = p.fit_payload(samples())
    assert zero['mass_kg'] == pytest.approx(report['mass_kg'])
    with pytest.raises(ValueError):
        p.fit_payload(samples(), previous_payload={'mass_kg': -1., 'com_m': [0, 0, 0]})


def test_fit_gripper_reference_sanity():
    reference = p.GRIPPER_REFERENCE
    good = p.fit_payload(samples(mass=reference['mass_kg'], com=tuple(reference['com_m'])))
    assert good['gripper_sanity']['consistent'] is True
    assert good['gripper_sanity']['mass_ratio'] == pytest.approx(1.0, abs=1e-6)
    small = p.fit_payload(samples(mass=0.3, com=(0.06, 0.0, 0.01)))
    assert small['gripper_sanity']['consistent'] is False
    assert any('PGIA' in w for w in small['warnings'])
    heavy = p.fit_payload(samples(mass=3.29, com=(0.016, 0.048, 0.099)))
    assert heavy['gripper_sanity']['consistent'] is False


def test_fit_current_check_cross_validates_torque_direction():
    rows = samples()
    for row in rows:
        row['current_a'] = (np.asarray(row['torque_nm']) / 50.0).tolist()
    report = p.fit_payload(rows)
    check = report['current_check']
    assert check is not None
    assert check['pooled_correlation'] == pytest.approx(1.0, abs=1e-6)
    assert check['joint_slope_nm_per_a'][1] == pytest.approx(50.0, abs=1e-6)
    assert not any('电流' in w for w in report['warnings'])
    flipped = [dict(row, current_a=[-v for v in row['current_a']]) for row in rows]
    report = p.fit_payload(flipped)
    assert report['current_check']['pooled_correlation'] == pytest.approx(-1.0, abs=1e-6)
    assert any('电流方向' in w for w in report['warnings'])


def test_fit_reports_paired_and_unpaired_poses():
    rows = samples()
    for i, row in enumerate(rows):
        row['paired'] = i < 6
    report = p.fit_payload(rows)
    assert report['paired_poses'] == 6
    assert report['unpaired_poses'] == 2
    assert any('双侧逼近' in w for w in report['warnings'])
    for row in rows:
        row['paired'] = True
    assert not any('双侧逼近' in w for w in p.fit_payload(rows)['warnings'])


def test_fit_weights_noisy_joint_lower():
    rng = np.random.default_rng(7)
    rows = samples(noise=0.01)
    for row in rows:
        noise = rng.normal(0, 0.8, 6)
        noise[1] = rng.normal(0, 2.5)
        row['torque_nm'] = (np.asarray(row['torque_nm']) + noise).tolist()
    report = p.fit_payload(rows)
    weights = report['joint_weights']
    assert weights[1] < weights[2] and weights[1] < weights[3]
    assert all(w > 0 for w in weights)


def test_capture_pose_is_read_only_and_checks_stillness():
    robot = make_robot(pose_deg=(1., 2., 3., 4., 5., 6.), torque=(1., 2., 3., 4., 5., 6.))
    pose = p.capture_pose(robot, duration=0, interval=0)
    assert pose['q_deg'] == [1., 2., 3., 4., 5., 6.]
    assert pose['torque_nm'] == [1., 2., 3., 4., 5., 6.]
    assert pose['current_a'] == [.1] * 6
    assert pose['frames'] == 1
    robot.send_action.assert_not_called()
    robot.arm.set_free_drive_mode.assert_not_called()
    robot.arm.set_payload.assert_not_called()
    robot.controller.login.assert_not_called()

    robot.info['moving'] = 1
    robot.arm.get_state.return_value = [1, 1, 1, 0, 0]
    assert p.capture_pose(robot, duration=0, interval=0)['q_deg'] == [1., 2., 3., 4., 5., 6.]

    robot.arm.get_state.return_value = [1, 1, 2, 0, 0]
    with pytest.raises(ValueError):
        p.capture_pose(robot, duration=0, interval=0)

    moving = make_robot()
    calls = {'n': 0}

    def positions():
        calls['n'] += 1
        shift = 0. if calls['n'] == 1 else 2.
        return {f'j{i}.pos': float(i) + shift for i in range(1, 7)}

    moving.positions.side_effect = positions
    with pytest.raises(ValueError):
        p.capture_pose(moving, duration=0.05, interval=0)


def test_combine_pair_averages_and_checks_pose():
    first = {'q_deg': [10., 20., 30., 40., 50., 60.], 'torque_nm': [1., 2., 3., 4., 5., 6.],
             'current_a': [.1, .2, .3, .4, .5, .6], 'torque_std_nm': [0.] * 6,
             'pose_span_deg': 0.01, 'frames': 2, 'state': {'power': 1}}
    second = {'q_deg': [10.1, 19.9, 30., 40., 50., 60.], 'torque_nm': [3., 4., 5., 6., 7., 8.],
              'current_a': [.3, .4, .5, .6, .7, .8], 'torque_std_nm': [0.] * 6,
              'pose_span_deg': 0.02, 'frames': 2, 'state': {'power': 1}}
    combined = p.combine_pair(first, second)
    assert combined['torque_nm'] == pytest.approx([2., 3., 4., 5., 6., 7.])
    assert combined['q_deg'] == pytest.approx([10.05, 19.95, 30., 40., 50., 60.])
    assert combined['current_a'] == pytest.approx([.2, .3, .4, .5, .6, .7])
    assert combined['paired'] is True and combined['sides'] == 2
    assert combined['pair_span_deg'] == pytest.approx(0.1)
    far = dict(second, q_deg=[12., 20., 30., 40., 50., 60.])
    with pytest.raises(ValueError):
        p.combine_pair(first, far)


def test_suggest_poses_is_d_optimal_and_bounded():
    rows = samples(n=5)
    result = p.suggest_poses(rows, count=2, candidates=120, seed=1)
    assert result['current_condition'] is not None
    assert len(result['suggestions']) == 2
    last = result['suggestions'][-1]['predicted_condition']
    assert last is not None and last < result['current_condition']
    for item in result['suggestions']:
        q = np.asarray(item['q_deg'])
        low = np.array([lo for lo, _ in result['limits_deg']]) + 5.0
        high = np.array([hi for _, hi in result['limits_deg']]) - 5.0
        assert np.all(q >= low - 1e-6) and np.all(q <= high + 1e-6)
    empty = p.suggest_poses([], count=1, candidates=20, seed=0)
    assert len(empty['suggestions']) == 1
    with pytest.raises(ValueError):
        p.suggest_poses(rows, count=0)
    with pytest.raises(ValueError):
        p.suggest_poses(rows, count=1, limits=[(-1, 1)] * 5)


def test_parse_controller_payload_units():
    mm = [1.09, 63.2, 0.0, 7.57, 0.01, 0.01, 0.01, 0., 0., 0.]
    parsed, unit = p.parse_controller_payload(mm)
    assert unit == 'mm'
    assert parsed['mass_kg'] == pytest.approx(1.09)
    assert parsed['com_m'] == pytest.approx([0.0632, 0.0, 0.00757])
    meters = [1.09, 0.0632, 0.0, 0.00757, 0.01, 0.01, 0.01, 0., 0., 0.]
    parsed, unit = p.parse_controller_payload(meters)
    assert unit == 'm' and parsed['com_m'] == pytest.approx([0.0632, 0.0, 0.00757])
    assert p.parse_controller_payload(None) == (None, None)
    with pytest.raises(ValueError):
        p.parse_controller_payload([0.] * 9)


def test_session_captures_fits_saves_without_commands(monkeypatch, tmp_path):
    robot = make_robot()
    panel = Mock(robot=robot)
    monkeypatch.setattr(p, 'Panel', lambda: panel)
    monkeypatch.setattr(p, 'ROOT', tmp_path)
    monkeypatch.setattr(p, 'CAPTURE_SECONDS', 0.)
    monkeypatch.setattr('leforge.utils.config.get_robot_record', lambda name: {'model': 'ms6mt'})
    ws = AsyncMock()
    ws.headers = {'host': 'localhost:8000', 'origin': 'http://localhost:8000'}
    ws.client = SimpleNamespace(host='127.0.0.1')
    ws.receive_json.side_effect = ([{'op': 'connect'}]
                                   + [{'op': 'capture'}] * 5
                                   + [{'op': 'fit'}, {'op': 'save'}, {'op': 'disconnect'}])
    asyncio.run(p.payload_session(ws, 'MS6MT'))
    panel.start.assert_called_once_with({'mode': 'read', 'pgia': False})
    panel.close.assert_called_once()
    packets = [call.args[0] for call in ws.send_json.call_args_list]
    assert packets[0]['ready'] is True
    assert packets[0]['min_poses'] == p.MIN_POSES
    assert packets[0]['previous_payload']['mass_kg'] == 0.0
    assert packets[0]['gripper_reference']['mass_kg'] == pytest.approx(1.11)
    assert packets[-1]['saved']['path'].startswith(str(tmp_path))
    assert len(list(tmp_path.glob('*.json'))) == 1
    payload = json.loads(next(tmp_path.glob('*.json')).read_text())
    assert payload['report']['poses'] == 5
    assert payload['metadata']['no_control_authority'] is True
    robot.send_action.assert_not_called()
    robot.arm.set_payload.assert_not_called()
    robot.arm.set_free_drive_mode.assert_not_called()
    robot.controller.login.assert_not_called()


def test_session_capture_pair_and_suggest(monkeypatch):
    robot = make_robot()
    poses_seq = [
        {f'j{i}.pos': 10.0 * i for i in range(1, 7)},
        {f'j{i}.pos': 10.0 * i + (0.1 if i == 1 else 0.0) for i in range(1, 7)},
    ]
    torques_seq = [[1., 2., 3., 4., 5., 6.], [3., 4., 5., 6., 7., 8.]]
    robot.positions.side_effect = poses_seq
    robot.arm.get_joint_torque.side_effect = torques_seq
    robot.arm.get_limit.side_effect = lambda axis, timeout=600: [-170.0, 170.0]
    panel = Mock(robot=robot)
    monkeypatch.setattr(p, 'Panel', lambda: panel)
    monkeypatch.setattr(p, 'CAPTURE_SECONDS', 0.)
    monkeypatch.setattr('leforge.utils.config.get_robot_record', lambda name: {'model': 'ms6mt'})
    ws = AsyncMock()
    ws.headers = {'host': 'localhost:8000', 'origin': 'http://localhost:8000'}
    ws.client = SimpleNamespace(host='127.0.0.1')
    ws.receive_json.side_effect = [{'op': 'connect'}, {'op': 'capture'}, {'op': 'capture_pair'},
                                   {'op': 'suggest', 'count': 1}, {'op': 'disconnect'}]
    asyncio.run(p.payload_session(ws, 'MS6MT'))
    packets = [call.args[0] for call in ws.send_json.call_args_list]
    assert packets[0]['limits_source'] == 'controller'
    assert packets[0]['limits_deg'][0] == [-170.0, 170.0]
    assert packets[1]['paired'] is False and packets[1]['count'] == 1
    assert packets[2]['paired'] is True and packets[2]['count'] == 1
    assert packets[2]['pose']['torque_nm'] == pytest.approx([2., 3., 4., 5., 6., 7.])
    assert packets[3]['suggestions']['current_condition'] is None  # one pose cannot determine 10 parameters
    assert len(packets[3]['suggestions']['suggestions']) == 1
    assert len(packets[3]['suggestions']['suggestions'][0]['q_deg']) == 6
    robot.arm.set_payload.assert_not_called()
    robot.arm.set_free_drive_mode.assert_not_called()


def test_session_undo_and_paired_count(monkeypatch):
    robot = make_robot()
    panel = Mock(robot=robot)
    monkeypatch.setattr(p, 'Panel', lambda: panel)
    monkeypatch.setattr(p, 'CAPTURE_SECONDS', 0.)
    monkeypatch.setattr('leforge.utils.config.get_robot_record', lambda name: {'model': 'ms6mt'})
    ws = AsyncMock()
    ws.headers = {'host': 'localhost:8000', 'origin': 'http://localhost:8000'}
    ws.client = SimpleNamespace(host='127.0.0.1')
    ws.receive_json.side_effect = [{'op': 'connect'}, {'op': 'capture'}, {'op': 'capture'},
                                   {'op': 'undo'}, {'op': 'disconnect'}]
    asyncio.run(p.payload_session(ws, 'MS6MT'))
    packets = [call.args[0] for call in ws.send_json.call_args_list]
    assert packets[1]['count'] == 1 and packets[1]['paired_count'] == 0
    assert packets[2]['count'] == 2 and packets[2]['paired_count'] == 0
    assert packets[3]['undo'] is True and packets[3]['count'] == 1
    robot.arm.set_payload.assert_not_called()


def test_payload_state_handles_ops_for_jog_session(monkeypatch, tmp_path):
    robot = make_robot()
    monkeypatch.setattr(p, 'ROOT', tmp_path)
    monkeypatch.setattr(p, 'CAPTURE_SECONDS', 0.)
    state = p.PayloadState(robot, 'MS6MT')
    info = p.handle_payload_op(state, 'payload_info', {})
    assert info['ready'] is True and info['count'] == 0 and info['paired_count'] == 0
    assert info['gripper_reference']['mass_kg'] == pytest.approx(1.11)
    for _ in range(5):
        reply = p.handle_payload_op(state, 'payload_capture', {})
    assert reply['count'] == 5 and reply['paired'] is False
    undo = p.handle_payload_op(state, 'payload_undo', {})
    assert undo['undo'] is True and undo['count'] == 4
    p.handle_payload_op(state, 'payload_capture', {})
    fit = p.handle_payload_op(state, 'payload_fit', {})
    assert fit['report']['poses'] == 5
    suggestion = p.handle_payload_op(state, 'payload_suggest', {'count': 1})
    assert len(suggestion['suggestions']['suggestions']) == 1
    saved = p.handle_payload_op(state, 'payload_save', {})
    assert saved['saved']['path'].startswith(str(tmp_path))
    reset = p.handle_payload_op(state, 'payload_reset', {})
    assert reset['reset'] is True and reset['count'] == 0
    with pytest.raises(ValueError):
        p.handle_payload_op(state, 'payload_unknown', {})
    robot.arm.set_payload.assert_not_called()
    robot.arm.set_free_drive_mode.assert_not_called()


def test_session_rejects_non_read_only_connect(monkeypatch):
    panel = Mock(robot=make_robot())
    monkeypatch.setattr(p, 'Panel', lambda: panel)
    monkeypatch.setattr('leforge.utils.config.get_robot_record', lambda name: {'model': 'ms6mt'})
    ws = AsyncMock()
    ws.headers = {'host': 'localhost:8000', 'origin': 'http://localhost:8000'}
    ws.client = SimpleNamespace(host='127.0.0.1')
    ws.receive_json.side_effect = [{'op': 'capture'}]
    asyncio.run(p.payload_session(ws, 'MS6MT'))
    panel.start.assert_not_called()
    assert any('error' in call.args[0] for call in ws.send_json.call_args_list)


def test_application_exposes_payload_websocket(monkeypatch):
    from fastapi.testclient import TestClient
    from leforge.server import app
    robot = make_robot()
    panel = Mock(robot=robot)
    monkeypatch.setattr(p, 'Panel', lambda: panel)
    monkeypatch.setattr(p, '_LOCAL', {'testclient', 'testserver'})
    monkeypatch.setattr(p, 'CAPTURE_SECONDS', 0.)
    monkeypatch.setattr('leforge.utils.config.get_robot_record', lambda name: {'model': 'ms6mt'})
    with TestClient(app) as client:
        with client.websocket_connect('/ws/ms6mt-payload/MS6MT', headers={'origin': 'http://testserver'}) as ws:
            ws.send_json({'op': 'connect'})
            assert ws.receive_json()['ready'] is True
            ws.send_json({'op': 'disconnect'})
    panel.start.assert_called_once_with({'mode': 'read', 'pgia': False})
    panel.close.assert_called_once()
    robot.arm.set_payload.assert_not_called()
