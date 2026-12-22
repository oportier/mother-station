"""A simulated Mother with Motion Cookies, to develop and test without the real hardware.

It follows the message sequence of a real Mother (firmware 414), then sends cookie events:
temperatures, movements, battery levels and presence pings. It prints what the station sends back.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import random
import time

from .websocket import OP_CLOSE, OP_TEXT, ConnectionClosed, encode_frame, read_frame

log = logging.getLogger("simulator")
ZERO_MASK = b"\0\0\0\0"   # like the real Mother: masked frames with an all-zero key


class SimulatedMother:
    def __init__(self, serial: str, cookies: int = 4, speed: float = 1.0, blank: bool = False, seed: int | None = None):
        self.serial = serial
        self.speed = max(0.01, speed)
        self.blank = blank
        rng = random.Random(seed)
        self.rng = rng
        self.cookies = [{"node": f"{rng.randrange(16**8):08X}", "temp_f": rng.uniform(64, 73),
                         "battery": rng.randrange(2900, 3250)} for _ in range(cookies)]
        if cookies:
            self.cookies[0]["temp_f"] = 39.5   # the fridge
        self.received: list = []
        self.ready = asyncio.Event()
        self._writer = None

    async def send(self, message: dict) -> None:
        text = json.dumps(message, separators=(" , ", " : "))
        self._writer.write(encode_frame(text, OP_TEXT, mask=ZERO_MASK))
        await self._writer.drain()

    async def event(self, node: str, feed_type: int, value, signal: int = -60) -> None:
        await self.send({"resource": "events", "method": "post", "type": "gateway",
                         "body": [{"node": node, "feed_type": feed_type, "signal": str(signal), "value": str(value),
                                   "date": int(time.time())}]})

    async def connect(self, host: str, port: int) -> None:
        reader, writer = await asyncio.open_connection(host, port)
        self._writer = writer
        key = base64.b64encode(os.urandom(16)).decode()
        writer.write((f"GET /websocket HTTP/1.1\r\nHost: in.sen.se\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                      f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 8\r\n\r\n").encode())
        await writer.drain()
        head = await reader.readuntil(b"\r\n\r\n")
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise ConnectionError(f"handshake refused: {head[:60]!r}")
        self._reader = reader
        await self.send({"resource": "auth", "method": "post", "type": "gateway",
                         "body": {"serial": self.serial, "firmware": "414"}})

    async def listen(self) -> None:
        while True:
            _, opcode, data = await read_frame(self._reader)
            if opcode == OP_CLOSE:
                raise ConnectionClosed("closed by station")
            text = data.decode("utf-8", errors="replace")
            try:
                message = json.loads(text)
            except ValueError:
                message = text
            self.received.append(message)
            log.info("station → %s: %s", self.serial, text.strip() or repr(text))
            await self._react(message)

    async def _react(self, message) -> None:
        if not isinstance(message, dict):
            return
        resource, method = message.get("resource"), message.get("method")
        if resource == "login" and method == "get":
            await self.send({"resource": "login", "method": "post", "type": "gateway",
                             "body": {"encToken": "0" * 40}})
        elif resource == "login" and method == "post":
            await self.send({"resource": "registration", "method": "get", "type": "gateway"})
        elif resource == "registration" and method == "post":
            await self.send({"resource": "planning", "method": "get", "type": "gateway"})
        elif resource == "state" and method == "post":
            if not getattr(self, "_asked_library", False):
                self._asked_library = True
                version = "0" if self.blank else "103"
                await self.send({"resource": "library/resident", "method": "get", "type": "gateway",
                                 "body": {"version": version}})
        elif resource == "library/resident":
            version = "0" if self.blank else "102"
            await self.send({"resource": "library/sound", "method": "get", "type": "gateway", "body": {"version": version}})
        elif resource == "library/sound":
            await self.send({"resource": "time", "method": "get", "type": "gateway"})
            self.ready.set()

    async def life(self) -> None:
        """Cookie activity, compressed in time by `speed`."""
        await self.ready.wait()
        for c in self.cookies:
            for value in ("258", "1545", "772,1", "512"):
                await self.event(c["node"], 99, value)
            await self.event(c["node"], 2, c["battery"])
            await self.event(c["node"], 5, round(c["temp_f"] * 100))
        tick = 0
        while True:
            await asyncio.sleep(10 / self.speed)
            tick += 1
            for i, c in enumerate(self.cookies):
                await self.event(c["node"], 1, 1 if i == 0 else 2, signal=self.rng.randrange(-75, -45))
                if tick % 3 == 0:
                    c["temp_f"] += self.rng.uniform(-0.4, 0.4)
                    await self.event(c["node"], 5, round(c["temp_f"] * 100))
                if self.rng.random() < 0.25:
                    await self.event(c["node"], 3, f"{self.rng.randrange(1, 40)},2,{self.rng.randrange(990, 1060)}")
                if tick % 30 == 0:
                    c["battery"] -= 1
                    await self.event(c["node"], 2, c["battery"])
            if tick % 6 == 0:
                await self.send({"resource": "time", "method": "get", "type": "gateway"})


async def run(host: str, port: int, *, serial: str, cookies: int, speed: float, blank: bool, duration: float) -> None:
    while True:
        mother = SimulatedMother(serial, cookies=cookies, speed=speed, blank=blank, seed=hash(serial) & 0xFFFF)
        try:
            await mother.connect(host, port)
            log.info("simulated Mother %s connected to %s:%s with %d cookies", serial, host, port, cookies)
            tasks = [asyncio.create_task(mother.listen()), asyncio.create_task(mother.life())]
            done, pending = await asyncio.wait(tasks, timeout=duration or None, return_when=asyncio.FIRST_EXCEPTION)
            for task in pending:
                task.cancel()
            if duration:
                return
            for task in done:
                task.result()
        except (ConnectionError, ConnectionClosed, OSError, asyncio.IncompleteReadError) as exc:
            log.warning("connection lost (%s), retrying in 9 s", exc)
            await asyncio.sleep(9)
