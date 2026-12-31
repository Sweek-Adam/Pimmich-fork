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
