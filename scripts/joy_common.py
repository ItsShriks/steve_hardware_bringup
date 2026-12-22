"""Shared by joy_arm and joy_jog: the Logitech F710's button layout, a /joy reader and the EM-stop state."""

import math
import time

# D = DirectInput (6 axes, "Cordless RumblePad 2"), X = XInput (8 axes; the triggers are axes 2 and 5)
BUTTONS = {
    "D": {"LB": 4, "RB": 5, "Y": 3, "B": 2, "LT": 6, "RT": 7},
    "X": {"LB": 4, "RB": 5, "Y": 3, "B": 1},
}
TRIGGER_AXES = {"LT": 2, "RT": 5}            # X mode: analog triggers, +1 at rest, -1 fully pulled
# left stick x / y, right stick x / y, D-pad x / y (joy: left and up are +1)
AXES = {
    "D": {"LX": 0, "LY": 1, "RX": 2, "RY": 3, "HX": 4, "HY": 5},
    "X": {"LX": 0, "LY": 1, "RX": 3, "RY": 4, "HX": 6, "HY": 7},
}
XINPUT_NUM_AXES = 8
LIVE_AXIS_MAX = 0.99      # an axis counts as 0 until it once reported a value within this: after a
#                           receiver reconnect the F710 reports untouched axes as 1.00
RECONNECT_GAP = 1.0       # s  a /joy gap this long = the receiver reconnected
TRIGGER_THRESHOLD = -0.5


class Pad:
    """Latest /joy. `fresh_needed` is set by a reconnect / layout change and cleared by the reader."""

    def __init__(self, deadzone=0.05):
        self.deadzone = deadzone
        self.msg, self.t, self.layout = None, None, None
        self.live = []
        self.fresh_needed = True

    def update(self, msg):
        now = time.monotonic()
        layout = "X" if len(msg.axes) == XINPUT_NUM_AXES else "D"
        if (self.t is None or now - self.t > RECONNECT_GAP or layout != self.layout
                or len(self.live) != len(msg.axes)):
            self.live = [False] * len(msg.axes)
            self.fresh_needed = True
        for i, v in enumerate(msg.axes):
            self.live[i] = self.live[i] or abs(v) <= LIVE_AXIS_MAX
        self.msg, self.t, self.layout = msg, now, layout

    def age(self):
        return math.inf if self.t is None else time.monotonic() - self.t

    def held(self, name):
        i = BUTTONS[self.layout].get(name) if self.msg is not None else None
        return i is not None and i < len(self.msg.buttons) and bool(self.msg.buttons[i])

    def trigger(self, name):
        if self.layout == "D":
            return self.held(name)
        i = TRIGGER_AXES[name]
        return self.msg is not None and i < len(self.msg.axes) and self.msg.axes[i] < TRIGGER_THRESHOLD

    def axis(self, name):
        i = AXES[self.layout][name] if self.msg is not None else None
        if i is None or i >= len(self.msg.axes) or not self.live[i]:
            return 0.0
        v = float(self.msg.axes[i])
        return 0.0 if abs(v) < self.deadzone else v


class EmStopMonitor:
    """The robot's EM-stop system (neo_relayboard /emergency_stop_state). Missing / stale counts as a stop."""

    def __init__(self, node, topic="/emergency_stop_state", max_age=1.0):
        from neo_msgs2.msg import EmergencyStopState
        self.E, self.max_age = EmergencyStopState, max_age
        self.msg, self.t = None, None
        node.create_subscription(EmergencyStopState, topic, self._cb, 10)

    def _cb(self, msg):
        self.msg, self.t = msg, time.monotonic()

    def status(self):
        """(stopped, reason)"""
        m = self.msg
        if m is None:
            return True, "no EM-stop state (relayboard not running?)"
        if time.monotonic() - self.t > self.max_age:
            return True, "EM-stop state stale (relayboard stopped?)"
        causes = [n for n, on in (("EM-stop button", m.emergency_button_stop),
                                  ("scanner protective field", m.scanner_stop),
                                  ("software EM stop", m.software_stop)) if on]
        if m.emergency_state != self.E.EMFREE or causes:
            return True, "EM stop: " + (", ".join(causes) or "active or waiting for release")
        return False, ""
