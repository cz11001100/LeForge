"""Fail-closed PGIA grasp step on a previously connected Pallas session.

The optional ROS endpoint is disabled by default. Hardware transport and
stop/feedback behaviour still require validation on the installed device.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from .pgia_protocol import PgiaError


@dataclass(frozen=True)
class GraspResult:
    success: bool
    object_detected: bool | None
    position: int | None
    reason: str
    motion_stopped_confirmed: bool


class PgiaGrasp:
    """Execute one bounded goal; fault is latched on ambiguous hardware state."""
    def __init__(self, channel, *, force_percent=20, speed_percent=10,
                 timeout_s=8.0, poll_s=0.2, clock=time.monotonic, sleep=time.sleep,
                 on_status=None, position_tolerance=10):
        if not 20 <= force_percent <= 100 or not 1 <= speed_percent <= 100:
            raise ValueError('force or speed outside vendor range')
        if not 0 < timeout_s <= 30 or not 0.05 <= poll_s <= 2:
            raise ValueError('invalid timeout or poll interval')
        if type(position_tolerance) is not int or not 0 <= position_tolerance <= 10:
            raise ValueError('invalid position tolerance')
        self.channel, self.force, self.speed = channel, force_percent, speed_percent
        self.timeout_s, self.poll_s, self.clock, self.sleep = timeout_s, poll_s, clock, sleep
        self.on_status = on_status or (lambda state: None)
        self.position_tolerance = position_tolerance
        self.fault = False

    def move(self, target: int, *, require_object: bool) -> GraspResult:
        if self.fault:
            return GraspResult(False, None, None, 'fault latched; manual reset required', False)
        if not isinstance(target, int) or not 0 <= target <= 1000:
            raise ValueError('target must be 0..1000')
        try:
            self.channel.open()
            state = self.channel.status()
            self.on_status(state)
            if state.initialized != 1:
                return GraspResult(False, None, state.position, 'gripper not initialized', False)
            if state.grip == 0:
                self.fault = True
                return GraspResult(False, None, state.position, 'gripper already moving', False)
            # grip==3 = "object already lost".  That forbids a *closing* grasp,
            # but an OPEN request is exactly how you leave this state: refusing
            # it left the jaws stuck at the close command and blocked homing.
            if state.grip == 3 and require_object:
                self.fault = True
                return GraspResult(False, False, state.position, 'object dropped', False)
            if require_object and target >= state.position:
                return GraspResult(False, None, state.position, 'grasp target must close', True)
            self.channel.write(0x0101, self.force)
            self.channel.write(0x0104, self.speed)
            self.channel.write(0x0103, target)
            deadline = self.clock() + self.timeout_s
            previous_terminal = None
            while self.clock() < deadline:
                self.sleep(self.poll_s)
                state = self.channel.status()
                self.on_status(state)
                if state.grip == 3 and require_object:
                    self.fault = True
                    return GraspResult(False, False, state.position, 'object dropped', False)
                terminal = ((state.grip == 2 and require_object) or
                            (state.grip == 1 and abs(state.position - target) <= self.position_tolerance))
                stable = (terminal and previous_terminal is not None and
                          previous_terminal.grip == state.grip and
                          abs(previous_terminal.position - state.position) <= 2)
                previous_terminal = state if terminal else None
                if stable and state.grip == 2:
                    return GraspResult(True, True, state.position, 'object detected; feedback stable', True)
                if stable and state.grip == 1:
                    if require_object:
                        return GraspResult(False, False, state.position, 'closed without object', True)
                    return GraspResult(True, None, state.position, 'target reached; feedback stable', True)
            self.fault = True
            return GraspResult(False, None, None, 'timed out; stop unconfirmed', False)
        except (PgiaError, OSError, ValueError) as exc:
            self.fault = True
            return GraspResult(False, None, None, f'communication failed: {exc}', False)
