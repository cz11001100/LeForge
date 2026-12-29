"""Offline finite-state simulations. No SDK, sockets, motors or hardware."""
from dataclasses import replace

import pytest
from leforge.ms6mt_freedrive_sim import Confirmation, Effect, FreeDriveSimulation, Phase, Refused, Snapshot


NORMAL = Snapshot(0, 0, 2, 1, 1, 0, True, True, True)
DRAG = replace(NORMAL, control_mode=1, drag=1)
CONFIRMED = Confirmation(True, True, True)


def entered():
    sim = FreeDriveSimulation()
    assert sim.begin(NORMAL, CONFIRMED) is Effect.REQUEST_ON
    assert sim.acknowledge(True) is Effect.READ_BACK
    assert sim.read_back(DRAG) is Phase.ACTIVE
    return sim


def test_nominal_simulated_entry_and_exit():
    sim = entered()
    assert sim.observe(replace(DRAG, moving=2)) is Phase.ACTIVE
    assert sim.request_exit(DRAG) is Effect.REQUEST_OFF
    assert sim.acknowledge(True) is Effect.READ_BACK
    assert sim.read_back(NORMAL) is Phase.COMPLETE
    with pytest.raises(Refused): sim.begin(NORMAL, CONFIRMED)


@pytest.mark.parametrize('field', ['manufacturer_procedure_verified', 'payload_and_mount_verified', 'independent_stop_verified'])
def test_never_assume_preconditions(field):
    sim = FreeDriveSimulation()
    with pytest.raises(Refused): sim.begin(NORMAL, replace(CONFIRMED, **{field: False}))
    assert sim.phase is Phase.IDLE


@pytest.mark.parametrize('field,value', [('control_mode', 1), ('drag', 1), ('operating_mode', 1), ('power', 0), ('homed', 0), ('moving', 1), ('moving', None), ('power', True), ('alarms_clear', False), ('safety_clear', None), ('ownership_confirmed', False)])
def test_preflight_rejects_unverified_state(field, value):
    sim = FreeDriveSimulation()
    with pytest.raises(Refused): sim.begin(replace(NORMAL, **{field: value}), CONFIRMED)
    assert sim.phase is Phase.IDLE


def test_ack_does_not_prove_entry_or_exit():
    sim = FreeDriveSimulation()
    sim.begin(NORMAL, CONFIRMED)
    with pytest.raises(Refused): sim.read_back(DRAG)
    sim.acknowledge(True)
    assert sim.phase is Phase.ENTER_PENDING
    assert sim.read_back(replace(DRAG, drag=0)) is Effect.VERIFY_ON_SITE
    assert sim.phase is Phase.FAULT
    with pytest.raises(Refused): sim.begin(NORMAL, CONFIRMED)


@pytest.mark.parametrize('stage', ['entry_ack', 'entry_readback', 'active', 'exit_ack', 'exit_readback'])
def test_disconnect_or_timeout_never_assumes_its_mode(stage):
    sim = FreeDriveSimulation()
    sim.begin(NORMAL, CONFIRMED)
    if stage != 'entry_ack': sim.acknowledge(True)
    if stage in ('active', 'exit_ack', 'exit_readback'): sim.read_back(DRAG)
    if stage in ('exit_ack', 'exit_readback'): sim.request_exit(DRAG)
    if stage == 'exit_readback': sim.acknowledge(True)
    assert sim.connection_lost() is Effect.VERIFY_ON_SITE
    assert sim.phase is Phase.FAULT
    with pytest.raises(Refused): sim.request_exit(DRAG)


def test_failed_or_timed_out_ack_is_fault_not_retry():
    sim = FreeDriveSimulation()
    sim.begin(NORMAL, CONFIRMED)
    assert sim.acknowledge(False) is Effect.VERIFY_ON_SITE
    assert sim.phase is Phase.FAULT
    sim = FreeDriveSimulation()
    sim.begin(NORMAL, CONFIRMED)
    assert sim.timeout() is Effect.VERIFY_ON_SITE
    assert sim.phase is Phase.FAULT


def test_exit_waits_for_confirmed_stillness():
    sim = entered()
    with pytest.raises(Refused): sim.request_exit(replace(DRAG, moving=2))
    assert sim.phase is Phase.ACTIVE
    assert sim.request_exit(DRAG) is Effect.REQUEST_OFF
    sim.acknowledge(True)
    assert sim.read_back(replace(NORMAL, ownership_confirmed=False)) is Effect.VERIFY_ON_SITE


def test_loss_of_active_interlock_latches_fault():
    sim = entered()
    assert sim.observe(replace(DRAG, safety_clear=False)) is Effect.VERIFY_ON_SITE
    assert sim.phase is Phase.FAULT


def test_invalid_motion_status_latches_fault():
    sim = entered()
    assert sim.observe(replace(DRAG, moving=99)) is Effect.VERIFY_ON_SITE
    assert sim.phase is Phase.FAULT
