#!/usr/bin/env python3
"""Protocol tests for qemu/mmo_ws_server.py; stdlib only."""
import base64
import select
import socket
import sys
import time
import unittest

HERE = __import__("os").path.dirname(__import__("os").path.abspath(__file__))
sys.path.insert(0, HERE)

import mmo_net as N  # noqa: E402
import mmo_server as MS  # noqa: E402
from mmo_ws_server import Gateway, WebSocketStream  # noqa: E402


def client_frame(opcode, payload=b"", fin=True, mask=b"\x11\x22\x33\x44"):
    payload = bytes(payload)
    first = (0x80 if fin else 0) | opcode
    size = len(payload)
    head = bytearray([first])
    if size < 126:
        head.append(0x80 | size)
    elif size <= 0xFFFF:
        head.append(0x80 | 126)
        head.extend(size.to_bytes(2, "big"))
    else:
        head.append(0x80 | 127)
        head.extend(size.to_bytes(8, "big"))
    head.extend(mask)
    head.extend(b ^ mask[i & 3] for i, b in enumerate(payload))
    return bytes(head)


def read_exact(sock, count):
    data = bytearray()
    while len(data) < count:
        part = sock.recv(count - len(data))
        if not part:
            raise AssertionError("peer closed before a complete frame")
        data.extend(part)
    return bytes(data)


def read_stream_exact(stream, count, timeout=2.0):
    """Read a decoded WebSocket payload despite short nonblocking socket reads."""
    data = bytearray()
    deadline = time.monotonic() + timeout
    while len(data) < count:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise AssertionError("timed out waiting for a complete WebSocket payload")
        readable, _, _ = select.select([stream], [], [], remaining)
        if not readable:
            raise AssertionError("timed out waiting for readable WebSocket bytes")
        try:
            part = stream.recv(count - len(data))
        except BlockingIOError:
            continue
        if part:
            data.extend(part)
    return bytes(data)


def read_server_frame(sock):
    first, second = read_exact(sock, 2)
    if second & 0x80:
        raise AssertionError("server frames must not be masked")
    size = second & 0x7F
    if size == 126:
        size = int.from_bytes(read_exact(sock, 2), "big")
    elif size == 127:
        size = int.from_bytes(read_exact(sock, 8), "big")
    return first & 0x0F, read_exact(sock, size)


def handshake_request(path="/mmo"):
    key = base64.b64encode(b"0123456789abcdef").decode("ascii")
    request = (
        "GET %s HTTP/1.1\r\n"
        "Host: localhost\r\n"
        "Upgrade: websocket\r\n"
        "Connection: keep-alive, Upgrade\r\n"
        "Sec-WebSocket-Version: 13\r\n"
        "Sec-WebSocket-Key: %s\r\n"
        "\r\n" % (path, key)
    )
    return request.encode("ascii")


class WebSocketGatewayTests(unittest.TestCase):
    def test_handshake_binary_fragmentation_and_ping(self):
        server_sock, client_sock = socket.socketpair()
        try:
            client_sock.sendall(handshake_request())
            stream = WebSocketStream.accept(server_sock, "/mmo")
            response = client_sock.recv(2048).decode("latin-1")
            self.assertIn("101 Switching Protocols", response)
            self.assertIn("Sec-WebSocket-Accept:", response)

            hello = N.encode(N.HELLO, version=1)
            client_sock.sendall(client_frame(0x2, hello[:4], fin=False))
            client_sock.sendall(client_frame(0x0, hello[4:], fin=True))
            self.assertEqual(stream.recv(4096), hello)

            client_sock.sendall(client_frame(0x9, b"probe"))
            self.assertEqual(stream.recv(4096), b"")
            opcode, payload = read_server_frame(client_sock)
            self.assertEqual((opcode, payload), (0xA, b"probe"))

            welcome = N.encode(N.WELCOME, pid=3, maxp=16)
            stream.sendall(welcome)
            opcode, payload = read_server_frame(client_sock)
            self.assertEqual(opcode, 0x2)
            self.assertEqual(payload, welcome)
        finally:
            client_sock.close()
            server_sock.close()


    def test_coalesced_frames_leave_unread_bytes_visible_to_select(self):
        server_sock, client_sock = socket.socketpair()
        stream = WebSocketStream(server_sock)
        payload = b"x" * 3000
        try:
            client_sock.sendall(client_frame(0x2, payload) + client_frame(0x2, payload))
            self.assertEqual(read_stream_exact(stream, len(payload)), payload)
            readable, _, _ = select.select([stream], [], [], 0)
            self.assertTrue(readable, "remaining frame bytes must stay visible to select")
            self.assertEqual(read_stream_exact(stream, len(payload)), payload)
        finally:
            client_sock.close()
            stream.close()

    def test_existing_mmo_server_consumes_websocket_stream(self):
        server_sock, client_sock = socket.socketpair()
        stream = WebSocketStream(server_sock)
        server = MS.Server()
        board = MS.Board(stream, 0)
        server.boards.append(board)
        try:
            client_sock.sendall(client_frame(0x2, N.encode(N.HELLO, version=1)))
            server.poll(0.2)
            opcode, payload = read_server_frame(client_sock)
            self.assertEqual(opcode, 0x2)
            decoded = N.Reader().feed(payload)
            self.assertEqual(decoded[0][0], N.WELCOME)
            self.assertEqual(decoded[0][1]["pid"], 0)

            state = N.State(0, 9, 12, 13, 3, 0, 1)
            client_sock.sendall(client_frame(0x2, N.encode(N.STATE, state=state)))
            server.poll(0.2)
            self.assertEqual(board.state, state)
            self.assertTrue(board.welcomed)
        finally:
            client_sock.close()
            stream.close()

    def test_gateway_accepts_path_and_replies_with_welcome(self):
        gateway = Gateway("127.0.0.1", 0, "/mmo")
        client_sock = socket.create_connection(gateway.address, timeout=2)
        client_sock.settimeout(2)
        try:
            client_sock.sendall(handshake_request("/mmo?token=test"))
            gateway.poll(0.2)
            response = client_sock.recv(2048).decode("latin-1")
            self.assertIn("101 Switching Protocols", response)

            client_sock.sendall(client_frame(0x2, N.encode(N.HELLO, version=1)))
            gateway.poll(0.2)
            opcode, payload = read_server_frame(client_sock)
            self.assertEqual(opcode, 0x2)
            decoded = N.Reader().feed(payload)
            self.assertEqual(decoded[0][0], N.WELCOME)
            self.assertEqual(decoded[0][1]["pid"], 0)
            self.assertTrue(gateway.boards[0].welcomed)
        finally:
            client_sock.close()
            gateway.poll(0.1)
            gateway.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
