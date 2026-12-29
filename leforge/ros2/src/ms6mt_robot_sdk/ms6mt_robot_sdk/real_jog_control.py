#!/usr/bin/env python3
"""真机Jog控制：原生PallasSDK的set_jog_mode+move_along手动点动。"""

from __future__ import annotations

import argparse
import sys
import termios
import tty

from ms6mt_robot_sdk.pallas_backend import PallasControllerSession, PallasRobot


JOG_MODE_CONTINUOUS = 0
JOG_MODE_STEP = 1
KEY_DIRECTIONS = {
    '1': ('J1', 1), '2': ('J2', 1), '3': ('J3', 1),
    '4': ('J4', 1), '5': ('J5', 1), '6': ('J6', 1),
    'a': ('J1', -1), 'b': ('J2', -1), 'c': ('J3', -1),
    'd': ('J4', -1), 'e': ('J5', -1), 'f': ('J6', -1),
}


def _read_key() -> str:
    fd = sys.stdin.fileno()
    previous = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        return sys.stdin.read(1)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, previous)


def _print_help(mode: int, speed: float, timeout_ms: int) -> None:
    mode_name = 'step' if mode == JOG_MODE_STEP else 'continuous'
    print('\nNative PallasSDK Jog (no EMI)')
    print(f'mode={mode_name}, speed={speed:g}, timeout={timeout_ms} ms')
    print('1..6: J1..J6 positive     a..f: J1..J6 negative')
    print('space: stop Jog            q or Ctrl-C: stop and exit')


def _parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--controller-ip', required=True,
                        help='controller IP for this one arm')
    parser.add_argument('--controller-port', type=int, default=2094)
    parser.add_argument('--robot-id', type=int, default=1)
    parser.add_argument('--mode', choices=('step', 'continuous'), default='step')
    parser.add_argument('--step-distance-mm', type=float, default=1.0,
                        help='native SDK step distance (SDK documents mm)')
    parser.add_argument('--speed', type=float, default=1.0,
                        help='signed magnitude supplied to PallasSDK move_along')
    parser.add_argument('--continuous-timeout-ms', type=int, default=500,
                        help='controller-side stop timeout for each continuous press')
    parser.add_argument('--power-on', action='store_true',
                        help='explicitly power this arm after connection')
    parser.add_argument('--enable-motion', action='store_true',
                        help='required acknowledgement before any native Jog command')
    parser.add_argument('--sdk-python-path', default='')
    parser.add_argument('--sdk-library-path', default='')
    args = parser.parse_args(argv)
    if not args.enable_motion:
        parser.error('--enable-motion is required; this program controls real hardware')
    if args.speed <= 0.0:
        parser.error('--speed must be greater than zero')
    if not 1 <= args.continuous_timeout_ms <= 1000:
        parser.error('--continuous-timeout-ms must be within [1, 1000]')
    if args.mode == 'step' and args.step_distance_mm <= 0.0:
        parser.error('--step-distance-mm must be greater than zero')
    return args


def main(argv=None):
    args = _parse_args(argv)
    mode = JOG_MODE_STEP if args.mode == 'step' else JOG_MODE_CONTINUOUS
    session = PallasControllerSession(
        args.controller_ip, args.controller_port, (args.robot_id,),
        args.sdk_python_path or None, args.sdk_library_path or None,
        auto_power_on=False, clear_emi_on_connect=False)
    robot = None
    try:
        session.connect()
        robot = PallasRobot(session, args.robot_id)
        if args.power_on:
            robot.set_power(True)
        robot.configure_jog(
            mode, args.step_distance_mm if mode == JOG_MODE_STEP else None)
        _print_help(mode, args.speed, args.continuous_timeout_ms)
        while True:
            key = _read_key()
            if key in ('q', '\x03'):
                break
            if key == ' ':
                robot.stop_jog(mode)
                robot.configure_jog(
                    mode, args.step_distance_mm if mode == JOG_MODE_STEP else None)
                print('\nJog stopped')
                continue
            command = KEY_DIRECTIONS.get(key.lower())
            if command is None:
                continue
            direction, sign = command
            timeout_ms = args.continuous_timeout_ms if mode == JOG_MODE_CONTINUOUS else 0
            robot.move_along(direction, sign * args.speed, timeout_ms)
            print(f'\r{direction} {"+" if sign > 0 else "-"}', end='', flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        if robot is not None:
            try:
                robot.stop_jog(mode)
            except Exception as exc:
                print(f'\nwarning: native Jog stop failed: {exc}', file=sys.stderr)
        # Native Jog sessions never start or stop EMI.  move_stop_jog + abort
        # above is the teardown path even if the terminal is interrupted.
        session.disconnect(power_off=False, stop_emi=False)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
