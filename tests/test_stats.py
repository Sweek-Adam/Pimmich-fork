"""Statistiques : affichages additionnés depuis la mémoire vive, photos les plus vues, répartition par source."""
import time

from PIL import Image

from utils import history, stats


def test_collect_and_summary(monkeypatch, tmp_path):
    monkeypatch.setattr(history, "DISPLAYED", tmp_path / "displayed.json")
    monkeypatch.setattr(stats, "STORE", tmp_path / "views.json")
    monkeypatch.setattr(stats, "PREPARED_DIR", tmp_path / "prepared")
    for source, names in (("gdrive", ("a.jpg", "b.jpg", "c_thumbnail.jpg")), ("usb", ("v.mp4",)), ("messages", ("m.jpg",))):
        (tmp_path / "prepared" / source).mkdir(parents=True)
        for name in names:
            Image.new("RGB", (8, 8)).save(tmp_path / "prepared" / source / name, "JPEG") if name.endswith(".jpg") else (tmp_path / "prepared" / source / name).write_bytes(b"v")
    for path in ("prepared/gdrive/a.jpg", "prepared/gdrive/a.jpg", "prepared/gdrive/b.jpg", "prepared/messages/m.jpg", "compositions/c.jpg"):
        history.displayed(path)
    assert stats.collect() == 5 and stats.collect() == 0  # pas compté deux fois
    data = stats.summary()
    assert data["top"][0] == ("gdrive/a.jpg", 2) and data["total_views"] == 3 and data["viewed"] == 2
    assert data["sources"] == {"gdrive": {"photos": 2, "videos": 0, "bytes": data["sources"]["gdrive"]["bytes"]}, "usb": {"photos": 0, "videos": 1, "bytes": 1}}
    assert data["per_day"][-1]["views"] == 3


def test_stats_api(admin_client):
    data = admin_client.get("/api/stats/photos").get_json()
    assert data["success"] and "sources" in data and len(data["per_day"]) == 14


def test_views_of_each_image(monkeypatch, tmp_path):
    """Vignette de vidéo et polaroid comptent pour leur image ; les affichages récents sont inclus sans rien écrire."""
    monkeypatch.setattr(history, "DISPLAYED", tmp_path / "displayed.json")
    monkeypatch.setattr(stats, "STORE", tmp_path / "views.json")
    stats.STORE.write_text('{"photos": {"usb/v_thumbnail.jpg": 3, "usb/v.mp4": 1, "usb/a_polaroid.jpg": 2}, "days": {"2026-10-11": 6}, "until": 5}')
    before = stats.STORE.read_text()
    for path in ("prepared/usb/v_thumbnail.jpg", "prepared/usb/a.jpg", "prepared/usb/b_postcard.jpg"):
        history.displayed(path)
    data = stats.per_image()
    assert data["views"] == {"usb/v.mp4": 5, "usb/a.jpg": 3, "usb/b.jpg": 1} and data["since"] == "2026-10-11"
    assert abs(data["last"]["usb/v.mp4"] - time.time()) < 60 and stats.STORE.read_text() == before
    assert stats.collect() == 3 and stats.per_image() == data


def test_library_order_by_views(monkeypatch):
    from utils import library_search, smart_albums
    items = [{"path": f"usb/{n}.jpg", "source": "usb", "people": [], "favorite": False, "video": False, "date": d}
             for n, d in (("a", "2026-01-01"), ("b", "2026-01-02"), ("c", "2026-01-03"))]
    monkeypatch.setattr(smart_albums, "library", lambda favorites: items)
    order = lambda o: "".join(i["path"][4] for i in library_search.search(order=o, views={"usb/a.jpg": 9, "usb/c.jpg": 2})[0])
    assert (order(""), order("most"), order("least")) == ("cba", "acb", "bca")


def test_library_api_gives_views(admin_client):
    data = admin_client.get("/api/library/search?order=most").get_json()
    assert data["success"] and "views_since" in data and all("views" in i and "last_shown" in i for i in data["items"])
