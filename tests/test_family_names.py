"""Prénoms : groupes de visages, reconnaissance, corrections ; rien sans installation ni connexion."""
import hashlib

import numpy as np
import pytest
from PIL import Image

from utils import family, photo_index

H = {"Sec-Fetch-Site": "same-origin"}


def _unit(*values):
    vector = np.zeros(128, dtype=np.float32)
    vector[:len(values)] = values
    return vector / np.linalg.norm(vector)


@pytest.fixture
def faces(tmp_path, monkeypatch):
    """Huit photos de A (direction 0), quatre de B (direction 1), une des deux ensemble, une sans visage."""
    for name in ("CHOICES_FILE", "INDEX_FILE", "VECTORS_FILE", "PROGRESS_FILE", "MODEL"):
        monkeypatch.setattr(family, name, tmp_path / "f" / getattr(family, name).name)
    monkeypatch.setattr(photo_index, "PREPARED_DIR", tmp_path / "prepared")
    family._recognized.update(stamp=None, faces={})
    folder = tmp_path / "prepared" / "usb"
    folder.mkdir(parents=True)
    content, box = {}, [0.2, 0.2, 0.3, 0.3]
    for i in range(8):
        content[f"a{i}.jpg"] = [(box, _unit(1, 0.1, 0.02 * i))]
    for i in range(4):
        content[f"b{i}.jpg"] = [(box, _unit(0.1, 1, 0.02 * i))]
    content["ab.jpg"] = [(box, _unit(1, 0.12)), ([0.6, 0.2, 0.3, 0.3], _unit(0.12, 1))]
    content["rien.jpg"] = []
    for name in content:
        Image.new("RGB", (200, 150), (90, 120, 150)).save(folder / name)
    assert family.update_index(read=lambda p: content[p.name]) == len(content)
    assert family.update_index(read=lambda p: content[p.name]) == 0  # rien de nouveau
    return {name: [family.face_id(f"usb/{name}", b) for b, _v in found] for name, found in content.items()}


def test_groups_then_names(faces):
    groups = family.groups()
    assert [len(g) for g in groups] == [9, 5]
    alice = family.name_faces([faces["a0.jpg"][0]], "  Alice ")
    bob = family.name_faces([faces["b0.jpg"][0]], "Bob")
    assert len(family.photos_of(alice)) == 9 and len(family.photos_of(bob)) == 5  # retrouvés sur les autres photos
    assert family.names_by_photo()["usb/ab.jpg"] and set(family.names_by_photo()["usb/ab.jpg"]) == {"Alice", "Bob"}
    assert not family.groups()
    assert family.name_faces([faces["a1.jpg"][0]], "alice") == alice  # même prénom : même personne
    people = {p["name"]: p for p in family.people()}
    assert people["Alice"]["manual"] == 2 and people["Alice"]["faces"][0] in (faces["a0.jpg"][0], faces["a1.jpg"][0])


def test_corrections_are_remembered(faces):
    alice = family.name_faces([faces["a0.jpg"][0]], "Alice")
    family.reject(alice, [faces["a3.jpg"][0]])
    assert "usb/a3.jpg" not in {k for k, _b in family.photos_of(alice)}
    family.name_faces([faces["a5.jpg"][0]], "Alice")
    assert "usb/a3.jpg" not in {k for k, _b in family.photos_of(alice)}
    family.ignore_faces([faces["b0.jpg"][0]])
    assert all(faces["b0.jpg"][0] not in g for g in family.groups())


def test_edit_merge_delete(faces):
    alice, other = family.name_faces([faces["a0.jpg"][0]], "Alice"), family.name_faces([faces["b0.jpg"][0]], "Lili")
    family.edit_person(alice, birth="2020-05-10")
    person = family.people()[0]
    assert family.age_at(person, photo_index.date(2026, 5, 9)) == 5 and family.age_at(person, photo_index.date(2026, 5, 10)) == 6
    assert family.age_at(person, photo_index.date(2019, 1, 1)) is None
    for bad in ("2020-13-01", "3000-01-01", "hier"):
        with pytest.raises(ValueError):
            family.edit_person(alice, birth=bad)
    family.edit_person(other, name="alice")
    assert [p["name"] for p in family.people()] == ["Alice"] and len(family.photos_of(alice)) >= 13
    family.delete_person(alice)
    assert not family.people() and not family.names_by_photo() and len(family.groups()) == 2


def test_forgotten_photo_and_everything(faces, tmp_path):
    family.name_faces([faces["a0.jpg"][0]], "Alice")
    (tmp_path / "prepared" / "usb" / "a7.jpg").unlink()
    family.update_index(read=lambda p: [])
    assert faces["a7.jpg"][0] not in family.all_faces() and faces["a7.jpg"][0] not in family._load_vectors()
    family.forget_everything()
    assert not any(p.exists() for p in (family.CHOICES_FILE, family.INDEX_FILE, family.VECTORS_FILE))


def test_model_is_checked(tmp_path, monkeypatch):
    monkeypatch.setattr(family, "MODEL", tmp_path / "m.onnx")

    class Fake:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def raise_for_status(self): pass
        def iter_content(self, size): return [b"modele"]
    with pytest.raises(ValueError):
        family.install(get=Fake)
    assert not list(tmp_path.iterdir()) and not family.INSTALL["running"] and family.INSTALL["error"]
    monkeypatch.setattr(family, "MODEL_SHA256", hashlib.sha256(b"modele").hexdigest())
    family.install(get=Fake)
    assert family.installed()


def test_api(admin_client, faces, monkeypatch):
    url = "/api/family_names"
    assert admin_client.get(url).get_json()["installed"] is False
    family.MODEL.parent.mkdir(exist_ok=True)
    family.MODEL.write_bytes(b"x")
    data = admin_client.get(url).get_json()
    assert [len(g) for g in data["groups"]] == [9, 5] and not data["people"]
    person = admin_client.post(f"{url}/name", json={"faces": data["groups"][0][:2], "name": "Léa"}, headers=H).get_json()["person"]
    assert admin_client.get(url).get_json()["people"][0]["count"] == 9
    found = admin_client.get(f"{url}/people/{person}").get_json()["faces"]
    assert len(found) == 9 and sum(f["manual"] for f in found) == 2
    image = admin_client.get(f"{url}/face/{found[0]['id']}")
    assert image.status_code == 200 and image.mimetype == "image/jpeg" and "private" in image.headers["Cache-Control"]
    for bad in ({"faces": ["../x"], "name": "A"}, {"faces": [], "name": "A"}, {"faces": found[0]["id"], "name": "A"}, {"faces": [found[0]["id"]], "name": " "}):
        assert admin_client.post(f"{url}/name", json=bad, headers=H).status_code == 400, bad
    assert admin_client.post(f"{url}/people/{person}", json={"reject": [found[-1]["id"]]}, headers=H).get_json()["success"]
    assert admin_client.post(f"{url}/people/{person}", json={"birth": "demain"}, headers=H).status_code == 400
    assert admin_client.post(f"{url}/people/inconnu", json={"name": "X"}, headers=H).status_code == 404
    assert admin_client.get(f"{url}/face/0123456789abcd").status_code == 404
    assert admin_client.post(f"{url}/forget", headers=H).get_json()["success"] and not family.CHOICES_FILE.exists()
