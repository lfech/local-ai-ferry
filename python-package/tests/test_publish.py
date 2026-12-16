# tests/test_publish.py - loaf publish: port parsing, argument checks and the tunnel's relay.
"""Fast checks of the publish tunnel; the relay runs as a local process in place of docker exec."""

from contextlib import redirect_stderr
import io
import socket
import socketserver
import sys
import threading
import unittest

from loaf import cli, publish


# Answers only after the client's end of input, so that it also checks the half-closed connection.
class Echo(socketserver.StreamRequestHandler):
    def handle(self):
        self.wfile.write(b"got " + self.rfile.read())


class PublishTests(unittest.TestCase):
    # Serve in the background until the test ends.
    def serve(self, server):
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_address[1]

    # Two valid ports parse; other forms and the web UI's own port are refused.
    def test_ports(self):
        self.assertEqual(publish.parse_ports("16006:6006"), (16006, 6006))
        for text in ("6006", ":6006", "6006:", "0:6006", "6006:70000", "a:b", "1:2:3", "0.0.0.0:1:2", "7000:7860"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                publish.parse_ports(text)

    # Wrong arguments stop before any Docker call.
    def test_arguments(self):
        for arguments in ((), ("swift",), ("ollama", "1:2"), ("swift", "1:2", "3:4"), ("swift", "7000:7860"),
                          ("swift", "6006:6006", "--dry-run")):
            with self.subTest(arguments=arguments), redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as caught:
                cli.main(["publish", *arguments])
            self.assertEqual(caught.exception.code, 2)

    # Bytes pass both ways, unchanged, over parallel connections, and the tunnel listens on loopback only.
    def test_tunnel_relays_connections(self):
        port = self.serve(socketserver.ThreadingTCPServer(("127.0.0.1", 0), Echo))
        tunnel = publish.Tunnel("container", 0, port)
        self.assertEqual(tunnel.command[:4], ["docker", "exec", "-i", "container"])
        self.assertEqual(tunnel.server_address[0], "127.0.0.1")
        tunnel.command = [sys.executable, *tunnel.command[5:]]
        address = ("127.0.0.1", self.serve(tunnel))
        data = bytes(range(256)) * 2000
        with socket.create_connection(address, timeout=20) as first, \
                socket.create_connection(address, timeout=20) as second:
            for client in (second, first):
                client.sendall(data)
                client.shutdown(socket.SHUT_WR)
                with client.makefile("rb") as reply:
                    self.assertEqual(reply.read(), b"got " + data)


if __name__ == "__main__":
    unittest.main()
