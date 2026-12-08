"""Peer-to-peer sync over the local network.

* **Discovery**: every few seconds each node broadcasts ``{tag, replica, port}`` over UDP. Nodes with the
  same workspace tag connect to each other (the lower replica id dials, so each pair has one connection).
* **Sync**: over TCP, both sides send ``hello`` with their version vector, then each sends the changes the
  other is missing. After that, new changes are pushed as they happen and forwarded to the other peers,
  so a chain of devices converges too. All frames are sealed with the workspace key (see ``crypto.py``).
"""
from __future__ import annotations

import json
import socket
import struct
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from .crypto import AuthError, Channel
from .workspace import Change, Workspace

DISCOVERY_PORT = 47811
MAGIC = b"SPAD1"
CHUNK = 2000


@dataclass
class Peer:
    sock: socket.socket
    address: str
    outgoing: bool
    replica: str = ""
    name: str = ""
    connected_at: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)
    sent: int = 0
    received: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)


class SyncNode:
    def __init__(self, ws: Workspace, channel: Channel, port: int = 0, discovery: bool = True,
                 discovery_port: int = DISCOVERY_PORT, on_event: Callable[[str, str], None] | None = None):
        self.ws = ws
        self.channel = channel
        self.port = port
        self.discovery = discovery
        self.discovery_port = discovery_port
        self.on_event = on_event or (lambda kind, text: None)
        self.peers: dict[int, Peer] = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._server: socket.socket | None = None
        self._udp: socket.socket | None = None
        self._source = threading.local()
        ws.subscribe(self._on_changes)

    # ---- lifecycle -----------------------------------------------------------------------
    def start(self) -> int:
        self._server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server.bind(("0.0.0.0", self.port))
        self._server.listen(8)
        self._server.settimeout(0.5)
        self.port = self._server.getsockname()[1]
        self._spawn(self._accept_loop)
        if self.discovery:
            self._start_discovery()
        self.on_event("info", f"Listening on port {self.port}")
        return self.port

    def stop(self) -> None:
        self._stop.set()
        for s in (self._server, self._udp):
            if s is not None:
                try:
                    s.close()
                except OSError:
                    pass
        with self._lock:
            peers = list(self.peers.values())
        for p in peers:
            try:
                p.sock.close()
            except OSError:
                pass
        for t in self._threads:
            t.join(timeout=2)

    def _spawn(self, fn, *args) -> None:
        t = threading.Thread(target=fn, args=args, daemon=True)
        t.start()
        self._threads.append(t)

    # ---- connections -----------------------------------------------------------------------
    def connect(self, host: str, port: int) -> None:
        sock = socket.create_connection((host, port), timeout=5)
        self._start_peer(sock, f"{host}:{port}", outgoing=True)

    def _accept_loop(self) -> None:
        assert self._server is not None
        while not self._stop.is_set():
            try:
                sock, addr = self._server.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            self._start_peer(sock, f"{addr[0]}:{addr[1]}", outgoing=False)

    def _start_peer(self, sock: socket.socket, address: str, outgoing: bool) -> None:
        sock.settimeout(None)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        peer = Peer(sock, address, outgoing)
        with self._lock:
            self.peers[id(peer)] = peer
        self._send(peer, {"type": "hello", "replica": self.ws.replica, "name": self.ws.name, "vv": self.ws.version_vector()})
        self._spawn(self._read_loop, peer)

    def _send(self, peer: Peer, obj) -> bool:
        blob = self.channel.seal(obj)
        try:
            with peer.lock:
                peer.sock.sendall(struct.pack(">I", len(blob)) + blob)
            return True
        except OSError:
            self._drop(peer, "connection lost")
            return False

    def _recv_exact(self, sock: socket.socket, n: int) -> bytes | None:
        buf = b""
        while len(buf) < n:
            chunk = sock.recv(n - len(buf))
            if not chunk:
                return None
            buf += chunk
        return buf

    def _read_loop(self, peer: Peer) -> None:
        try:
            while not self._stop.is_set():
                head = self._recv_exact(peer.sock, 4)
                if head is None:
                    break
                (size,) = struct.unpack(">I", head)
                if size > 64 * 1024 * 1024:
                    raise AuthError("frame too large")
                blob = self._recv_exact(peer.sock, size)
                if blob is None:
                    break
                self._handle(peer, self.channel.open(blob))
        except AuthError as e:
            self.on_event("error", f"Rejected {peer.address}: {e}")
        except (OSError, ValueError, KeyError, json.JSONDecodeError) as e:
            if not self._stop.is_set():
                self.on_event("warning", f"{peer.address}: {e}")
        self._drop(peer, "disconnected")

    def _drop(self, peer: Peer, why: str) -> None:
        with self._lock:
            known = self.peers.pop(id(peer), None)
        if known is not None:
            try:
                peer.sock.close()
            except OSError:
                pass
            if not self._stop.is_set():
                self.on_event("peer", f"{peer.name or peer.address} {why}")

    def _handle(self, peer: Peer, msg: dict) -> None:
        peer.last_seen = time.time()
        kind = msg.get("type")
        if kind == "hello":
            peer.replica = str(msg["replica"])
            peer.name = str(msg.get("name", ""))
            if peer.replica == self.ws.replica:
                self._drop(peer, "is this device")
                return
            with self._lock:
                dupes = [p for p in self.peers.values() if p is not peer and p.replica == peer.replica]
            if dupes:
                self._drop(peer, "already connected")
                return
            self.ws.names[peer.replica] = peer.name
            self.on_event("peer", f"Connected to {peer.name} ({peer.address})")
            missing = self.ws.changes_since(msg.get("vv", {}))
            for i in range(0, len(missing), CHUNK):
                part = missing[i:i + CHUNK]
                if self._send(peer, {"type": "changes", "items": [c.to_json() for c in part]}):
                    peer.sent += len(part)
        elif kind == "changes":
            items = [Change.from_json(d) for d in msg.get("items", [])]
            self._source.peer = peer
            try:
                applied = self.ws.receive(items)
            finally:
                self._source.peer = None
            peer.received += len(applied)
            if applied:
                self.on_event("sync", f"{len(applied)} change(s) from {peer.name or peer.address}")
        elif kind == "ping":
            pass

    def _on_changes(self, changes: list[Change], remote: bool) -> None:
        """Pushes newly applied changes to every peer (except the one they came from)."""
        source = getattr(self._source, "peer", None)
        with self._lock:
            targets = [p for p in self.peers.values() if p is not source and p.replica]
        payload = {"type": "changes", "items": [c.to_json() for c in changes]}
        for p in targets:
            if self._send(p, payload):
                p.sent += len(changes)

    def peer_list(self) -> list[Peer]:
        with self._lock:
            return [p for p in self.peers.values() if p.replica]

    # ---- discovery -----------------------------------------------------------------------------
    def _start_discovery(self) -> None:
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        udp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            try:
                udp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except OSError:
                pass
        udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        try:
            udp.bind(("", self.discovery_port))
        except OSError as e:
            self.on_event("warning", f"Discovery unavailable ({e}); connect manually instead")
            udp.close()
            return
        udp.settimeout(0.5)
        self._udp = udp
        self._spawn(self._announce_loop)
        self._spawn(self._listen_loop)

    def _announce_loop(self) -> None:
        msg = MAGIC + json.dumps({"tag": self.channel.tag, "replica": self.ws.replica, "port": self.port}).encode()
        while not self._stop.is_set():
            try:
                assert self._udp is not None
                self._udp.sendto(msg, ("255.255.255.255", self.discovery_port))
            except OSError:
                pass
            self._stop.wait(3)

    def _listen_loop(self) -> None:
        while not self._stop.is_set():
            try:
                assert self._udp is not None
                data, addr = self._udp.recvfrom(2048)
            except TimeoutError:
                continue
            except OSError:
                break
            if not data.startswith(MAGIC):
                continue
            try:
                info = json.loads(data[len(MAGIC):])
            except ValueError:
                continue
            replica = str(info.get("replica", ""))
            if info.get("tag") != self.channel.tag or not replica or replica <= self.ws.replica:
                continue  # different workspace, ourselves, or the other side dials
            if any(p.replica == replica for p in self.peer_list()):
                continue
            try:
                self.connect(addr[0], int(info["port"]))
            except OSError as e:
                self.on_event("warning", f"Could not reach {addr[0]}: {e}")
