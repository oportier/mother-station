#!/usr/bin/env python3
"""Read-only look at a Z-Wave USB controller (Aeotec Z-Stick Gen5 and other 500/700 series sticks).

    python3 tools/zwave_info.py /dev/cu.usbmodem14101          # macOS
    python3 tools/zwave_info.py /dev/ttyACM0 --minutes 10      # Linux

It asks the stick who it is (library version, home id, its own node id), lists the devices it knows
(their device class), then listens and decodes what the devices send: sensors, meters, batteries,
switches, notifications. It changes nothing: no inclusion, no exclusion, no command sent to a device.
Standard library only, like Mother station.
"""

from __future__ import annotations

import argparse
import os
import select
import struct
import sys
import termios
import time

SOF, ACK, NAK, CAN = 0x01, 0x06, 0x15, 0x18
REQUEST, RESPONSE = 0x00, 0x01

GET_INIT_DATA, APP_COMMAND, GET_VERSION, MEMORY_GET_ID, NODE_INFO = 0x02, 0x04, 0x15, 0x20, 0x41

GENERIC = {0x01: "remote controller", 0x02: "static controller", 0x07: "notification sensor",
           0x08: "thermostat", 0x10: "binary switch", 0x11: "multilevel switch", 0x12: "remote switch",
           0x15: "zip node", 0x18: "wall controller", 0x20: "binary sensor", 0x21: "multilevel sensor",
           0x31: "meter", 0x40: "entry control", 0xA1: "alarm sensor"}
SENSOR_TYPES = {0x01: ("temperature", {0: "°C", 1: "°F"}), 0x03: ("luminance", {0: "%", 1: "lux"}),
                0x04: ("power", {0: "W"}), 0x05: ("humidity", {0: "%"}), 0x1B: ("ultraviolet", {0: ""})}
METER_SCALES = {0: "kWh", 1: "kVAh", 2: "W", 3: "pulses", 4: "V", 5: "A"}
NOTIFICATIONS = {0x05: "water", 0x06: "access control", 0x07: "home security", 0x08: "power",
                 0x09: "system", 0x0A: "emergency"}


def checksum(body: bytes) -> int:
    value = 0xFF
    for b in body:
        value ^= b
    return value


def frame(function: int, data: bytes = b"") -> bytes:
    body = bytes([len(data) + 3, REQUEST, function]) + data
    return bytes([SOF]) + body + bytes([checksum(body)])


def open_port(path: str) -> int:
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    attrs = termios.tcgetattr(fd)
    attrs[0] = attrs[1] = attrs[3] = 0
    attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    attrs[4] = attrs[5] = termios.B115200
    attrs[6][termios.VMIN] = 0
    attrs[6][termios.VTIME] = 0
    termios.tcsetattr(fd, termios.TCSANOW, attrs)
    termios.tcflush(fd, termios.TCIOFLUSH)
    return fd


class Stick:
    def __init__(self, fd: int):
        self.fd, self.buffer = fd, b""

    def read_frames(self, timeout: float):
        """Frames (type, function, data) received within `timeout` seconds; each one is acknowledged."""
        end, frames = time.time() + timeout, []
        while time.time() < end:
            ready, _, _ = select.select([self.fd], [], [], max(0.0, end - time.time()))
            if ready:
                self.buffer += os.read(self.fd, 256)
            while self.buffer:
                head = self.buffer[0]
                if head in (ACK, NAK, CAN):
                    self.buffer = self.buffer[1:]
                    continue
                if head != SOF:
                    self.buffer = self.buffer[1:]
                    continue
                if len(self.buffer) < 2 or len(self.buffer) < self.buffer[1] + 2:
                    break
                size = self.buffer[1]
                body, check = self.buffer[1:size + 1], self.buffer[size + 1]
                self.buffer = self.buffer[size + 2:]
                if checksum(body) != check:
                    os.write(self.fd, bytes([NAK]))
                    continue
                os.write(self.fd, bytes([ACK]))
                frames.append((body[1], body[2], body[3:]))
            if frames:
                return frames
        return frames

    def ask(self, function: int, data: bytes = b"", timeout: float = 2.0) -> bytes | None:
        os.write(self.fd, frame(function, data))
        end = time.time() + timeout
        while time.time() < end:
            for kind, func, payload in self.read_frames(end - time.time()):
                if kind == RESPONSE and func == function:
                    return payload
                if kind == REQUEST and func == APP_COMMAND:
                    print_report(payload)
        return None


def signed(data: bytes) -> int:
    return int.from_bytes(data, "big", signed=True)


def describe(cc: int, cmd: int, p: bytes) -> str:
    """A command class report in a few words."""
    try:
        if cc == 0x31 and cmd == 0x05:                                    # sensor multilevel report
            kind, prec_scale = p[0], p[1]
            size, scale, precision = prec_scale & 0x07, (prec_scale >> 3) & 0x03, prec_scale >> 5
            value = signed(p[2:2 + size]) / (10 ** precision)
            name, units = SENSOR_TYPES.get(kind, (f"sensor type {kind}", {}))
            return f"{name}: {value} {units.get(scale, f'(scale {scale})')}"
        if cc == 0x30 and cmd == 0x03:
            return f"binary sensor: {'on' if p[0] else 'off'}" + (f" (type {p[1]})" if len(p) > 1 else "")
        if cc == 0x32 and cmd == 0x02:                                    # meter report
            prec_scale = p[1]
            size, scale, precision = prec_scale & 0x07, (prec_scale >> 3) & 0x03, prec_scale >> 5
            value = signed(p[2:2 + size]) / (10 ** precision)
            return f"meter: {value} {METER_SCALES.get(scale, f'(scale {scale})')}"
        if cc == 0x80 and cmd == 0x03:
            return "battery: low" if p[0] == 0xFF else f"battery: {p[0]} %"
        if cc == 0x25 and cmd == 0x03:
            return f"switch: {'on' if p[0] else 'off'}"
        if cc == 0x20 and cmd in (0x01, 0x03):
            return f"basic {'set' if cmd == 0x01 else 'report'}: {p[0]}"
        if cc == 0x71 and cmd == 0x05 and len(p) >= 6:
            return f"notification {NOTIFICATIONS.get(p[4], p[4])}: event {p[5]}"
        if cc == 0x84 and cmd == 0x07:
            return "wake-up (battery device awake for a moment)"
    except IndexError:
        pass
    return f"command class 0x{cc:02X}, command 0x{cmd:02X}"


def print_report(data: bytes) -> None:
    if len(data) < 5:
        return
    node, size = data[1], data[2]
    command = data[3:3 + size]
    text = describe(command[0], command[1], command[2:]) if len(command) >= 2 else "empty"
    print(f"{time.strftime('%H:%M:%S')}  node {node:3}  {text}   [{command.hex(' ')}]", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("port", help="serial port of the stick, e.g. /dev/cu.usbmodem14101 or /dev/ttyACM0")
    parser.add_argument("--minutes", type=float, default=5, help="listening time (default 5)")
    args = parser.parse_args()
    try:
        stick = Stick(open_port(args.port))
    except OSError as exc:
        print(f"Cannot open {args.port}: {exc.strerror}")
        return 1
    os.write(stick.fd, bytes([NAK]))         # clear any half-sent frame, as the Serial API asks at start

    version = stick.ask(GET_VERSION)
    if version is None:
        print("No answer from the stick: is it the right port? Is another program (Home Assistant, Domoticz…) using it?")
        return 1
    print("Library     :", version[:-1].split(b"\0")[0].decode("ascii", "replace"), f"(type {version[-1]})")
    ids = stick.ask(MEMORY_GET_ID)
    if ids and len(ids) >= 5:
        print("Home id     :", ids[:4].hex().upper(), " stick node id:", ids[4])
    init = stick.ask(GET_INIT_DATA)
    nodes = []
    if init and len(init) >= 3:
        length = init[2]
        mask = init[3:3 + length]
        nodes = [byte * 8 + bit + 1 for byte, value in enumerate(mask) for bit in range(8) if value >> bit & 1]
    print("Nodes       :", ", ".join(map(str, nodes)) or "none")
    for node in nodes:
        info = stick.ask(NODE_INFO, bytes([node]))
        if not info or len(info) < 6:
            print(f"  node {node:3}: no information")
            continue
        listening = "always on" if info[0] & 0x80 else "battery (wakes up now and then)"
        generic = GENERIC.get(info[4], f"class 0x{info[4]:02X}")
        print(f"  node {node:3}: {generic}, specific 0x{info[5]:02X}, {listening}")

    print(f"\nListening {args.minutes:g} min. Trigger your devices (open a door, walk past a sensor, switch a plug);"
          " battery devices only speak when something happens or when they wake up. Ctrl+C to stop.\n", flush=True)
    end = time.time() + args.minutes * 60
    try:
        while time.time() < end:
            for kind, func, payload in stick.read_frames(min(5, end - time.time())):
                if kind == REQUEST and func == APP_COMMAND:
                    print_report(payload)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
