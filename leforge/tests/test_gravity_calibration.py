import pytest
from leforge import gravity_calibration as c


def samples():
    return [{'positions': {'shoulder_lift': x, 'elbow_flex': y, 'wrist_flex': 0, 'wrist_roll': 0},
             'offsets': {'shoulder_lift': x / 40, 'elbow_flex': y / 40}}
            for x, y in [(-20,-20), (-20,0), (-20,20), (0,-20), (0,0), (0,20), (20,-20), (20,0), (20,20)]]


def test_fit_and_guard_coverage(tmp_path, monkeypatch):
    monkeypatch.setattr(c, 'PROFILE_DIR', tmp_path)
    profile = c.fit(samples(), 'port', 'config', 'hash', {'shoulder_lift': 1, 'elbow_flex': -1})
    c.save(profile)
    loaded = c.load('port', 'config')
    assert loaded['calibration_hash'] == 'hash'
    at = {'shoulder_lift': 0, 'elbow_flex': 0, 'wrist_flex': 0, 'wrist_roll': 0}
    assert c.evaluate(loaded, at)['shoulder_lift'] == pytest.approx(0, abs=1e-6)
    assert c.evaluate(loaded, dict(at, elbow_flex=50)) is None
    assert c.evaluate(loaded, dict(at, wrist_roll=20)) is None
    assert c.load('other', 'config') is None


def test_reject_bad_or_inadequate_samples():
    data = samples()
    with pytest.raises(ValueError): c.fit(data[:3], 'p', 'c', 'h', {'shoulder_lift': 1, 'elbow_flex': 1})
    data[0]['offsets']['elbow_flex'] = 10
    with pytest.raises(ValueError): c.fit(data, 'p', 'c', 'h', {'shoulder_lift': 1, 'elbow_flex': 1})
    with pytest.raises(ValueError): c.fit(samples(), 'p', 'c', 'h', {'shoulder_lift': 1})


def test_points_outside_sample_hull_are_not_used():
    assert c._inside_hull([(0, 0), (20, 0), (0, 20)], (5, 5))
    assert not c._inside_hull([(0, 0), (20, 0), (0, 20)], (15, 15))
