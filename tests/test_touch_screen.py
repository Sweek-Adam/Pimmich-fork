"""Écran tactile : reconnu à sa propriété « direct », un toucher réveille le cadre en veille."""
import struct

from utils import touch_screen, tv_remote

DEVICES = """I: Bus=0003 Vendor=046d Product=c31c Version=0110
N: Name="Clavier USB"
H: Handlers=sysrq kbd event3
B: PROP=0
B: EV=120013

I: Bus=001e Vendor=0000 Product=0000 Version=0001
N: Name="vc4-hdmi"
S: Sysfs=/devices/platform/soc/3f902000.hdmi/rc/rc0/input0
H: Handlers=kbd event0
B: PROP=20
B: EV=100017

I: Bus=0003 Vendor=222a Product=0001 Version=0110
N: Name="ILITEK ILITEK-TP"
H: Handlers=mouse0 event5
B: PROP=2
B: EV=1b
"""


def event(code, value, kind=tv_remote.EV_KEY):
    return struct.pack(tv_remote.EVENT_FORMAT, 0, 0, kind, code, value)


def test_finds_the_touch_screen_by_its_direct_property(tmp_path):
    path = tmp_path / "devices"
    path.write_text(DEVICES)
    assert touch_screen.find_device(path) == ("/dev/input/event5", "ILITEK ILITEK-TP")
    path.write_text("\n\n".join(DEVICES.split("\n\n")[:2]))  # clavier et télécommande HDMI : pas d'écran tactile
    assert touch_screen.find_device(path) == (None, None)
    assert touch_screen.find_device(tmp_path / "absent") == (None, None)


def test_only_a_finger_down_counts():
    data = event(touch_screen.BTN_TOUCH, 1) + event(0, 100, kind=3) + event(touch_screen.BTN_TOUCH, 0) + event(30, 1)
    assert [code for code in tv_remote.decode(data) if touch_screen.is_touch(code)] == [touch_screen.BTN_TOUCH]


def test_a_touch_wakes_the_sleeping_frame_once(monkeypatch):
    import time
    from web import routes_slideshow, workers
    toggles = []
    monkeypatch.setattr(routes_slideshow, "toggle_sleep", lambda: toggles.append(1))
    monkeypatch.setitem(workers._touch_wake, "at", float("-inf"))
    monkeypatch.setattr(workers, "is_slideshow_running", lambda: True)
    assert workers.touch_wake() is None  # diaporama en marche : c'est lui qui reçoit le toucher
    monkeypatch.setattr(workers, "is_slideshow_running", lambda: False)
    assert workers.touch_wake() == "wake"
    assert workers.touch_wake() is None  # deuxième toucher pendant le démarrage : pas de second réveil
    time.sleep(0.2)
    assert toggles == [1]
