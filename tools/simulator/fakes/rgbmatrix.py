"""Stand-in for the RGBMatrix framebuffer: records its size and nothing else."""


class RGBMatrix:
    def __init__(self, *, width=64, height=32, bit_depth=4, **kwargs):
        self.width = width
        self.height = height
        self.bit_depth = bit_depth
