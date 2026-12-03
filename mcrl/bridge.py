"""Version 1 uses a four-byte network-order length and a UTF-8 JSON object."""
import json
import socket
import struct


class BridgeError(RuntimeError):
    pass


class Client:
    def __init__(self, port=47181):
        self.socket = socket.create_connection(("127.0.0.1", port), timeout=65)
        self.socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.reader = self.socket.makefile("rb")
        self.sequence = 0

    def request(self, op, **fields):
        self.sequence += 1
        self.last = dict(v=1, id=self.sequence, op=op, **fields)
        return self.exchange(self.last)

    def exchange(self, request):
        data = json.dumps(request, allow_nan=False).encode()
        self.socket.sendall(struct.pack("!I", len(data)) + data)
        header = self.reader.read(4)
        if len(header) != 4:
            raise ConnectionError("Minecraft closed the bridge")
        size, = struct.unpack("!I", header)
        if not 0 < size < 2**21:
            raise BridgeError("Invalid response size")
        payload = self.reader.read(size)
        if len(payload) != size:
            raise ConnectionError("Incomplete response")
        reply = json.loads(payload)
        if (reply["v"], reply["id"]) != (1, request["id"]):
            raise BridgeError("Response belongs to another request")
        if "error" in reply:
            raise BridgeError(reply["error"])
        return reply

    def close(self):
        self.reader.close()
        self.socket.close()
