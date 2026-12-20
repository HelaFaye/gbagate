#!/usr/bin/env python3
"""WebSocket gateway for GB-Link GBA MMO + GBAGate MMO v1 presence.

The browser-facing GB-Link protocol remains authoritative for accounts and
gameplay. Text login/create commands and original binary ServerUpdate messages
are proxied to the configured GB-Link server unchanged. Only authenticated
login sessions open a second WebSocket to the MMO v1 presence service.

Default listener is loopback. Put it behind a managed TLS reverse proxy for
browser use over HTTPS. The MMO v1 service must not be directly exposed to
untrusted clients: this gateway is the session gate between GB-Link login and
the unauthenticated v1 presence protocol.
"""
import argparse
import asyncio
import base64
import hashlib
import ipaddress
import os
import ssl
import struct
import sys
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import mmo_net as N  # noqa: E402
from gblink_mmo_proto import (  # noqa: E402
    GbaMmoAdapter,
    ProtobufError,
    strip_remote_interaction,
)

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_HTTP_HEADERS = 8192
MAX_WS_MESSAGE = 4096
MAX_GBLINK_MESSAGE = 1024


class WebSocketError(ConnectionError):
    """WebSocket protocol or handshake error."""


class WebSocketPeer:
    """Minimal RFC 6455 text/binary peer; asyncio streams, standard library."""

    def __init__(self, reader, writer, *, client_role, expect_masked, max_message=MAX_WS_MESSAGE):
        self.reader = reader
        self.writer = writer
        self.client_role = bool(client_role)
        self.expect_masked = bool(expect_masked)
        self.max_message = int(max_message)
        self.closed = False
        self._transport_closed = False
        self._write_lock = asyncio.Lock()

    async def _send_frame(self, opcode, payload, *, fin=True):
        if self.closed:
            raise WebSocketError("WebSocket is closed")
        payload = bytes(payload)
        if opcode >= 8 and (not fin or len(payload) > 125):
            raise WebSocketError("invalid WebSocket control frame")
        first = (0x80 if fin else 0) | (opcode & 0x0F)
        mask_bit = 0x80 if self.client_role else 0
        length = len(payload)
        head = bytearray([first])
        if length < 126:
            head.append(mask_bit | length)
        elif length <= 0xFFFF:
            head.append(mask_bit | 126)
            head.extend(struct.pack("!H", length))
        else:
            head.append(mask_bit | 127)
            head.extend(struct.pack("!Q", length))
        if self.client_role:
            mask = os.urandom(4)
            head.extend(mask)
            payload = bytes(value ^ mask[i & 3] for i, value in enumerate(payload))
        async with self._write_lock:
            self.writer.write(bytes(head) + payload)
            await self.writer.drain()

    async def send_text(self, text):
        payload = bytes(text) if isinstance(text, (bytes, bytearray)) else str(text).encode("utf-8")
        await self._send_frame(0x1, payload)

    async def send_binary(self, payload):
        await self._send_frame(0x2, payload)

    async def send_pong(self, payload):
        await self._send_frame(0xA, payload)

    async def close(self, code=1000, reason=""):
        if not self.closed:
            data = struct.pack("!H", int(code)) + str(reason).encode("utf-8")[:123]
            try:
                await self._send_frame(0x8, data)
            except (OSError, WebSocketError):
                pass
        self.closed = True
        if not self._transport_closed:
            self._transport_closed = True
            self.writer.close()
            try:
                await self.writer.wait_closed()
            except OSError:
                pass

    async def read_message(self):
        """Return (opcode, payload); None means the peer closed."""
        fragments = None
        fragment_opcode = None
        while not self.closed:
            try:
                first, second = await self.reader.readexactly(2)
            except (asyncio.IncompleteReadError, ConnectionError):
                self.closed = True
                return None
            fin = bool(first & 0x80)
            opcode = first & 0x0F
            masked = bool(second & 0x80)
            length = second & 0x7F
            if first & 0x70 or masked != self.expect_masked:
                raise WebSocketError("invalid WebSocket reserved bits or masking")
            if length == 126:
                length = struct.unpack("!H", await self.reader.readexactly(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", await self.reader.readexactly(8))[0]
                if length & (1 << 63):
                    raise WebSocketError("invalid WebSocket 64-bit length")
            if opcode >= 8 and (not fin or length > 125):
                raise WebSocketError("invalid WebSocket control frame")
            if length > self.max_message:
                raise WebSocketError("WebSocket message exceeds configured limit")
            mask = await self.reader.readexactly(4) if masked else b""
            payload = await self.reader.readexactly(length)
            if masked:
                payload = bytes(value ^ mask[i & 3] for i, value in enumerate(payload))

            if opcode == 0x8:
                try:
                    await self._send_frame(0x8, payload[:125])
                except (OSError, WebSocketError):
                    pass
                self.closed = True
                return None
            if opcode == 0x9:
                await self.send_pong(payload)
                continue
            if opcode == 0xA:
                continue
            if opcode in (0x1, 0x2):
                if fragments is not None:
                    raise WebSocketError("new data frame during fragmented message")
                if fin:
                    return opcode, payload
                fragments = bytearray(payload)
                fragment_opcode = opcode
                continue
            if opcode == 0x0:
                if fragments is None:
                    raise WebSocketError("unexpected WebSocket continuation")
                fragments.extend(payload)
                if len(fragments) > self.max_message:
                    raise WebSocketError("fragmented WebSocket message exceeds limit")
                if fin:
                    result = (fragment_opcode, bytes(fragments))
                    fragments = None
                    fragment_opcode = None
                    return result
                continue
            raise WebSocketError("unsupported WebSocket opcode")
        return None


async def _read_http_headers(reader):
    try:
        data = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=5.0)
    except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError) as exc:
        raise WebSocketError("incomplete WebSocket HTTP handshake") from exc
    if len(data) > MAX_HTTP_HEADERS:
        raise WebSocketError("WebSocket HTTP headers too large")
    try:
        lines = data.decode("latin-1").split("\r\n")
        return lines
    except UnicodeDecodeError as exc:
        raise WebSocketError("invalid HTTP headers") from exc


def _header_map(lines):
    headers = {}
    for line in lines:
        if not line:
            continue
        if ":" not in line:
            raise WebSocketError("malformed HTTP header")
        key, value = line.split(":", 1)
        key = key.strip().lower()
        if key in headers:
            headers[key] += "," + value.strip()
        else:
            headers[key] = value.strip()
    return headers


async def accept_websocket(reader, writer, *, path, allowed_origins=(),
                          max_message=MAX_WS_MESSAGE):
    lines = await _read_http_headers(reader)
    try:
        method, target, version = lines[0].split(" ", 2)
    except (IndexError, ValueError) as exc:
        raise WebSocketError("malformed WebSocket request line") from exc
    if method != "GET" or version != "HTTP/1.1" or target.split("?", 1)[0] != path:
        raise WebSocketError("unexpected WebSocket request")
    headers = _header_map(lines[1:])
    connection = {value.strip().lower() for value in headers.get("connection", "").split(",")}
    if headers.get("upgrade", "").lower() != "websocket" or "upgrade" not in connection:
        raise WebSocketError("missing WebSocket upgrade headers")
    if headers.get("sec-websocket-version") != "13":
        raise WebSocketError("unsupported WebSocket version")
    key = headers.get("sec-websocket-key", "")
    try:
        decoded = base64.b64decode(key, validate=True)
    except (ValueError, TypeError) as exc:
        raise WebSocketError("invalid Sec-WebSocket-Key") from exc
    if len(decoded) != 16:
        raise WebSocketError("invalid Sec-WebSocket-Key length")
    origin = headers.get("origin")
    if allowed_origins and origin not in allowed_origins:
        raise WebSocketError("origin is not allowed")
    accept = base64.b64encode(hashlib.sha1((key + GUID).encode("ascii")).digest()).decode("ascii")
    writer.write((
        "HTTP/1.1 101 Switching Protocols\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        "Sec-WebSocket-Accept: %s\r\n\r\n" % accept
    ).encode("ascii"))
    await writer.drain()
    return WebSocketPeer(reader, writer, client_role=False,
                         expect_masked=True, max_message=max_message)


async def connect_websocket(url, *, max_message=MAX_WS_MESSAGE):
    parsed = urlsplit(url)
    if parsed.scheme not in ("ws", "wss") or not parsed.hostname:
        raise ValueError("WebSocket URL must use ws:// or wss:// and include a host")
    host = parsed.hostname
    port = parsed.port or (443 if parsed.scheme == "wss" else 80)
    tls = ssl.create_default_context() if parsed.scheme == "wss" else None
    reader, writer = await asyncio.wait_for(
        asyncio.open_connection(
            host, port, ssl=tls, server_hostname=host if tls else None
        ),
        timeout=8.0
    )
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    host_header = host
    if ":" in host:
        host_header = "[" + host + "]"
    if port != (443 if parsed.scheme == "wss" else 80):
        host_header += ":" + str(port)
    key = base64.b64encode(os.urandom(16)).decode("ascii")
    request = (
        "GET %s HTTP/1.1\r\n"
        "Host: %s\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        "Sec-WebSocket-Version: 13\r\n"
        "Sec-WebSocket-Key: %s\r\n\r\n" % (path, host_header, key)
    )
    writer.write(request.encode("ascii"))
    await writer.drain()
    try:
        lines = await _read_http_headers(reader)
        if not lines[0].startswith("HTTP/1.1 101 "):
            raise WebSocketError("upstream refused WebSocket upgrade")
        headers = _header_map(lines[1:])
        expected = base64.b64encode(hashlib.sha1((key + GUID).encode("ascii")).digest()).decode("ascii")
        if headers.get("sec-websocket-accept") != expected:
            raise WebSocketError("upstream WebSocket accept key mismatch")
        if headers.get("upgrade", "").lower() != "websocket":
            raise WebSocketError("upstream did not upgrade to WebSocket")
    except Exception:
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass
        raise
    return WebSocketPeer(reader, writer, client_role=True, expect_masked=False,
                         max_message=max_message)


def _is_loopback_host(host):
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class GblinkMmoGateway:
    """Proxy GB-Link's game WebSocket and attach authenticated MMO presence."""

    def __init__(self, listen_host, listen_port, path, gblink_url, mmo_url,
                 *, allowed_origins=(), max_clients=32, map_bindings=None):
        if not path.startswith("/"):
            raise ValueError("path must start with /")
        if not 1 <= int(max_clients) <= 254:
            raise ValueError("max_clients must be in the range 1..254")
        if not _is_loopback_host(listen_host) and not allowed_origins:
            raise ValueError("non-loopback listeners require at least one allowed Origin")
        for url in (gblink_url, mmo_url):
            parsed = urlsplit(url)
            if parsed.scheme == "ws" and not _is_loopback_host(parsed.hostname or ""):
                raise ValueError("cleartext ws:// is allowed only for loopback test endpoints")
        self.listen_host = listen_host
        self.listen_port = int(listen_port)
        self.path = path
        self.gblink_url = gblink_url
        self.mmo_url = mmo_url
        self.allowed_origins = tuple(allowed_origins)
        self.map_bindings = map_bindings
        self.semaphore = asyncio.Semaphore(max(1, int(max_clients)))
        self.server = None
        self.sessions = set()
        self._off_map_ids = set()

    @property
    def address(self):
        if self.server is None or not self.server.sockets:
            return None
        return self.server.sockets[0].getsockname()

    def _allocate_off_map_id(self):
        for value in range(1, 255):
            if value not in self._off_map_ids:
                self._off_map_ids.add(value)
                return value
        raise RuntimeError("no unique synthetic off-map ids remain")

    def _release_off_map_id(self, value):
        self._off_map_ids.discard(value)

    async def start(self):
        self.server = await asyncio.start_server(
            self._accept_client, self.listen_host, self.listen_port
        )
        return self.address

    async def serve_forever(self):
        if self.server is None:
            await self.start()
        async with self.server:
            await self.server.serve_forever()

    async def close(self):
        if self.server is not None:
            self.server.close()
            await self.server.wait_closed()
        sessions = list(self.sessions)
        for task in sessions:
            task.cancel()
        if sessions:
            await asyncio.gather(*sessions, return_exceptions=True)

    def _accept_client(self, reader, writer):
        task = asyncio.create_task(self._handle_client(reader, writer))
        self.sessions.add(task)
        task.add_done_callback(self.sessions.discard)

    async def _handle_client(self, reader, writer):
        client = None
        upstream = None
        presence = None
        presence_task = None
        session = None
        off_map_id = None
        upstream_task = None
        client_task = None
        try:
            async with self.semaphore:
                client = await accept_websocket(
                    reader, writer, path=self.path,
                    allowed_origins=self.allowed_origins,
                    max_message=MAX_GBLINK_MESSAGE
                )
                upstream = await connect_websocket(
                    self.gblink_url, max_message=MAX_GBLINK_MESSAGE
                )
                off_map_id = self._allocate_off_map_id()
                adapter = GbaMmoAdapter(
                    map_bindings=self.map_bindings, off_map_num=off_map_id
                )
                session = {
                    "client": client,
                    "upstream": upstream,
                    "adapter": adapter,
                    "presence": None,
                    "presence_task": None,
                    "authenticated": False,
                    "login_pending": False,
                    "closed": False,
                }
                client_task = asyncio.create_task(self._browser_to_game(session))
                upstream_task = asyncio.create_task(self._game_to_browser(session))
                done, pending = await asyncio.wait(
                    (client_task, upstream_task),
                    return_when=asyncio.FIRST_COMPLETED
                )
                for task in done:
                    try:
                        task.result()
                    except (ConnectionError, asyncio.IncompleteReadError, asyncio.CancelledError):
                        pass
                for task in pending:
                    task.cancel()
                await asyncio.gather(*pending, return_exceptions=True)
                presence = session["presence"]
                presence_task = session["presence_task"]
        except (WebSocketError, OSError, asyncio.TimeoutError, ValueError) as exc:
            print("GB-Link MMO gateway session rejected: %s" % exc, file=sys.stderr)
        finally:
            if session is not None:
                presence = session.get("presence")
                presence_task = session.get("presence_task")
            for task in (client_task, upstream_task, presence_task):
                if task is not None and not task.done():
                    task.cancel()
            pending_tasks = [task for task in (client_task, upstream_task, presence_task)
                             if task is not None]
            if pending_tasks:
                await asyncio.gather(*pending_tasks, return_exceptions=True)
            for peer in (presence, upstream, client):
                if peer is not None:
                    try:
                        await peer.close(1000)
                    except (OSError, WebSocketError):
                        pass
            if off_map_id is not None:
                self._release_off_map_id(off_map_id)
            if writer is not None and not writer.is_closing():
                writer.close()
                try:
                    await writer.wait_closed()
                except OSError:
                    pass

    async def _send_presence(self, session, payload):
        peer = session.get("presence")
        if peer is None:
            return
        try:
            await peer.send_binary(payload)
        except (OSError, ConnectionError, WebSocketError):
            # Presence is an optional side channel. A failed MMO endpoint must
            # never take down the original GB-Link game session.
            await self._close_presence(session)

    async def _open_presence(self, session):
        if session["presence"] is not None:
            return
        try:
            peer = await connect_websocket(self.mmo_url, max_message=MAX_WS_MESSAGE)
            await peer.send_binary(N.encode(N.HELLO, version=1))
            session["presence"] = peer
            task = asyncio.create_task(self._presence_to_adapter(session))
            session["presence_task"] = task
        except (OSError, WebSocketError, asyncio.TimeoutError, ValueError) as exc:
            # Presence is optional: preserve GB-Link gameplay if the presence
            # service is offline or not deployed yet.
            print("MMO presence unavailable: %s" % exc, file=sys.stderr)

    async def _close_presence(self, session):
        task = session.get("presence_task")
        session["presence_task"] = None
        if task is not None and task is not asyncio.current_task():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        peer = session.get("presence")
        session["presence"] = None
        if peer is not None:
            await peer.close(1000)

    async def _browser_to_game(self, session):
        while True:
            message = await session["client"].read_message()
            if message is None:
                return
            opcode, payload = message
            if opcode == 0x1:
                if payload.startswith(b"login~~"):
                    session["login_pending"] = True
                    session["authenticated"] = False
                    await self._close_presence(session)
                await session["upstream"].send_text(payload)
                continue

            outgoing = payload
            if session["authenticated"]:
                try:
                    outgoing = strip_remote_interaction(payload)
                    if not outgoing:
                        # A payload containing only a synthetic interaction
                        # id has no position or game action left to forward.
                        continue
                except ProtobufError:
                    # Malformed payloads are left to the original GB-Link
                    # server; do not let presence parsing change gameplay.
                    outgoing = payload
                else:
                    try:
                        state_frame = session["adapter"].handle_player_status(outgoing)
                        if state_frame is not None:
                            await self._send_presence(session, state_frame)
                    except ProtobufError:
                        # Keep the filtered bytes: synthetic ids must not
                        # reach GB-Link even if position parsing fails.
                        pass
            await session["upstream"].send_binary(outgoing)

    async def _game_to_browser(self, session):
        while True:
            message = await session["upstream"].read_message()
            if message is None:
                return
            opcode, payload = message
            if opcode == 0x1:
                if session["login_pending"]:
                    session["login_pending"] = False
                    if payload == b"success":
                        session["authenticated"] = True
                        await self._open_presence(session)
                    else:
                        session["authenticated"] = False
                        await self._close_presence(session)
                await session["client"].send_text(payload)
                continue

            additions = ()
            if session["authenticated"]:
                try:
                    state_frame, additions = session["adapter"].handle_server_update(payload)
                    if state_frame is not None:
                        await self._send_presence(session, state_frame)
                except ProtobufError:
                    additions = ()
            # Preserve every GB-Link game update byte-for-byte and deliver it
            # before additive presence state. Never merge/truncate game fields.
            await session["client"].send_binary(payload)
            for addition in additions:
                await session["client"].send_binary(addition)

    async def _presence_to_adapter(self, session):
        peer = session["presence"]
        try:
            while True:
                message = await peer.read_message()
                if message is None:
                    return
                opcode, payload = message
                if opcode == 0x2:
                    session["adapter"].handle_mmo_bytes(payload)
        except (OSError, WebSocketError, ProtobufError):
            return
        finally:
            if session.get("presence") is peer:
                session["presence"] = None
                if session.get("presence_task") is asyncio.current_task():
                    session["presence_task"] = None
                await peer.close(1000)


def _parse_map_binding(value):
    try:
        parts = [int(part, 0) for part in value.split(":")]
    except ValueError as exc:
        raise argparse.ArgumentTypeError("map binding values must be integers") from exc
    if len(parts) != 5:
        raise argparse.ArgumentTypeError(
            "map binding format is GBMAP:GROUP:NUMBER:X_OFFSET:Y_OFFSET"
        )
    game_map, group, number, offset_x, offset_y = parts
    if game_map not in (1, 2, 3) or not 0 <= group <= 255 or not 0 <= number <= 255:
        raise argparse.ArgumentTypeError("GB map must be 1..3 and MMO group/map must be bytes")
    return game_map, (group, number, offset_x, offset_y)


async def _main_async(args):
    bindings = None
    if args.map_binding:
        bindings = {}
        for game_map, binding in args.map_binding:
            if game_map in bindings:
                raise ValueError("each GB-Link map may have only one --map-binding")
            bindings[game_map] = binding
    gateway = GblinkMmoGateway(
        args.listen_host, args.listen_port, args.path,
        args.gblink_upstream, args.mmo_upstream,
        allowed_origins=args.allowed_origin,
        max_clients=args.max_clients,
        map_bindings=bindings
    )
    address = await gateway.start()
    print("GB-Link MMO gateway listening on %s:%d%s" %
          (address[0], address[1], args.path))
    print("GB-Link upstream: configured")
    print("MMO presence upstream: configured")
    print("loopback/dev service; use a managed TLS proxy for browser wss://")
    try:
        await gateway.serve_forever()
    finally:
        await gateway.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--listen-host", default="127.0.0.1")
    parser.add_argument("--listen-port", type=int, default=8766)
    parser.add_argument("--path", default="/gblink")
    parser.add_argument("--gblink-upstream", required=True,
                        help="existing GB-Link game WebSocket URL (normally wss://...)")
    parser.add_argument("--mmo-upstream", required=True,
                        help="MMO v1 presence WebSocket URL (ws:// loopback or wss://)")
    parser.add_argument("--allowed-origin", action="append", default=[],
                        help="exact browser Origin allowed; required for non-loopback binds")
    parser.add_argument("--max-clients", type=int, default=32)
    parser.add_argument(
        "--map-binding", action="append", type=_parse_map_binding, default=[],
        metavar="GBMAP:GROUP:NUMBER:X_OFFSET:Y_OFFSET",
        help="verified coordinate binding; repeat for GB-Link map ids 1, 2 and 3"
    )
    args = parser.parse_args()
    if not 1 <= args.listen_port <= 65535 or not 1 <= args.max_clients <= 254:
        parser.error("listen port must be 1..65535 and max clients must be 1..254")
    try:
        asyncio.run(_main_async(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
