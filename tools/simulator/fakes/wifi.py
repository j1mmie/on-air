"""Fake wifi radio: connects instantly, stays connected."""


class _IPv4:
    def __init__(self, value="192.168.1.50"):
        self._value = value

    def __str__(self):
        return self._value


class _Radio:
    def __init__(self):
        self.connected = False
        self.ipv4_address = None
        self.fail_times = 0  # set >0 to make the first N connects raise

    def connect(self, ssid, password, **kwargs):
        if self.fail_times > 0:
            self.fail_times -= 1
            raise ConnectionError("fake wifi: no network")
        self.connected = True
        self.ipv4_address = _IPv4()


radio = _Radio()
