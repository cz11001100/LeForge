"""Offline-only design model for the Pallas free-drive protocol.

This module does not import an SDK, open a device, or send commands. Effects
are symbolic for simulations; these conservative test gates are NOT verified
manufacturer operating requirements. Do not use this model to enable a robot.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Phase(str, Enum):
    IDLE = "idle"
    ENTER_PENDING = "enter_pending"
    ACTIVE = "active"
    EXIT_PENDING = "exit_pending"
    COMPLETE = "complete"
    FAULT = "fault"


class Effect(str, Enum):
    REQUEST_ON = "simulate_set_free_drive_mode_1"
    REQUEST_OFF = "simulate_set_free_drive_mode_0"
    READ_BACK = "simulate_read_mode_and_state"
    VERIFY_ON_SITE = "lock_and_verify_controller_on_site"


class Refused(ValueError):
    pass


@dataclass(frozen=True)
class Snapshot:
    # Values correspond to SDK get_mode/get_state; absence is not safe.
    control_mode: int | None
    drag: int | None
    operating_mode: int | None
    power: int | None
    homed: int | None
    moving: int | None
    alarms_clear: bool | None
    safety_clear: bool | None
    ownership_confirmed: bool | None


@dataclass(frozen=True)
class Confirmation:
    manufacturer_procedure_verified: bool = False
    payload_and_mount_verified: bool = False
    independent_stop_verified: bool = False


class FreeDriveSimulation:
    """Pure state transitions; no automatic recovery or implicit authority."""

    def __init__(self) -> None:
        self.phase = Phase.IDLE
        self.acknowledged = False
        self.fault_reason: str | None = None

    @staticmethod
    def _valid_snapshot(state: Snapshot) -> bool:
        fields = (state.control_mode, state.drag, state.operating_mode,
                  state.power, state.homed, state.moving)
        return (all(type(value) is int for value in fields)
                and state.control_mode in (0, 1, 2) and state.drag in (0, 1)
                and state.operating_mode in (0, 1, 2, 3) and state.power in (0, 1, 2, 3)
                and state.homed in (0, 1, 2) and state.moving in (0, 1, 2))

    def _fault(self, reason: str) -> Effect:
        self.phase = Phase.FAULT
        self.acknowledged = False
        self.fault_reason = reason
        return Effect.VERIFY_ON_SITE

    def begin(self, state: Snapshot, confirmed: Confirmation) -> Effect:
        if self.phase is not Phase.IDLE:
            raise Refused("当前状态不允许进入")
        if not all((confirmed.manufacturer_procedure_verified is True,
                    confirmed.payload_and_mount_verified is True,
                    confirmed.independent_stop_verified is True)):
            raise Refused("厂家流程、安装负载与独立停止条件必须已确认")
        if not self._valid_snapshot(state):
            raise Refused("状态缺失或类型无效")
        if (state.control_mode, state.drag, state.operating_mode, state.power,
            state.homed, state.moving) != (0, 0, 2, 1, 1, 0):
            raise Refused("模式、供电、回零或停止状态不满足模拟门槛")
        if (state.alarms_clear is not True or state.safety_clear is not True
                or state.ownership_confirmed is not True):
            raise Refused("报警、安全或控制权状态未确认")
        self.phase = Phase.ENTER_PENDING
        self.acknowledged = False
        return Effect.REQUEST_ON

    def request_exit(self, state: Snapshot) -> Effect:
        if self.phase is not Phase.ACTIVE:
            raise Refused("当前不是已确认的拖动状态")
        if not self._valid_snapshot(state) or (state.control_mode, state.drag, state.operating_mode, state.power, state.homed, state.moving) != (1, 1, 2, 1, 1, 0):
            raise Refused("需先确认拖动状态、手动模式及停止")
        if state.ownership_confirmed is not True or state.safety_clear is not True:
            raise Refused("控制权或安全状态未知")
        self.phase = Phase.EXIT_PENDING
        self.acknowledged = False
        return Effect.REQUEST_OFF

    def acknowledge(self, success: bool) -> Effect:
        if self.phase not in (Phase.ENTER_PENDING, Phase.EXIT_PENDING) or self.acknowledged:
            raise Refused("没有待确认的模式切换")
        if success is not True:
            return self._fault("模式切换未确认，控制柜实际状态未知")
        self.acknowledged = True
        return Effect.READ_BACK

    def read_back(self, state: Snapshot) -> Phase | Effect:
        if self.phase not in (Phase.ENTER_PENDING, Phase.EXIT_PENDING) or not self.acknowledged:
            raise Refused("没有待验证的模式切换")
        expected = (1, 1) if self.phase is Phase.ENTER_PENDING else (0, 0)
        if (not self._valid_snapshot(state) or (state.control_mode, state.drag) != expected
                or (state.operating_mode, state.power, state.homed) != (2, 1, 1)
                or state.moving != 0):
            return self._fault("模式与免驱状态回读不一致")
        if state.safety_clear is not True or state.alarms_clear is not True or state.ownership_confirmed is not True:
            return self._fault("安全、报警或控制权状态未确认")
        self.phase = Phase.ACTIVE if self.phase is Phase.ENTER_PENDING else Phase.COMPLETE
        self.acknowledged = False
        return self.phase

    def observe(self, state: Snapshot) -> Phase | Effect:
        if self.phase is not Phase.ACTIVE:
            raise Refused("当前不是已确认的拖动状态")
        if (not self._valid_snapshot(state) or (state.control_mode, state.drag, state.operating_mode, state.power, state.homed) != (1, 1, 2, 1, 1)
                or state.alarms_clear is not True or state.safety_clear is not True
                or state.ownership_confirmed is not True):
            return self._fault("拖动状态或安全条件发生变化")
        return self.phase

    def connection_lost(self) -> Effect:
        if self.phase in (Phase.COMPLETE, Phase.FAULT):
            raise Refused("连接状态不再受此模拟会话控制")
        return self._fault("通信中断，无法确认机器人是否仍处于拖动状态")

    def timeout(self) -> Effect:
        if self.phase not in (Phase.ENTER_PENDING, Phase.EXIT_PENDING):
            raise Refused("当前没有等待中的模式切换")
        return self._fault("模式切换超时，无法确认控制柜实际状态")
