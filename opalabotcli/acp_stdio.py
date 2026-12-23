"""The ACP channel on stdin/stdout, kept apart from everything else in the process.

In ``opalabotcli acp`` the process's stdout is the JSON-RPC stream, one message
per line. Anything else written there -- a ``print`` deep in a library, a Rich
console, a command the agent runs that inherits the descriptor -- would be read
by the client as a broken message. stdin is the same in the other direction: a
child process that reads its inherited stdin would consume the client's
requests.

So the channel is moved off descriptors 0 and 1 before anything runs:

* descriptors 0 and 1 are duplicated to private descriptors that only the
  protocol streams use;
* descriptor 1 is then pointed at stderr, and descriptor 0 at the null device,
  so a child process (and any code writing to fd 1) talks to the log, not to
  the client;
* ``sys.stdout`` is pointed at stderr for Python code.

The SDK's own ``stdio_streams`` reads ``sys.stdin``/``sys.stdout`` when it is
called (and, on Windows, at every write), which is why the streams here are
built over the private descriptors instead. They use a reader thread and a
blocking writer, which behave the same on every platform.
"""

from __future__ import annotations

import asyncio
import os
import sys
import threading
from asyncio.streams import FlowControlMixin


class _WriterProtocol(FlowControlMixin):
    """What ``asyncio.StreamWriter`` needs from a protocol: drain and close."""

    def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
        super().__init__(loop=loop)
        self._closed: asyncio.Future[None] = loop.create_future()
        self._closed.add_done_callback(lambda future: None if future.cancelled() else future.exception())

    def connection_lost(self, exc: Exception | None) -> None:
        super().connection_lost(exc)
        if not self._closed.done():
            if exc is None:
                self._closed.set_result(None)
            else:
                self._closed.set_exception(exc)

    def _get_close_waiter(self, stream: asyncio.StreamWriter) -> asyncio.Future[None]:
        return self._closed


class _FileWriteTransport(asyncio.WriteTransport):
    """Writes each message to the private output descriptor and flushes it."""

    def __init__(self, handle, protocol: _WriterProtocol) -> None:
        super().__init__()
        self._handle = handle
        self._protocol = protocol
        self._closing = False
        self._lock = threading.Lock()

    def write(self, data: bytes) -> None:
        if self._closing:
            return
        try:
            with self._lock:
                self._handle.write(data)
                self._handle.flush()
        except (OSError, ValueError) as exc:
            # The client went away: report it as a lost connection.
            self._closing = True
            self._protocol.connection_lost(exc)

    def can_write_eof(self) -> bool:
        return False

    def is_closing(self) -> bool:
        return self._closing

    def close(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._protocol.connection_lost(None)

    def abort(self) -> None:
        self.close()

    def get_write_buffer_size(self) -> int:
        return 0


def isolate_protocol_channel() -> tuple:
    """Move the client's channel to private descriptors; return ``(input, output)`` files.

    Call once, before the agent starts. Afterwards descriptor 1 and
    ``sys.stdout`` write to stderr, and descriptor 0 reads nothing.
    """
    protocol_in = os.fdopen(os.dup(0), "rb", buffering=0)
    protocol_out = os.fdopen(os.dup(1), "wb", buffering=0)
    sys.stdout.flush()
    os.dup2(2, 1)
    null = os.open(os.devnull, os.O_RDONLY)
    try:
        os.dup2(null, 0)
    finally:
        os.close(null)
    sys.stdout = sys.stderr
    return protocol_in, protocol_out


async def open_protocol_streams(protocol_in, protocol_out, *, limit: int) -> tuple:
    """``(writer, reader)`` over the private descriptors, in the order ``run_agent`` takes them."""
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader(limit=limit)

    def deliver(callback, *args) -> bool:
        try:
            loop.call_soon_threadsafe(callback, *args)
            return True
        except RuntimeError:
            # The loop is gone: nobody is reading any more.
            return False

    def feed() -> None:
        try:
            while True:
                line = protocol_in.readline()
                if not line or not deliver(reader.feed_data, line):
                    break
        except (OSError, ValueError):
            pass
        finally:
            deliver(reader.feed_eof)

    threading.Thread(target=feed, name="opalabotcli-acp-reader", daemon=True).start()
    protocol = _WriterProtocol(loop)
    transport = _FileWriteTransport(protocol_out, protocol)
    writer = asyncio.StreamWriter(transport, protocol, None, loop)
    return writer, reader
