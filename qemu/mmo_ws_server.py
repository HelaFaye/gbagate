#!/usr/bin/env python3
"""A small raw-WebSocket front end for qemu/mmo_server.py.

This is an integration/test gateway, not a production MMO deployment. It reuses
the existing server's collision, interest and relay-facing protocol logic, but
adapts its TCP byte stream to one binary WebSocket message per SLIP frame.

Run locally:
    python3 -I qemu/mmo_ws_server.py --port 8765 --path /mmo

The default bind address is loopback. Put a separately managed TLS reverse
proxy in front when testing a board configured with wss://. There is no app
authentication, player identity proof, persistence, rate limiting or production
scaling in this harness.
"""
import argparse
import base64
import hashlib
import select
import socket
import struct
import sys
import time

HERE = __import__("os").path.dirname(__import__("os").path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import mmo_net as N  # noqa: E402
import mmo_server as MS  # noqa: E402

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_HTTP = 8192
MAX_MESSAGE = 4096
IO_TIMEOUT = 2.0


class WebSocketProtocolError(Exception):
    """Malformed or unsupported WebSocket framing."""


class WebSocketStream:
    """A socket-like stream view over RFC 6455 binary WebSocket messages.

    The existing MMO server consumes and sends SLIP bytes. This adapter
    concatenates incoming binary message payloads into that byte stream and
    wraps each outgoing sendall() in a single unmasked binary WebSocket frame.
    """

    def __init__(self, sock):
        self.sock = sock
        self.sock.setblocking(False)
        self.raw = bytearray()
        self.ready = bytearray()
        self.fragment = None
        self.fragment_opcode = None
        self.closed = False

    def fileno(self):
        return self.sock.fileno()

    @classmethod
    def accept(cls, sock, expected_path="/mmo", timeout=5.0):
        """Perform a bounded server handshake and return a nonblocking stream."""
        sock.settimeout(timeout)
        request = bytearray()
        while not request.endswith(b"\r\n\r\n"):
            byte = sock.recv(1)
            if not byte:
                raise ConnectionError("peer closed during WebSocket handshake")
            request.extend(byte)
            if len(request) > MAX_HTTP:
                raise WebSocketProtocolError("HTTP upgrade header too large")

        try:
            lines = bytes(request[:-4]).decode("latin-1").split("\r\n")
            method, target, version = lines[0].split(" ", 2)
        except (UnicodeDecodeError, ValueError, IndexError) as exc:
            raise WebSocketProtocolError("malformed HTTP request line") from exc
        if method != "GET" or version not in ("HTTP/1.1",):
            raise WebSocketProtocolError("expected HTTP/1.1 GET")
        # Query parameters are allowed; the configured route is the path.
        path = target.split("?", 1)[0]
        if path != expected_path:
            raise WebSocketProtocolError("unexpected WebSocket path")

        headers = {}
        for line in lines[1:]:
            if ":" not in line:
                raise WebSocketProtocolError("malformed HTTP header")
            name, value = line.split(":", 1)
            headers[name.strip().lower()] = value.strip()

        connection = {v.strip().lower() for v in headers.get("connection", "").split(",")}
        if headers.get("upgrade", "").lower() != "websocket" or "upgrade" not in connection:
            raise WebSocketProtocolError("missing WebSocket upgrade headers")
        if headers.get("sec-websocket-version") != "13":
            raise WebSocketProtocolError("unsupported WebSocket version")
        key = headers.get("sec-websocket-key", "")
        try:
            decoded_key = base64.b64decode(key, validate=True)
        except (ValueError, TypeError) as exc:
            raise WebSocketProtocolError("invalid Sec-WebSocket-Key") from exc
        if len(decoded_key) != 16:
            raise WebSocketProtocolError("Sec-WebSocket-Key must decode to 16 bytes")

        accept = base64.b64encode(hashlib.sha1((key + GUID).encode("ascii")).digest()).decode("ascii")
        response = (
            "HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            "Sec-WebSocket-Accept: %s\r\n"
            "\r\n" % accept
        )
        sock.sendall(response.encode("ascii"))
        return cls(sock)

    def _send_frame(self, opcode, payload):
        payload = bytes(payload)
        head = bytearray([0x80 | (opcode & 0x0F)])
        if len(payload) < 126:
            head.append(len(payload))
        elif len(payload) <= 0xFFFF:
            head.append(126)
            head.extend(struct.pack("!H", len(payload)))
        else:
            head.append(127)
            head.extend(struct.pack("!Q", len(payload)))
        # Server frames are never masked.
        old_timeout = self.sock.gettimeout()
        try:
            self.sock.settimeout(IO_TIMEOUT)
            self.sock.sendall(bytes(head) + payload)
        finally:
            self.sock.settimeout(old_timeout)

    def sendall(self, data):
        if self.closed:
            raise ConnectionError("WebSocket is closed")
        self._send_frame(0x2, data)

    def _fail(self):
        if not self.closed:
            try:
                self._send_frame(0x8, struct.pack("!H", 1002))
            except OSError:
                pass
        self.closed = True

    def _parse_frames(self):
        while not self.closed:
            if len(self.raw) < 2:
                return
            first, second = self.raw[0], self.raw[1]
            fin = bool(first & 0x80)
            opcode = first & 0x0F
            masked = bool(second & 0x80)
            length = second & 0x7F
            if first & 0x70 or not masked:
                self._fail()
                return
            offset = 2
            if length == 126:
                if len(self.raw) < offset + 2:
                    return
                length = struct.unpack("!H", self.raw[offset:offset + 2])[0]
                offset += 2
            elif length == 127:
                if len(self.raw) < offset + 8:
                    return
                length = struct.unpack("!Q", self.raw[offset:offset + 8])[0]
                offset += 8
                if length & (1 << 63):
                    self._fail()
                    return
            if length > MAX_MESSAGE or ((opcode & 0x08) and (not fin or length > 125)):
                self._fail()
                return
            if len(self.raw) < offset + 4 + length:
                return
            mask = self.raw[offset:offset + 4]
            offset += 4
            payload = bytearray(self.raw[offset:offset + length])
            del self.raw[:offset + length]
            for i in range(length):
                payload[i] ^= mask[i & 3]
            payload = bytes(payload)

            if opcode == 0x8:  # close
                try:
                    self._send_frame(0x8, payload[:125])
                except OSError:
                    pass
                self.closed = True
                return
            if opcode == 0x9:  # ping
                self._send_frame(0xA, payload)
                continue
            if opcode == 0xA:  # pong
                continue

            if opcode in (0x1, 0x2):
                if self.fragment is not None:
                    self._fail()
                    return
                if fin:
                    if opcode == 0x2:
                        self.ready.extend(payload)
                else:
                    self.fragment = bytearray(payload)
                    self.fragment_opcode = opcode
                continue

            if opcode == 0x0:  # continuation
                if self.fragment is None:
                    self._fail()
                    return
                self.fragment.extend(payload)
                if len(self.fragment) > MAX_MESSAGE:
                    self._fail()
                    return
                if fin:
                    if self.fragment_opcode == 0x2:
                        self.ready.extend(self.fragment)
                    self.fragment = None
                    self.fragment_opcode = None
                continue

            self._fail()
            return

    def recv(self, size):
        if size <= 0:
            return b""
        if self.ready:
            out = bytes(self.ready[:size])
            del self.ready[:size]
            return out
        if self.closed:
            return b""
        try:
            data = self.sock.recv(8192)
        except BlockingIOError:
            raise
        if not data:
            self.closed = True
            return b""
        self.raw.extend(data)
        self._parse_frames()
        if self.ready:
            out = bytes(self.ready[:size])
            del self.ready[:size]
            return out
        return b""

    def close(self):
        self.closed = True
        self.sock.close()


class Gateway(MS.Server):
    """Accept WebSocket boards and feed their decoded SLIP streams to Server."""

    def __init__(self, host="127.0.0.1", port=8765, path="/mmo", **server_args):
        super().__init__(**server_args)
        self.path = path
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind((host, port))
        self.listener.listen(16)
        self.listener.setblocking(False)
        self.address = self.listener.getsockname()

    def _accept_ready(self):
        while True:
            try:
                sock, address = self.listener.accept()
            except BlockingIOError:
                return
            try:
                stream = WebSocketStream.accept(sock, self.path)
            except (ConnectionError, OSError, WebSocketProtocolError) as exc:
                print("rejected WebSocket %s: %s" % (address, exc), file=sys.stderr)
                sock.close()
                continue

            # Reuse a vacated player slot; do not grow pid beyond the codec's
            # 16-player table when a test client reconnects.
            slot = next((i for i, b in enumerate(self.boards) if b.sock is None), len(self.boards))
            if slot >= self.maxp:
                stream._send_frame(0x8, struct.pack("!H", 1008))
                stream.close()
                continue
            board = MS.Board(stream, slot)
            if slot == len(self.boards):
                self.boards.append(board)
            else:
                self.boards[slot] = board
            print("WebSocket board %d connected from %s" % (slot, address[0]))

    def poll(self, timeout=0.0):
        ready, _, _ = select.select([self.listener], [], [], timeout)
        if ready:
            self._accept_ready()
        super().poll(0.0)

        for board in self.boards:
            stream = board.sock
            if stream is not None and stream.closed:
                self.drop(board)
                stream.close()
                board.sock = None
                print("WebSocket board %d disconnected" % board.pid)

    def close(self):
        self.listener.close()
        for board in self.boards:
            if board.sock is not None:
                board.sock.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1",
                        help="bind address (default: loopback only)")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--path", default="/mmo")
    parser.add_argument("--view", action="store_true")
    parser.add_argument("--max-players", type=int, default=16)
    args = parser.parse_args()
    if args.port < 1 or args.port > 65535 or not args.path.startswith("/"):
        parser.error("port must be 1..65535 and path must start with /")

    server = Gateway(args.host, args.port, args.path, maxp=args.max_players,
                     view=args.view, log=lambda *items: print(*items))
    print("MMO v1 test WebSocket server on ws://%s:%d%s" %
          (server.address[0], server.address[1], args.path))
    print("loopback/test gateway only; put a managed TLS proxy in front of wss://")
    try:
        while True:
            server.poll(0.1)
    except KeyboardInterrupt:
        pass
    finally:
        server.close()


if __name__ == "__main__":
    main()
