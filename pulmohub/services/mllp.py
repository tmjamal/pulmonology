"""Minimal MLLP client and asyncio server (HL7 v2 over TCP). FR-003, API-002."""
from __future__ import annotations

import asyncio
import socket
from typing import Callable

SB, EB, CR = b"\x0b", b"\x1c", b"\x0d"


def frame(msg: str | bytes) -> bytes:
    b = msg.encode("utf-8") if isinstance(msg, str) else msg
    return SB + b + EB + CR


def unframe(buf: bytes) -> bytes | None:
    s, e = buf.find(SB), buf.find(EB + CR)
    if s == -1 or e == -1 or e < s:
        return None
    return buf[s + 1:e]


def send(host: str, port: int, msg: str, timeout: float = 10.0) -> str:
    """Send one message and return the ACK text. Raises on timeout or connection failure."""
    with socket.create_connection((host, port), timeout=timeout) as s:
        s.sendall(frame(msg))
        buf = b""
        while True:
            chunk = s.recv(4096)
            if not chunk:
                raise ConnectionError("connection closed before ACK")
            buf += chunk
            body = unframe(buf)
            if body is not None:
                return body.decode("utf-8", "replace")


async def serve(host: str, port: int, handler: Callable[[bytes], str]) -> asyncio.AbstractServer:
    """handler(raw_message_bytes) -> ACK text. Runs the handler in a thread so DB work does not block the loop."""
    async def _client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        buf = b""
        try:
            while True:
                chunk = await reader.read(65536)
                if not chunk:
                    break
                buf += chunk
                while True:
                    body = unframe(buf)
                    if body is None:
                        break
                    end = buf.find(EB + CR) + 2
                    buf = buf[end:]
                    ack = await asyncio.to_thread(handler, body)
                    writer.write(frame(ack))
                    await writer.drain()
        finally:
            writer.close()
    return await asyncio.start_server(_client, host, port)
