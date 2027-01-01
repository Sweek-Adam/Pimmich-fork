"""Ordre du diaporama : les photos vues il y a le plus longtemps d'abord, sans répétition rapprochée."""
import random

from utils import history, rotation, stats


def test_no_photo_returns_before_three_quarters_of_the_others():
    photos = [f"p{i}" for i in range(400)]
    last, clock, shown, orders = {}, 0, [], []
    for lap in range(4):
        order = rotation.arrange(photos, lambda p: last.get(p, 0), rng=random.Random(lap))
        assert sorted(order) == sorted(photos)
        orders.append(order)
        for p in order:
            clock += 1
            last[p] = clock
            shown.append(p)
    assert orders[1] != orders[2]
    seen = {}
    for i, p in enumerate(shown):
        assert i - seen.get(p, -1000) >= 300
        seen[p] = i


def test_restart_in_the_middle_continues_with_unseen_photos():
    photos = [f"p{i}" for i in range(100)]
    last = {p: 10 + i for i, p in enumerate(photos[:50])}
    assert set(rotation.arrange(photos, lambda p: last.get(p, 0))[:50]) == set(photos[50:])


def test_boosted_photo_is_spread_and_messages_are_kept():
    photos = [f"p{i}" for i in range(90)] + ["fav"] * 3 + ["msg"]
    order = rotation.arrange(photos, lambda p: 0, is_message=lambda p: p == "msg")
    at = [i for i, p in enumerate(order) if p == "fav"]
    assert len(at) == 3 and min(b - a for a, b in zip(at, at[1:])) >= 25 and order.count("msg") == 1


def test_tiny_lists():
    for n in range(6):
        photos = [f"p{i}" for i in range(n)]
        assert sorted(rotation.arrange(photos, lambda p: 0)) == photos


def test_photos_of_a_composition_are_counted(monkeypatch, tmp_path):
    monkeypatch.setattr(history, "DISPLAYED", tmp_path / "d.json")
    monkeypatch.setattr(stats, "STORE", tmp_path / "v.json")
    history.displayed("compositions/composition_1.jpg", ["prepared/usb/a_polaroid.jpg", "prepared/usb/b.jpg", "prepared/messages/m.jpg"])
    history.displayed("prepared/usb/b.jpg")
    data = stats.per_image()
    assert data["views"] == {"usb/a.jpg": 1, "usb/b.jpg": 2} and data["last"]["usb/a.jpg"] > 0


def test_slideshow_uses_last_displays(monkeypatch):
    import local_slideshow as ls
    media = [str(ls.PREPARED_BASE_DIR / "usb" / n) for n in ("a_polaroid.jpg", "b.jpg")]
    monkeypatch.setattr(stats, "per_image", lambda: {"last": {"usb/a.jpg": 50}})
    assert ls.arrange_playlist(media) == media[::-1]
    assert ls.build_playlist(media, {"favorite_boost_factor": 0}, []) == media
