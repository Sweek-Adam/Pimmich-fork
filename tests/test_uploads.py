"""Envoi du téléphone par morceaux : reprise, doublons, refus clairs, une seule préparation à la fin."""
import io
import shutil
import threading
import time

import pytest
from PIL import Image

from utils import chunked_uploads as cu

SAME = {"Sec-Fetch-Site": "same-origin"}
ID = "abcdef0123456789"


def jpeg():
    buffer = io.BytesIO()
    Image.new("RGB", (64, 48), (200, 80, 60)).save(buffer, "JPEG")
    return buffer.getvalue()


def test_resume_and_no_duplicates(tmp_path):
    folder, target = tmp_path / "parts", tmp_path / "photos"
    assert cu.add_chunk(folder, ID, target, "a.jpg", 10, 0, b"12345")["received"] == 5
    with pytest.raises(cu.UploadError) as e:  # morceau reçu deux fois : refusé, et la reprise est indiquée
        cu.add_chunk(folder, ID, target, "a.jpg", 10, 0, b"12345")
    assert e.value.code == "offset" and e.value.received == 5
    assert cu.state(folder, ID, target) == {"done": False, "name": None, "received": 5}
    assert cu.add_chunk(folder, ID, target, "a.jpg", 10, 5, b"67890")["new"]
    assert (target / "a.jpg").read_bytes() == b"1234567890"
    again = cu.add_chunk(folder, ID, target, "a.jpg", 10, 5, b"67890")  # réponse perdue : pas de second fichier
    assert again["done"] and not again["new"] and [p.name for p in target.iterdir()] == ["a.jpg"]
    assert cu.add_chunk(folder, "b" * 16, target, "a.jpg", 3, 0, b"xyz")["name"] == "a_2.jpg"  # autre photo du même nom
    (target / "a.jpg").unlink()  # retirée du cadre : elle peut être renvoyée
    assert not cu.state(folder, ID, target)["done"]


def test_limits_and_cleaning(tmp_path, monkeypatch):
    with pytest.raises(cu.UploadError) as e:
        cu.add_chunk(tmp_path / "s", ID, tmp_path / "p", "a.jpg", 3, 0, b"12345")
    assert e.value.code == "size"
    monkeypatch.setattr(cu.shutil, "disk_usage", lambda _p: type("U", (), {"free": 10})())
    with pytest.raises(cu.UploadError) as e:
        cu.add_chunk(tmp_path / "s", ID, tmp_path / "p", "a.jpg", 5, 0, b"12345")
    assert e.value.code == "space"
    (tmp_path / "s" / f"{ID}.part").write_bytes(b"x")
    cu.clean(tmp_path)
    assert (tmp_path / "s" / f"{ID}.part").exists()
    cu.clean(tmp_path, now=time.time() + cu.KEEP_SECONDS + 60)
    assert not (tmp_path / "s" / f"{ID}.part").exists()


def test_upload_api(user_client, sandbox, monkeypatch):
    from web import routes_uploads
    prepared, release = [], threading.Event()

    def fake(*_args, source_type, **_kwargs):
        prepared.append(source_type)
        release.wait(5)
        yield {"type": "done"}
    monkeypatch.setattr(routes_uploads, "prepare_all_photos_with_progress", fake)
    photo, url = jpeg(), f"/api/uploads/{ID}"

    def send(offset, data, name="plage.jpg", size=len(photo)):
        return user_client.post(url, query_string={"name": name, "size": size, "offset": offset}, data=data,
                                content_type="application/octet-stream", headers=SAME)
    try:
        assert send(0, photo[:100]).get_json()["received"] == 100
        assert user_client.get(url).get_json()["received"] == 100
        wrong = send(0, photo[:100])
        assert wrong.status_code == 409 and wrong.get_json()["received"] == 100
        assert send(100, photo[100:]).get_json()["name"] == "plage.jpg"
        assert (sandbox / "static" / "photos" / "compte_marie" / "plage.jpg").read_bytes() == photo
        assert not prepared  # rien n'est préparé avant la fin de la file
        assert send(0, b"x", name="notes.txt", size=1).status_code == 415
        assert user_client.get("/api/uploads/..").status_code == 404
        for _ in range(3):  # fins de file rapprochées : une préparation en cours, une seule relance
            assert user_client.post("/api/uploads/finish", json={"count": 1}, headers=SAME).get_json()["success"]
        release.set()
        deadline = time.time() + 5
        while routes_uploads._running and time.time() < deadline:
            time.sleep(0.02)
        assert prepared == ["compte_marie"] * 2 and not routes_uploads._timers
        from utils.config_manager import load_config
        assert "compte_marie" in load_config()["display_sources"]
    finally:
        release.set()
        from utils.config_manager import load_config, save_config
        config = load_config()
        save_config(dict(config, display_sources=[s for s in config.get("display_sources", []) if s != "compte_marie"]))
        shutil.rmtree(sandbox / "static" / "photos" / "compte_marie", ignore_errors=True)
        shutil.rmtree(sandbox / "cache" / "uploads", ignore_errors=True)


@pytest.fixture()
def guest(client, sandbox, monkeypatch, tmp_path):
    from utils import trusted_guests
    from utils.config_manager import load_config, save_config
    from web import routes_guests
    monkeypatch.setattr(trusted_guests, "META_FILE", tmp_path / "meta.json")
    monkeypatch.setattr(routes_guests, "PENDING_UPLOADS_DIR", tmp_path / "pending")
    monkeypatch.setattr(routes_guests.threading, "Thread",
                        lambda target, args=(), **k: type("T", (), {"start": lambda self: target(*args)})())
    original = dict(load_config())
    client.get("/upload")

    def send(offset, data, size, upload_id=ID, name="plage.jpg", **headers):
        return client.post("/handle_upload", query_string={"id": upload_id, "name": name, "size": size, "offset": offset, "guest": "Léa"},
                           data=data, content_type="application/octet-stream", headers={**SAME, **headers})
    send.finish = lambda *ids: client.post("/handle_upload?finish=1", json={"ids": list(ids), "name": "Léa"}, headers=SAME).get_json()
    send.pending = tmp_path / "pending"
    yield send
    save_config(original)
    shutil.rmtree(sandbox / "cache" / "uploads", ignore_errors=True)


def test_guest_chunks_wait_for_approval_with_one_notification(guest, monkeypatch):
    from utils import notify, trusted_guests
    sent = []
    monkeypatch.setattr(notify, "send", lambda *a, **k: sent.append(a[3]))
    assert guest(0, b"12345", 10).get_json() == {"success": True, "done": False, "received": 5}
    lost = guest(0, b"12345", 10)
    assert lost.status_code == 409 and lost.get_json()["received"] == 5
    assert guest(5, b"67890", 10).get_json()["done"] and guest(5, b"67890", 10).get_json()["done"]  # réponse perdue : un seul fichier
    assert guest(0, b"abc", 3, upload_id="b" * 16).get_json()["done"]
    assert guest(0, b"abc", 3, upload_id="c" * 16, name="virus.exe").status_code == 415
    assert guest(0, b"abc", 3, upload_id="../../x").status_code == 400
    names = sorted(p.name for p in guest.pending.iterdir())
    assert len(names) == 2 and all(n.startswith("plage_") for n in names) and not sent
    assert trusted_guests.info(names[0])["name"] == "Léa" and trusted_guests.info(names[0])["device"]
    assert "2" in guest.finish(ID, "b" * 16, "../x")["message"] and len(sent) == 1


def test_guest_chunks_trusted_device_and_party(guest, client, monkeypatch):
    from utils import party, trusted_guests
    from utils.config_manager import load_config, save_config
    from web import routes_guests
    approved, shown = [], []
    monkeypatch.setattr(routes_guests, "approve_pending", lambda path: approved.append(path) or path.unlink())
    monkeypatch.setattr(routes_guests, "publish_party_photos", lambda paths, name: shown.append((paths, name)) or paths[0].unlink())
    config = dict(load_config())
    save_config(dict(config, trusted_guests=trusted_guests.trust(config, client.get_cookie(trusted_guests.COOKIE).value, "Léa")))
    guest(0, b"abc", 3)
    assert not approved  # validées ensemble, à la fin de la file
    guest.finish(ID)
    assert len(approved) == 1
    assert guest(0, b"abc", 3).get_json()["done"] and not list(guest.pending.iterdir())  # renvoi juste après : pas de doublon
    monkeypatch.setattr(party, "active", lambda _c: True)
    guest(0, b"abc", 3, upload_id="d" * 16)
    assert len(shown) == 1 and shown[0][1] == "Léa"  # fête : montrée dès son arrivée, sans attendre la fin
    assert guest.finish("d" * 16)["message"] and len(shown) == 1 and len(approved) == 1


def test_guest_chunks_from_internet_need_the_link(guest, client):
    from utils import remote_guests
    from utils.config_manager import load_config, save_config
    save_config(dict(load_config(), remote_guests_enabled=True, guest_link_token="secret-123"))
    remote = {remote_guests.REMOTE_HEADER: "1"}
    assert guest(0, b"abc", 3, **remote).status_code == 403
    assert client.get("/upload?k=secret-123", headers=remote).status_code == 200
    assert guest(0, b"abc", 3, **remote).get_json()["done"]
