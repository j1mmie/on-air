"""Pin placeholders. The fake RGBMatrix never looks at them."""


class _Pin:
    def __init__(self, name):
        self.name = name

    def __repr__(self):
        return f"<Pin {self.name}>"


def __getattr__(name):
    return _Pin(name)
