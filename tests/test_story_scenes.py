"""Écrans qui racontent la famille : journées, rafales, avant/maintenant, liens de parenté."""
import random
from datetime import datetime, timedelta

import pytest
from PIL import Image

from test_family_names import H, faces  # noqa: F401 (fixture)
from utils import family, photo_index, story_scenes

T = str


@pytest.fixture
def dated(tmp_path, monkeypatch):
    dates = {}
    monkeypatch.setattr(photo_index, "load", lambda: {})
    monkeypatch.setattr(photo_index, "taken", lambda p, index=None: dates.get(str(p)))
    monkeypatch.setattr(family, "people", lambda: [])

    def add(*moments):
        for moment in moments:
            path = tmp_path / f"{len(dates)}.jpg"
            Image.new("RGB", (160, 120), (90, 140, 200)).save(path)
            dates[str(path)] = moment
        return list(dates)
    return add


def test_nothing_to_tell(dated):
    media = dated(datetime(2026, 1, 1, 10), datetime(2026, 1, 2, 10))
    for name, scene in story_scenes.SCENES.items():
        assert scene(media, 640, 360, random.Random(1), T) is None, name
    assert not story_scenes.bursts(media) and not story_scenes.then_now_pairs(media, T)


def test_story_follows_the_day(dated):
    noon = datetime(2026, 7, 14, 12)
    media = dated(*[noon + timedelta(hours=h) for h in (3, 1, 0, 2, 4)], noon + timedelta(seconds=5))
    _image, photos = story_scenes.story(media, 640, 360, random.Random(1), T)
    assert photos == [media[i] for i in (2, 1, 3, 0, 4)]  # dans l'ordre, la photo prise 5 s plus tard n'est pas répétée


def test_day_without_hours_is_not_told(dated):
    assert story_scenes.story(dated(*[datetime(2026, 7, 14)] * 6), 640, 360, random.Random(1), T) is None


def test_bursts(dated):
    start = datetime(2026, 7, 14, 12)
    media = dated(*[start + timedelta(seconds=s) for s in (0, 1, 3, 60, 61, 200, 202, 205, 208)], *[datetime(2020, 1, 1)] * 5)
    assert story_scenes.bursts(media) == [media[0:3], media[5:9]]


def test_same_day_years_later_without_names(dated):
    media = dated(datetime(2020, 5, 3, 10), datetime(2022, 5, 3, 10), datetime(2024, 5, 3, 10), datetime(2024, 6, 1))
    (before, after, _title), = story_scenes.then_now_pairs(media, T)
    assert (before[0], before[2], after[0], after[2]) == (media[0], "2020", media[2], "2024")


def test_age_label():
    person = {"birth": "2020-05-10"}
    assert story_scenes.age_label(person, datetime(2021, 1, 9), T) == "7 mois"
    assert story_scenes.age_label(person, datetime(2023, 5, 10), T) == "3 ans"
    assert story_scenes.age_label({"birth": None}, datetime(2021, 1, 9), T) == "2021"


def _person(name, parents=(), partner=None):
    return {"id": name, "name": name, "parents": list(parents), "partner": partner}


def test_generations():
    people = [_person("tom", ("papa", "maman")), _person("papa", ("mamie",)), _person("maman"), _person("mamie", partner="papi"),
              _person("papi", partner="mamie"), _person("voisin"), _person("lea", ("papa", "disparu"))]
    assert story_scenes.generations(people) == [[["mamie", "papi"]], [["papa", "maman"]], [["tom"], ["lea"]]]
    assert story_scenes.generations([_person("a"), _person("b", partner="a")]) is None
    assert story_scenes.generations([_person("a", ("b",)), _person("b", ("a",))])  # lien absurde : on finit quand même


def test_links(admin_client, faces):  # noqa: F811
    ids = {n: family.name_faces([faces[f"{f}.jpg"][0]], n) for n, f in (("Tom", "a0"), ("Papa", "b0"))}
    extra = family.choices()
    extra["people"] += [{"id": i, "name": i, "birth": None} for i in ("m1", "m2", "m3")]
    family._write(family.CHOICES_FILE, extra)

    def post(person, **data):
        return admin_client.post(f"/api/family_names/people/{person}", json=data, headers=H).status_code

    def person(wanted):
        return next(p for p in family.choices()["people"] if p["id"] == wanted)
    tom, papa = ids["Tom"], ids["Papa"]
    assert post(tom, parents=[papa, "m1"]) == 200 and person(tom)["parents"] == [papa, "m1"]
    assert post(papa, parents=[], partner="m1") == 200 and person("m1")["partner"] == papa
    assert post(papa, parents=[tom]) == 400 and post(tom, parents=[tom]) == 400 and post(tom, parents=["inconnu"]) == 400
    assert post(tom, parents=["m1", "m2", "m3"]) == 400 and post(tom, parents="m1") == 400 and post(tom, parents=[], partner=["m1"]) == 400
    assert post(papa, parents=[], partner="m2") == 200  # un seul conjoint, dans les deux sens
    assert person("m2")["partner"] == papa and not person("m1")["partner"]
    assert post("m2", parents=[], partner=None) == 200 and not person(papa)["partner"]
    family.edit_person(papa, name="m3")  # réunis : Tom garde son parent
    assert person(tom)["parents"] == ["m3", "m1"]
    family.delete_person("m3")
    assert story_scenes.generations(family.people())


def test_cut_out_follows_the_person():
    from PIL import ImageDraw
    from slideshow import live
    picture = Image.effect_noise((600, 400), 12).convert("RGB")
    picture.paste((70, 120, 190), (0, 0), Image.new("L", (600, 400), 200))
    d = ImageDraw.Draw(picture)
    d.rectangle([220, 210, 380, 400], fill=(150, 40, 40))
    d.ellipse([255, 90, 345, 215], fill=(220, 170, 140))
    face = (260 / 600, 110 / 400, 80 / 600, 95 / 400)
    mask = live.cut_out(picture, [face]).resize((600, 400))
    assert mask.getpixel((300, 150)) > 200 and mask.getpixel((300, 330)) > 200 and mask.getpixel((60, 60)) < 30 and mask.getpixel((560, 380)) < 30
    for size in ((640, 360), (360, 640)):
        back, people, place = live.relief_layers(picture, [face], *size)
        assert back.width >= size[0] and back.height >= size[1] and place[0] + people.width <= back.width
        x, y = back.width // 2, back.height // 2
        assert back.getpixel((x, y))[2] > back.getpixel((x, y))[0]  # la personne n'est plus dans le décor


def test_relief_needs_someone_close(dated, monkeypatch):
    from slideshow import live
    from utils import faces as smart
    media = dated(datetime(2026, 7, 14))
    for found in ([], [(0.4, 0.4, 0.04, 0.05)], [(0.1 * i, 0.2, 0.1, 0.2) for i in range(3)]):
        monkeypatch.setattr(smart, "for_file", lambda path, image, found=found: found)
        assert live.relief(media, 640, 360, random.Random(1), T, {}) is None
