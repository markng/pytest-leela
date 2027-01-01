"""Controllable cooperative timer; never starts a thread or waits."""


class ManualTimer:
    active = None
    instances = []

    def __init__(self, interval, callback):
        self.interval = interval
        self.callback = callback
        self.daemon = False
        self.started = False
        self.cancelled = False
        self.fired = False
        type(self).instances.append(self)

    def start(self):
        assert self.daemon
        self.started = True
        type(self).active = self

    def fire(self):
        assert self.started and not self.cancelled and not self.fired
        self.fired = True
        self.callback()

    def cancel(self):
        self.cancelled = True
