# publish.py - loaf publish: a temporary loopback tunnel to a port inside the running MS-SWIFT web UI container.
"""Forward a host port to localhost in a running container, one docker exec per connection, until interrupted.

Nothing is recreated and no network changes: a service that listens only on the container's localhost is reachable too.
"""

from __future__ import annotations

import socketserver
import subprocess

from . import config, training


TARGETS = {"swift": training.UI_SERVICE}
# The web UI's own port stays behind its sign-in gate.
GATED_PORT = 7860

# Runs in the container: copies stdin to the port and the port to stdout.
RELAY = """
import os, socket, sys, threading
port = int(sys.argv[1])
try:
    peer = socket.create_connection(("localhost", port))
except OSError as exc:
    sys.exit(f"No answer on port {port} in the container: {exc}")
def send():
    try:
        while data := os.read(0, 65536):
            peer.sendall(data)
        peer.shutdown(socket.SHUT_WR)
    except OSError:
        pass
threading.Thread(target=send, daemon=True).start()
try:
    while data := peer.recv(65536):
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()
except OSError:
    pass
os._exit(0)
"""


# Parse HOST_PORT:CONTAINER_PORT; raise ValueError for anything else and for the gated port.
def parse_ports(text: str) -> tuple[int, int]:
    host, separator, container = text.partition(":")
    if not separator:
        raise ValueError(f"{text!r}: expected HOST_PORT:CONTAINER_PORT, such as 6006:6006")
    ports = config.port_value(host), config.port_value(container)
    if ports[1] == GATED_PORT:
        raise ValueError(f"container port {GATED_PORT} is the web UI itself, which only its sign-in gate publishes")
    return ports


# The listening tunnel. Every connection becomes one docker exec with the socket as its stdin and stdout.
class Tunnel(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, container: str, host_port: int, container_port: int):
        self.command = ["docker", "exec", "-i", container, "python3", "-c", RELAY, str(container_port)]
        super().__init__(("127.0.0.1", host_port), Connection)


class Connection(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        subprocess.run(self.server.command, stdin=self.request, stdout=self.request, check=False)
