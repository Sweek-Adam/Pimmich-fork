"""Affichage forcé en dehors des heures, horaires désactivés, mise en veille."""
import json
from datetime import datetime

import pytest

from utils import clock_sync, display_manager, night_work

SAME_ORIGIN = {"Sec-Fetch-Site": "same-origin"}
CONFIG = {"active_start_weekday": "07:00", "active_end_weekday": "22:00", "active_start_weekend": "09:00", "active_end_weekend": "23:00"}
NIGHT = datetime(2026, 10, 22, 2, 0)  # un jeudi
DAY = datetime(2026, 10, 22, 15, 0)


def test_schedule_can_be_switched_off_without_losing_night_work():
    off = dict(CONFIG, schedule_enabled=False)
    assert night_work.active_now(off, NIGHT) and night_work.active_now(off, DAY)
    assert night_work.quiet_now(off, NIGHT) and not night_work.quiet_now(off, DAY)  # les travaux lourds gardent leurs heures


def test_whole_day_has_no_gap_before_midnight():
    whole = dict(CONFIG, active_start_weekday="00:00", active_end_weekday="23:59")
    assert night_work.in_hours(whole, datetime(2026, 10, 22, 23, 59, 40))


def test_forced_display_lasts_until_the_next_start():
    at = lambda *a: datetime(*a).timestamp()
    assert night_work.next_start(CONFIG, NIGHT) == at(2026, 10, 22, 7, 0)
    assert night_work.next_start(CONFIG, DAY) == at(2026, 10, 23, 7, 0)  # en journée : toute la nuit suivante aussi
    assert night_work.next_start(CONFIG, datetime(2026, 10, 23, 23, 0)) == at(2026, 10, 24, 9, 0)  # vendredi soir : heure du samedi
    on = dict(CONFIG, display_forced_until=at(2026, 10, 22, 7, 0))
    assert night_work.active_now(on, NIGHT) and not night_work.quiet_now(on, NIGHT)
    assert not night_work.active_now(on, datetime(2026, 10, 22, 23, 0))  # terminé
    assert not night_work.active_now(dict(on, manual_override="stop"), NIGHT)  # mis en veille depuis


@pytest.fixture()
def frame(admin_client, monkeypatch):
    """Un cadre dont on suit l'état, en pleine nuit (hors des heures)."""
    from web import core, routes_slideshow as routes
    state = {"running": False, "hours": False}
    monkeypatch.setattr(clock_sync, "trusted", lambda: True)
    monkeypatch.setattr(night_work, "in_hours", lambda config, now=None: state["hours"])
    monkeypatch.setattr(routes, "is_slideshow_running", lambda: state["running"])
    monkeypatch.setattr(routes, "start_slideshow", lambda: state.update(running=True))
    monkeypatch.setattr(routes, "stop_slideshow", lambda: state.update(running=False))
    monkeypatch.setattr(routes, "set_display_power", lambda on=True: None)
    monkeypatch.setattr(display_manager, "set_software_display_power", lambda on=True: None)
    before = dict(core.load_config())
    core.save_config(dict(before, night_mode="off", manual_override=None))
    yield admin_client, state, core.load_config
    core.save_config(before)


def test_force_button(frame):
    client, state, config = frame
    force = lambda on: client.post("/api/slideshow/force", json={"on": on}, headers=SAME_ORIGIN)
    assert force(True).get_json()["success"] and state["running"] and night_work.forced(config())
    assert client.get("/api/slideshow/status").get_json()["forced_until"] > datetime.now().timestamp()
    assert force(False).get_json()["success"] and not state["running"]  # hors des heures : il s'éteint
    assert client.get("/api/slideshow/status").get_json()["forced_until"] is None
    assert force("oui").status_code == 400


def test_sleep_and_wake_are_not_undone_by_the_schedule(frame):
    client, state, config = frame
    toggle = lambda: client.post("/api/slideshow/toggle_sleep", headers=SAME_ORIGIN)
    toggle()
    assert state["running"] and config()["manual_override"] == "start"  # réveil la nuit : pas éteint dans la minute
    client.post("/api/slideshow/force", json={"on": True}, headers=SAME_ORIGIN)
    toggle()
    assert not state["running"] and config()["manual_override"] == "stop" and not night_work.forced(config())
    state["hours"] = True
    toggle()
    assert state["running"] and config()["manual_override"] is None


def run_worker(monkeypatch, config, running, hours=False, uptime=9999):
    """Un seul passage du planning : ce qu'il lance ou arrête."""
    import time
    from web import workers
    log = []

    class Stop(BaseException):
        pass

    def sleep(seconds):
        if seconds == 60:
            raise Stop

    monkeypatch.setattr(night_work, "in_hours", lambda c, now=None: hours)
    monkeypatch.setattr(workers, "load_config", lambda: config)
    monkeypatch.setattr(workers, "is_slideshow_running", lambda: running or "start" in log)
    monkeypatch.setattr(workers, "start_slideshow", lambda: log.append("start"))
    monkeypatch.setattr(workers, "stop_slideshow", lambda: log.append("stop"))
    monkeypatch.setattr(workers, "set_display_power", lambda on=True: None)
    monkeypatch.setattr(workers, "get_display_output_name", lambda: None)
    monkeypatch.setattr(workers, "restart_after_imports", lambda: None)
    monkeypatch.setattr(workers.psutil, "boot_time", lambda: time.time() - uptime)
    monkeypatch.setattr(workers.time, "sleep", sleep)
    with pytest.raises(Stop):
        workers.schedule_worker()
    return log


def test_schedule_worker(app_module, monkeypatch):
    later = datetime.now().timestamp() + 3600
    assert run_worker(monkeypatch, {}, running=True) == ["stop"]
    assert run_worker(monkeypatch, {"display_forced_until": later}, running=True) == ["start"]  # sans effet s'il tourne ; surtout pas arrêté
    assert run_worker(monkeypatch, {"display_forced_until": later}, running=False) == ["start"]  # relancé après un redémarrage
    assert run_worker(monkeypatch, {"schedule_enabled": False}, running=False) == ["start"]
    assert run_worker(monkeypatch, {"manual_override": "stop"}, running=False, hours=True) == []  # en veille : il y reste
    assert run_worker(monkeypatch, {"manual_override": "stop"}, running=False, hours=True, uptime=60) == ["start"]  # on vient de le brancher


@pytest.mark.parametrize("output, woken", [({"active": False, "power": False}, True), ({"active": True, "power": False}, True),
                                           ({"active": True, "power": True}, False)])
def test_screen_is_switched_on_before_the_slideshow(monkeypatch, output, woken):
    calls = []
    monkeypatch.setattr("utils.platform_info.desktop", lambda: False)
    monkeypatch.setattr(display_manager.subprocess, "run", lambda *a, **k: type("R", (), {"stdout": json.dumps([output])})())
    monkeypatch.setattr(display_manager, "set_software_display_power", lambda on=True: calls.append(on))
    monkeypatch.setattr(display_manager.time, "sleep", lambda s: None)
    assert display_manager.wake_output() is woken and calls == ([True] if woken else [])
