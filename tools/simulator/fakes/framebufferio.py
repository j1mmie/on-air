"""FramebufferDisplay that renders into a PIL image instead of lighting LEDs.

Every refresh() is handed to the callback installed by the harness, so the
simulator sees exactly the frames the device would push.
"""

_on_refresh = None


def set_refresh_hook(callback):
    global _on_refresh
    _on_refresh = callback


class FramebufferDisplay:
    def __init__(self, framebuffer, *, auto_refresh=False, **kwargs):
        self.width = framebuffer.width
        self.height = framebuffer.height
        self.auto_refresh = auto_refresh
        self.root_group = None
        self.refresh_count = 0

    def refresh(self, **kwargs):
        self.refresh_count += 1
        if _on_refresh is not None and self.root_group is not None:
            _on_refresh(self.root_group)
        return True
