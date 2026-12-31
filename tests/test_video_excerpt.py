"""Extraits des longues vidéos : le passage le plus animé est trouvé, noté à côté de la vidéo et lu seul par mpv."""
import shutil
import subprocess

import pytest

from utils import video_excerpt


def test_best_window_finds_the_busy_part():
    profile = [(s, 1.0) for s in range(1, 121)]
    for s in range(70, 85):
        profile[s - 1] = (s, 30.0)  # il se passe quelque chose vers 70-85 s
    start = video_excerpt.best_window(profile, 20, 120)
    assert 60 <= start <= 70  # le passage animé (70-84 s) tient dans l'extrait
    assert video_excerpt.best_window(profile, 200, 120) == 0.0  # vidéo plus courte que l'extrait


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg absent")
def test_make_and_read_sidecar(tmp_path):
    video = tmp_path / "longue.mp4"
    # 40 s : image fixe, puis une mire qui bouge de 25 à 35 s, puis de nouveau fixe
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=gray:s=160x90:d=40:r=10",
                    "-f", "lavfi", "-i", "testsrc=s=160x90:d=10:r=10",
                    "-filter_complex", "[1]setpts=PTS+25/TB[m];[0][m]overlay=eof_action=pass",
                    "-g", "10", "-pix_fmt", "yuv420p", str(video)], check=True)
    data = video_excerpt.make(video, 40, length=8)
    assert data and 18 <= data["start"] <= 28 and data["length"] == 8
    assert video_excerpt.read(video) == data
    assert video_excerpt.make(video, 10, length=8) is None  # vidéo courte : pas d'extrait


def test_slideshow_uses_the_excerpt(tmp_path, monkeypatch):
    pytest.importorskip("pygame")
    import json
    import local_slideshow as ls
    video = tmp_path / "v.mp4"
    video.write_bytes(b"")
    video_excerpt.sidecar(video).write_text(json.dumps({"start": 42.0, "length": 20.0, "duration": 180.0}))
    assert ls.video_excerpt_for(str(video), {})["start"] == 42.0
    assert ls.video_excerpt_for(str(video), {"video_excerpts_enabled": False}) is None


def test_cleaning_keeps_the_excerpt_of_a_present_video(tmp_path, monkeypatch):
    """Le ménage des fichiers préparés garde l'extrait d'une vidéo présente, et enlève celui d'une vidéo supprimée."""
    from utils import prepare_all_photos as prep
    monkeypatch.chdir(tmp_path)
    source, prepared = tmp_path / "static" / "photos" / "essai", tmp_path / "static" / "prepared" / "essai"
    source.mkdir(parents=True), prepared.mkdir(parents=True)
    (source / "longue.mp4").write_bytes(b"v")
    monkeypatch.setattr(prep, "preparation_state", lambda *args: "ok")
    for name in ("longue.mp4", "longue_thumbnail.jpg", "longue_excerpt.json", "partie.mp4", "partie_excerpt.json"):
        (prepared / name).write_bytes(b"x")
    list(prep.prepare_all_photos_with_progress(source_type="essai"))
    assert sorted(f.name for f in prepared.iterdir()) == ["longue.mp4", "longue_excerpt.json", "longue_thumbnail.jpg"]


def test_cleaning_does_not_touch_photos_with_a_longer_name(tmp_path, monkeypatch):
    """« IMG_1 » supprimée : « IMG_10 », « IMG_1(0) » et leurs sauvegardes restent ; ses propres variantes partent."""
    from utils import prepare_all_photos as prep
    monkeypatch.chdir(tmp_path)
    source, prepared, backups = (tmp_path / "static" / d / "essai" for d in ("photos", "prepared", ".backups"))
    for folder in (source, prepared, backups):
        folder.mkdir(parents=True)
    kept = ["IMG_1(0).jpg", "IMG_10.jpg", "IMG_10_polaroid.jpg", "vue_polaroid.jpg"]
    for name in ("IMG_1(0).jpg", "IMG_10.jpg", "vue_polaroid.jpg"):
        (source / name).write_bytes(b"x")
    monkeypatch.setattr(prep, "preparation_state", lambda *args: "ok")
    for name in kept + ["IMG_1.jpg", "IMG_1_polaroid.jpg", "IMG_1_postcard.jpg", "IMG_1_thumbnail.jpg"]:
        (prepared / name).write_bytes(b"x")
    for name in ("IMG_1.jpg", "IMG_10.jpg"):
        (backups / name).write_bytes(b"x")
    list(prep.prepare_all_photos_with_progress(source_type="essai"))
    assert sorted(f.name for f in prepared.iterdir()) == sorted(kept)
    assert [f.name for f in backups.iterdir()] == ["IMG_10.jpg"]


def test_long_video_is_not_cut(monkeypatch):
    pytest.importorskip("pygame")
    import local_slideshow as ls
    from utils import prepare_all_photos as prep
    monkeypatch.setattr(ls, "_video_durations", {})
    monkeypatch.setattr(prep, "video_duration", lambda path: {"longue.mp4": 300.0, "courte.mp4": 8.0}.get(path))
    assert ls.video_time_limit("longue.mp4") == 345 and ls.video_time_limit("courte.mp4") == 90
    assert ls.video_time_limit("illisible.mp4") == 90
    assert ls.video_time_limit("longue.mp4", {"length": 20.0}) == 90 and ls.video_time_limit("longue.mp4", {"length": 120.0}) == 165
