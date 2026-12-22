"""RFXCOM RFXtrx433(E) receiver: 433 MHz weather and energy sensors (Oregon Scientific, OWL…).

The receiver is a USB serial device (38400 bauds, 8N1). It sends packets: a length byte, then the packet.
This module decodes the sensor packets into readings and keeps listening in the background, reopening the
port when the receiver is unplugged. It never changes the receiver's settings (enabled protocols).

A sensor becomes a station object like a Cookie, with a node name such as "RF54019E03": "RF", the packet
type, the subtype and the sensor id. Oregon sensors pick a new id when their batteries are changed: the
sensor then has to be added again with "Search for a sensor".
"""

from __future__ import annotations

import asyncio
import collections
import glob
import logging
import os
import sys
import time
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

PREFIX = "RF"
RETRY = 30            # seconds before reopening a missing receiver

# Models, by packet type and subtype (RFXtrx SDK). Several models share a subtype: the first one names
# the sensor when it is added.
MODELS = {
    (0x50, 0x01): "THR128/138, THC138", (0x50, 0x02): "THN132, THC238/268, THWR288, THRN122, AW129/131",
    (0x50, 0x03): "THWR800", (0x50, 0x04): "RTHN318", (0x50, 0x05): "La Crosse TX2/3/4/17",
    (0x52, 0x01): "THGN132, THGN122/123, THGR122/228/238/268", (0x52, 0x02): "THGR810, THGN800",
    (0x52, 0x03): "RTGR328", (0x52, 0x04): "THGR328", (0x52, 0x05): "WTGR800", (0x52, 0x06): "THGR918/928, THGRN228, THGN500",
    (0x52, 0x07): "TFA TS34C, Cresta", (0x52, 0x08): "WT260/450", (0x52, 0x0A): "La Crosse",
    (0x51, 0x01): "La Crosse TX3", (0x51, 0x02): "La Crosse WS2300",
    (0x54, 0x01): "BTHGN129, BTHR918", (0x54, 0x02): "BTHR918N, BTHR968",
    (0x5A, 0x01): "OWL CM119/160", (0x5A, 0x02): "OWL CM180",
    (0x5B, 0x01): "OWL CM180i",
}
SENSOR_TYPES = (0x50, 0x51, 0x52, 0x54, 0x5A, 0x5B)


@dataclass
class Reading:
    """What one radio packet said."""
    node: str
    model: str
    temperature: float | None = None   # °C
    humidity: int | None = None        # %
    pressure: int | None = None        # hPa
    power: int | None = None           # W, now
    energy: float | None = None        # Wh, total counted by the sensor
    forecast: int | None = None        # weather stations: 0 none, 1 sunny, 2 partly cloudy, 3 cloudy, 4 rain
    battery: int = 9                   # 0 (empty) to 9 (full); Oregon sensors only say 9 (fine) or 0 (low)
    signal: int = 0                    # 0 to 15
    values: dict = field(default_factory=dict)

    @property
    def kind(self) -> str:
        return "energy" if self.power is not None else "weather"


def _signed_tenths(high: int, low: int) -> float:
    value = ((high & 0x7F) << 8 | low) / 10
    return -value if high & 0x80 else value


def decode(p: bytes) -> Reading | None:
    """A sensor packet (without its length byte) as a Reading; None for anything else."""
    if len(p) < 6 or p[0] not in SENSOR_TYPES:
        return None
    kind, sub = p[0], p[1]
    node = f"{PREFIX}{kind:02X}{sub:02X}{p[3]:02X}{p[4]:02X}"
    model = MODELS.get((kind, sub), f"type {kind:02X}/{sub:02X}")
    tail = p[-1]
    r = Reading(node=node, model=model, battery=tail & 0x0F, signal=tail >> 4)
    try:
        if kind == 0x50 and len(p) >= 8:
            r.temperature = _signed_tenths(p[5], p[6])
        elif kind == 0x51 and len(p) >= 8:
            r.humidity = p[5]
        elif kind == 0x52 and len(p) >= 10:
            r.temperature, r.humidity = _signed_tenths(p[5], p[6]), p[7]
        elif kind == 0x54 and len(p) >= 13:
            r.temperature, r.humidity, r.pressure = _signed_tenths(p[5], p[6]), p[7], p[9] << 8 | p[10]
            r.forecast = p[11]
        elif kind in (0x5A, 0x5B) and len(p) >= 17:
            r.power = int.from_bytes(p[6:10], "big")
            r.energy = round(int.from_bytes(p[10:16], "big") / 223.666, 1)
        else:
            return None
    except IndexError:
        return None
    if r.humidity is not None and not 0 <= r.humidity <= 100:
        r.humidity = None
    if r.temperature is not None and not -50 <= r.temperature <= 80:
        r.temperature = None
    return r


def describe(p: bytes) -> str:
    """A packet in a few words, for the console: what it is and, for a sensor, its measures."""
    if not p:
        return ""
    if p[0] == 0x00 and len(p) > 3:
        return {RESET: "reset", GET_STATUS: "get status", START: "start receiver"}.get(p[3], f"command {p[3]:02X}")
    if p[0] == 0x01:
        if p[1] == 0x00 and len(p) > 5:
            return f"status: receiver {p[4]:02X}, firmware {p[5]}, protocols {p[6:10].hex(' ')}"
        if p[1] == 0x07:
            return "receiver started (Copyright RFXCOM)"
        return f"status {p[1]:02X}"
    if p[0] == 0x02:
        return "acknowledgement"
    r = decode(p)
    if r is None:
        return f"type {p[0]:02X}/{p[1]:02X}" + (" (not decoded)" if p[0] not in SENSOR_TYPES else " (unreadable)")
    measures = [f"{r.temperature} °C" if r.temperature is not None else "", f"{r.humidity} %" if r.humidity is not None else "",
                f"{r.pressure} hPa" if r.pressure is not None else "", f"{r.power} W" if r.power is not None else "",
                f"{r.energy / 1000:.2f} kWh total" if r.energy is not None else "",
                f"forecast {r.forecast}" if r.forecast is not None else ""]
    return f"{r.node} {r.model.split(',')[0]}: {' '.join(m for m in measures if m)} · battery {r.battery} · signal {r.signal}"


def split_packets(buffer: bytes) -> tuple[list[bytes], bytes]:
    """Complete packets in `buffer` (without their length byte), and what is left to read."""
    packets = []
    while buffer and len(buffer) > buffer[0]:
        size = buffer[0]
        packet, buffer = buffer[1:size + 1], buffer[size + 1:]
        if size:
            packets.append(packet)
    return packets, buffer


def find_port(setting: str) -> str | None:
    """The receiver's device: the configured path, or for "auto" the first RFXtrx found."""
    if setting and setting != "auto":
        return setting
    if setting == "auto":
        patterns = ["/dev/serial/by-id/*RFXtrx*", "/dev/serial/by-id/*RFXCOM*"]
        if sys.platform == "darwin":
            patterns.append("/dev/cu.usbserial-*")
        for pattern in patterns:
            found = sorted(glob.glob(pattern))
            if found:
                return found[0]
    return None


def _open(path: str) -> int:
    import termios
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    attrs = termios.tcgetattr(fd)
    attrs[0] = attrs[1] = attrs[3] = 0
    attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    attrs[4] = attrs[5] = termios.B38400
    attrs[6][termios.VMIN] = 0
    attrs[6][termios.VTIME] = 0
    termios.tcsetattr(fd, termios.TCSANOW, attrs)
    return fd


def _command(cmd: int) -> bytes:
    # interface control packet: length 13, type 0, subtype 0, sequence, command, then 9 zero bytes
    return bytes([13, 0x00, 0x00, 0x00, cmd] + [0] * 9)


RESET, GET_STATUS, START = 0x00, 0x02, 0x07


class Receiver:
    """Listens to the RFXtrx and hands each reading to `on_reading` (a coroutine function)."""

    def __init__(self, setting: str, on_reading):
        self.setting = setting
        self.on_reading = on_reading
        self.port: str | None = None
        self.connected = False
        self.firmware: int | None = None
        self.error = ""
        self.last_packet: float | None = None
        # raw packets, both ways, for the console: {"ts", "dir": "in"/"out", "hex", "text"}
        self.raw: collections.deque = collections.deque(maxlen=300)

    def _note(self, direction: str, packet: bytes) -> None:
        self.raw.append({"ts": time.time(), "dir": direction,
                         "hex": (bytes([len(packet)]) + packet).hex(" "), "text": describe(packet)})

    def _send(self, fd: int, cmd: int) -> None:
        data = _command(cmd)
        os.write(fd, data)
        self._note("out", data[1:])

    def status(self) -> dict:
        return {"enabled": bool(self.setting), "connected": self.connected, "port": self.port,
                "firmware": self.firmware, "error": self.error, "last_packet": self.last_packet}

    async def run(self) -> None:
        while True:
            self.port = find_port(self.setting)
            if not self.port:
                self.error = "no receiver found"
            else:
                try:
                    await self._listen(self.port)
                except asyncio.CancelledError:
                    raise
                except OSError as e:
                    self.error = e.strerror or str(e)
                    log.warning("RFXCOM %s: %s", self.port, self.error)
                except Exception:   # a decoding problem must never stop the station
                    log.exception("RFXCOM receiver failed")
                    self.error = "error"
            self.connected = False
            await asyncio.sleep(RETRY)

    async def _listen(self, path: str) -> None:
        fd = _open(path)
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[bytes] = asyncio.Queue()

        def readable():
            try:
                data = os.read(fd, 512)
            except BlockingIOError:
                return
            except OSError as e:
                queue.put_nowait(e)        # unplugged
                return
            queue.put_nowait(data if data else OSError(5, "receiver unplugged"))

        loop.add_reader(fd, readable)
        try:
            import termios
            self._send(fd, RESET)
            await asyncio.sleep(1.0)
            termios.tcflush(fd, termios.TCIFLUSH)
            while not queue.empty():
                queue.get_nowait()
            self._send(fd, GET_STATUS)
            self._send(fd, START)
            self.connected, self.error = True, ""
            log.info("RFXCOM receiver listening on %s", path)
            buffer = b""
            while True:
                data = await queue.get()
                if isinstance(data, Exception):
                    raise data
                packets, buffer = split_packets(buffer + data)
                for packet in packets:
                    await self._packet(packet)
        finally:
            loop.remove_reader(fd)
            os.close(fd)

    async def _packet(self, packet: bytes) -> None:
        self._note("in", packet)
        if packet[0] == 0x01:
            if len(packet) > 5 and packet[1] == 0x00:
                self.firmware = packet[5]
                log.info("RFXCOM receiver: type %02X, firmware %d", packet[4], packet[5])
            return                                  # status, or the "Copyright RFXCOM" answer to START
        if packet[0] == 0x02:
            return                                  # acknowledgement
        self.last_packet = time.time()
        reading = decode(packet)
        if reading is None:
            log.debug("RFXCOM packet ignored: %s", packet.hex(" "))
            return
        await self.on_reading(reading)
