"""Minimal socketpool stand-in."""

AF_INET = 2
SOCK_DGRAM = 2
SOCK_STREAM = 1


class SocketPool:
    def __init__(self, radio=None):
        self.radio = radio

    def socket(self, *args, **kwargs):
        raise OSError("fake socketpool: no real sockets in the simulator")

    def getaddrinfo(self, *args, **kwargs):
        raise OSError("fake socketpool: no DNS in the simulator")
