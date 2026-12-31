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


def test_reset_views_and_reactions(monkeypatch, tmp_path):
    from datetime import date
    from utils import reactions
    monkeypatch.setattr(history, "DISPLAYED", tmp_path / "displayed.json")
    monkeypatch.setattr(stats, "STORE", tmp_path / "views.json")
    monkeypatch.setattr(reactions, "STORE", tmp_path / "reactions.json")
    monkeypatch.setattr(reactions, "EVENT_FILE", tmp_path / "event.json")
    stats.STORE.write_text('{"photos": {"usb/a.jpg": 9}, "days": {"2026-10-11": 9}, "until": 5}')
    history.displayed("prepared/usb/a.jpg")
    reactions.add("prepared/usb/a.jpg", "love")
    stats.reset(), reactions.reset()
    today = date.today().isoformat()
    assert stats.per_image() == {"views": {}, "last": {}, "since": today} and stats.collect() == 0
    assert stats._load()["days"] == {"2026-10-11": 9, today: 1}  # le graphique par jour garde son historique
    assert reactions.most_loved() == [] and reactions.recent() == []
    monkeypatch.setattr(history.time, "time", lambda now=time.time(): now + 60)
    history.displayed("prepared/usb/a.jpg")
    assert stats.collect() == 1 and stats.per_image()["views"] == {"usb/a.jpg": 1} and stats.per_image()["since"] == today


def test_reset_api_and_undo(admin_client, user_client, monkeypatch, tmp_path):
    from utils import reactions
    monkeypatch.setattr(history, "DISPLAYED", tmp_path / "displayed.json")
    monkeypatch.setattr(history, "STORE", tmp_path / "history.json")
    monkeypatch.setattr(history, "UNDO_DIR", tmp_path / "undo")
    monkeypatch.setattr(stats, "STORE", tmp_path / "views.json")
    monkeypatch.setattr(reactions, "STORE", tmp_path / "reactions.json")
    monkeypatch.setattr(reactions, "EVENT_FILE", tmp_path / "event.json")
    stats.STORE.write_text('{"photos": {"usb/a.jpg": 9}, "days": {"2026-10-11": 9}, "until": 5}')
    reactions.add("prepared/usb/a.jpg", "love")
    assert user_client.post("/api/stats/reset", json={"views": True}).status_code == 403
    assert admin_client.post("/api/stats/reset", json={}).status_code == 400
    assert admin_client.post("/api/stats/reset", json={"views": True}).status_code == 200
    assert stats.per_image()["views"] == {} and reactions.counts("prepared/usb/a.jpg") == {"love": 1}  # vues seulement
    assert admin_client.post("/api/history/undo").status_code == 200
    assert stats.per_image()["views"] == {"usb/a.jpg": 9} and stats.per_image()["since"] == "2026-10-11"
    assert admin_client.post("/api/stats/reset", json={"views": True, "reactions": True}).status_code == 200
    assert reactions.most_loved() == []
    reactions.add("prepared/usb/a.jpg", "love")  # reçue entre-temps : gardée après l'annulation
    assert admin_client.post("/api/history/undo").status_code == 200
    assert reactions.counts("prepared/usb/a.jpg") == {"love": 2} and stats.per_image()["views"] == {"usb/a.jpg": 9}
