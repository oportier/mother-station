"""Minimal WebSocket (RFC 6455 / hybi-08) framing over asyncio streams.

The Mother speaks an early WebSocket dialect (Sec-WebSocket-Version: 8). Its frames are masked with
an all-zero key and always use a 16-bit length. Text frames are all it needs.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import struct

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

OP_CONTINUATION, OP_TEXT, OP_BINARY, OP_CLOSE, OP_PING, OP_PONG = 0x0, 0x1, 0x2, 0x8, 0x9, 0xA
MAX_MESSAGE = 1 << 20   # 1 MiB is far more than a Mother ever sends


class ConnectionClosed(Exception):
    pass


def accept_key(client_key: str) -> str:
    return base64.b64encode(hashlib.sha1((client_key + GUID).encode()).digest()).decode()


def handshake_response(client_key: str) -> bytes:
    return ("HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept_key(client_key)}\r\n\r\n").encode()


def encode_frame(payload: bytes | str, opcode: int = OP_TEXT, mask: bytes | None = None) -> bytes:
    """Build one final frame. Servers send unmasked frames; pass `mask` to act as a client."""
    if isinstance(payload, str):
        payload = payload.encode("utf-8")
    length = len(payload)
    head = bytes([0x80 | opcode])
    mask_bit = 0x80 if mask is not None else 0
    if length < 126:
        head += bytes([mask_bit | length])
    elif length < 65536:
        head += bytes([mask_bit | 126]) + struct.pack(">H", length)
    else:
        head += bytes([mask_bit | 127]) + struct.pack(">Q", length)
    if mask is not None:
        head += mask
        payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    return head + payload


async def read_frame(reader: asyncio.StreamReader) -> tuple[bool, int, bytes]:
    try:
        first, second = await reader.readexactly(2)
        length = second & 0x7F
        if length == 126:
            length = struct.unpack(">H", await reader.readexactly(2))[0]
        elif length == 127:
            length = struct.unpack(">Q", await reader.readexactly(8))[0]
        if length > MAX_MESSAGE:
            raise ConnectionClosed("frame too large")
        mask = await reader.readexactly(4) if second & 0x80 else None
        data = await reader.readexactly(length)
    except (asyncio.IncompleteReadError, ConnectionError) as exc:
        raise ConnectionClosed(str(exc)) from exc
    if mask and mask != b"\0\0\0\0":
        data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
    return bool(first & 0x80), first & 0x0F, data


class WebSocket:
    """A server-side WebSocket connection carrying text messages."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self.reader, self.writer = reader, writer
        self._send_lock = asyncio.Lock()
        peer = writer.get_extra_info("peername") or ("?", 0)
        self.remote_ip = peer[0]

    async def send(self, text: str) -> None:
        async with self._send_lock:
            self.writer.write(encode_frame(text))
            await self.writer.drain()

    async def receive(self) -> str:
        """Return the next complete text message; answers pings; raises ConnectionClosed at the end."""
        parts = b""
        while True:
            fin, opcode, data = await read_frame(self.reader)
            if opcode == OP_CLOSE:
                raise ConnectionClosed("closed by peer")
            if opcode == OP_PING:
                async with self._send_lock:
                    self.writer.write(encode_frame(data, OP_PONG))
                    await self.writer.drain()
                continue
            if opcode == OP_PONG:
                continue
            parts += data
            if len(parts) > MAX_MESSAGE:
                raise ConnectionClosed("message too large")
            if fin:
                return parts.decode("utf-8", errors="replace")

    async def close(self) -> None:
        try:
            self.writer.write(encode_frame(b"", OP_CLOSE))
            await self.writer.drain()
        except (OSError, RuntimeError):   # the network may already be gone (Errno 49 when a Mac leaves the Wi-Fi)
            pass
        self.writer.close()
