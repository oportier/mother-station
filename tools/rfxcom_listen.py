#!/usr/bin/env python3
"""Listen to an RFXCOM RFXtrx433(E) and print what it receives (standard library only).

    python3 tools/rfxcom_listen.py /dev/cu.usbserial-A1Y075WB      (macOS)
    python3 tools/rfxcom_listen.py /dev/ttyUSB0                     (Linux)

It resets the receiver, prints its status (firmware, enabled protocols as raw bytes) and then every packet
received, decoded for temperature, humidity, barometer and energy (OWL) sensors, raw otherwise.
It does not change the receiver's settings. Ctrl+C to stop.
"""
import os
import select
import sys
import termios
import time

NAMES = {0x01: "status", 0x02: "answer", 0x50: "temperature", 0x51: "humidity", 0x52: "temp+humidity",
         0x54: "temp+humidity+barometer", 0x5A: "energy (OWL CM119/CM160/CM180)", 0x5B: "energy (OWL CM180i)"}


def open_port(path: str) -> int:
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    attrs = termios.tcgetattr(fd)
    attrs[0] = 0                                                     # iflag: raw
    attrs[1] = 0                                                     # oflag: raw
    attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL          # 8 bits, no parity, 1 stop bit
    attrs[3] = 0                                                     # lflag: raw
    attrs[4] = attrs[5] = termios.B38400
    attrs[6][termios.VMIN] = 0
    attrs[6][termios.VTIME] = 0
    termios.tcsetattr(fd, termios.TCSANOW, attrs)
    return fd


def send(fd: int, *payload: int) -> None:
    os.write(fd, bytes([len(payload)] + list(payload)))


def read_packets(fd: int, timeout: float):
    """Yield complete packets (without their length byte) for `timeout` seconds (None: forever)."""
    buffer = b""
    end = None if timeout is None else time.monotonic() + timeout
    while end is None or time.monotonic() < end:
        ready, _, _ = select.select([fd], [], [], 0.5)
        if ready:
            buffer += os.read(fd, 256)
        while buffer and len(buffer) > buffer[0]:
            size = buffer[0]
            packet, buffer = buffer[1:size + 1], buffer[size + 1:]
            if size:
                yield packet


def signed_tenths(high: int, low: int) -> float:
    value = ((high & 0x7F) << 8 | low) / 10
    return -value if high & 0x80 else value


def describe(p: bytes) -> str:
    kind, sub = p[0], p[1]
    raw = p.hex(" ")
    sensor = f"id {p[3]:02X}{p[4]:02X}" if len(p) > 4 else ""
    tail = p[-1] if p else 0
    battery, signal = tail & 0x0F, tail >> 4
    try:
        if kind == 0x50 and len(p) >= 8:
            return f"temperature  sub {sub:02X} {sensor}: {signed_tenths(p[5], p[6]):.1f} °C  battery {battery} signal {signal}"
        if kind == 0x51 and len(p) >= 8:
            return f"humidity     sub {sub:02X} {sensor}: {p[5]} %  battery {battery} signal {signal}"
        if kind == 0x52 and len(p) >= 10:
            return (f"temp+hum     sub {sub:02X} {sensor}: {signed_tenths(p[5], p[6]):.1f} °C, {p[7]} % (status {p[8]})"
                    f"  battery {battery} signal {signal}")
        if kind == 0x54 and len(p) >= 13:
            return (f"temp+hum+baro sub {sub:02X} {sensor}: {signed_tenths(p[5], p[6]):.1f} °C, {p[7]} %, "
                    f"{p[9] << 8 | p[10]} hPa (forecast {p[11]})  battery {battery} signal {signal}")
        if kind in (0x5A, 0x5B) and len(p) >= 16:
            watts = int.from_bytes(p[6:10], "big")
            total = int.from_bytes(p[10:16], "big") / 223.666
            return f"energy       sub {sub:02X} {sensor}: {watts} W now, total {total / 1000:.2f} kWh  battery {battery} signal {signal}"
    except (IndexError, ValueError):
        pass
    return f"{NAMES.get(kind, 'type %02X' % kind):12s} sub {sub:02X}: {raw}"


def main() -> None:
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(1)
    fd = open_port(sys.argv[1])
    print("Reset…")
    send(fd, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00)
    time.sleep(1.0)
    termios.tcflush(fd, termios.TCIFLUSH)
    send(fd, 0x00, 0x00, 0x01, 0x02, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00)    # get status
    for packet in read_packets(fd, 3):
        print("Status:", packet.hex(" "))
        if packet[0] == 0x01 and len(packet) > 5:
            print(f"  receiver type {packet[4]:02X}, firmware {packet[5]}, protocol bytes {packet[6:10].hex(' ')}")
        break
    send(fd, 0x00, 0x00, 0x02, 0x07, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00)    # start receiver
    print("Listening (Ctrl+C to stop). Oregon sensors send every 40 s or so, the OWL every 12 to 60 s.")
    try:
        for packet in read_packets(fd, None):
            if packet[0] == 0x02:
                continue                                    # answer to "start receiver"
            print(time.strftime("%H:%M:%S"), describe(packet))
    except KeyboardInterrupt:
        print()
    finally:
        os.close(fd)


if __name__ == "__main__":
    main()
