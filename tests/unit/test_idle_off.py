import time
from types import SimpleNamespace as NS

import pytest

from htpc.backends.linux.gamepads import EvdevGamepads

evdev = pytest.importorskip("evdev")
e = evdev.ecodes


def test_only_an_untouched_bluetooth_pad_is_idle():
    g = EvdevGamepads()
    g.devs = {"bt": NS(uniq="aa:bb", info=NS(bustype=e.BUS_BLUETOOTH)),
              "usb": NS(uniq="cc:dd", info=NS(bustype=e.BUS_USB))}
    g.used = {p: time.monotonic() - 100 for p in g.devs}
    assert g.idle_bluetooth(60) == ["AA:BB"]
    g.used["bt"] = time.monotonic()
    assert g.idle_bluetooth(60) == []


def test_a_resting_stick_is_not_input():
    g = EvdevGamepads()
    dev = NS(absinfo=lambda code: NS(min=0, max=255))
    stick = lambda value: NS(type=e.EV_ABS, code=e.ABS_X, value=value)
    assert not g._is_input("p", dev, stick(131))
    assert g._is_input("p", dev, stick(255))
    assert g._is_input("p", dev, NS(type=e.EV_KEY, code=e.BTN_SOUTH, value=1))
