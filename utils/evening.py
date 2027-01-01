"""
Question du soir et défi photo de la semaine : la même question pour toute la famille, des réponses depuis les
téléphones, et un défi qui change chaque lundi. Tout est sur le cadre, aucun service en ligne.
"""
import json
import time
from datetime import date
from pathlib import Path

from utils.file_lock import locked
from utils.message_renderer import N_
from utils.platform_info import tmp_path

BASE_DIR = Path(__file__).resolve().parent.parent
STORE = BASE_DIR / "cache" / "evening.json"
LOCK = tmp_path("pimmich_evening.lock")
KEEP_DAYS, KEEP_WEEKS, MAX_ANSWERS = 30, 8, 40

QUESTIONS = [
    N_("Quel a été le meilleur moment de ta journée ?"), N_("Qu'est-ce qui t'a fait rire aujourd'hui ?"),
    N_("Si tu pouvais manger un seul plat toute la semaine ?"), N_("Quel superpouvoir voudrais-tu pour demain ?"),
    N_("Qui voudrais-tu remercier aujourd'hui ?"), N_("Quel est ton plus vieux souvenir ?"),
    N_("Où partirais-tu si on partait maintenant ?"), N_("Quelle chanson te met de bonne humeur ?"),
    N_("Qu'as-tu appris aujourd'hui ?"), N_("Quel animal serais-tu, et pourquoi ?"),
    N_("Quelle est la chose la plus gentille qu'on t'ait dite ?"), N_("Que ferais-tu avec une journée de 30 heures ?"),
    N_("Quel métier aimerais-tu essayer une journée ?"), N_("Quel film regarderais-tu encore dix fois ?"),
    N_("De quoi es-tu fier cette semaine ?"), N_("Quelle odeur te rappelle l'enfance ?"),
    N_("Si tu étais invisible pendant une heure ?"), N_("Quelle règle inventerais-tu pour la maison ?"),
    N_("Quel est ton endroit préféré dans la maison ?"), N_("Qu'est-ce qui te fait peur, mais pas trop ?"),
    N_("Quelle invention manque au monde ?"), N_("Quel repas de famille était le plus réussi ?"),
    N_("Avec qui voudrais-tu dîner ce soir ?"), N_("Quel petit bonheur attends-tu demain ?"),
    N_("Quel objet sauverais-tu en premier ?"), N_("Quel conseil donnerais-tu à toi-même plus jeune ?"),
    N_("Quelle bêtise n'as-tu jamais avouée ?"), N_("Quel est ton mot préféré ?"),
    N_("Que mettrais-tu dans une capsule temporelle ?"), N_("Plutôt mer, montagne ou canapé ?"),
]
CHALLENGES = [
    N_("Quelque chose de rouge"), N_("Un reflet"), N_("Votre petit-déjeuner"), N_("Une ombre amusante"), N_("Le plus beau ciel de la semaine"),
    N_("Un détail vu de très près"), N_("Un sourire"), N_("Quelque chose qui a votre âge"), N_("Un animal"), N_("Une grimace"),
    N_("Vos chaussures en balade"), N_("Un visage caché dans un objet"), N_("Le plat dont vous êtes fier"), N_("Quelque chose de minuscule"),
    N_("La même pose que sur une vieille photo"), N_("Une porte"), N_("Un arbre"), N_("La nuit"), N_("Ce que vous voyez par la fenêtre"),
    N_("Quelque chose de rond"), N_("Un moment calme"), N_("De l'eau"), N_("Des mains"), N_("Un souvenir retrouvé au fond d'un tiroir"),
    N_("Tout le monde en l'air"), N_("Une photo prise par le plus jeune"),
]


def _load():
    try:
        return json.loads(STORE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"answers": {}, "entries": {}}


def _save(data):
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(STORE)


def question(day=None):
    return QUESTIONS[((day or date.today()).toordinal() * 7) % len(QUESTIONS)]  # 7 et 30 premiers entre eux : toutes y passent


def answers(day=None):
    return _load()["answers"].get((day or date.today()).isoformat(), [])


def answer(device, text, name="", day=None):
    """Réponse d'un téléphone à la question du jour (la dernière remplace la précédente)."""
    from utils.photo_comments import clean
    text = clean(text)
    if not text:
        raise ValueError("réponse vide")
    key = (day or date.today()).isoformat()
    with locked(LOCK):
        data = _load()
        kept = [a for a in data["answers"].get(key, []) if a["device"] != device]
        data["answers"][key] = (kept + [{"device": device, "name": clean(name)[:30], "text": text, "at": int(time.time())}])[-MAX_ANSWERS:]
        data["answers"] = dict(sorted(data["answers"].items())[-KEEP_DAYS:])
        _save(data)


def week(day=None):
    year, number, _weekday = (day or date.today()).isocalendar()
    return f"{year}-{number:02d}"


def challenge(day=None):
    """Défi de la semaine, du lundi au dimanche."""
    return CHALLENGES[((day or date.today()).toordinal() - 1) // 7 * 7 % len(CHALLENGES)]  # 7 et 26 premiers entre eux


def enter(filename, name="", day=None):
    """Note une photo envoyée pour le défi de la semaine (montrée une fois validée)."""
    from utils.photo_comments import clean
    with locked(LOCK):
        data = _load()
        data["entries"].setdefault(week(day), []).append({"file": filename, "name": clean(name)[:30]})
        data["entries"] = dict(sorted(data["entries"].items())[-KEEP_WEEKS:])
        _save(data)


def entries(day=None, prepared=None):
    """Photos du défi déjà validées : [(chemin affichable, prénom)], les plus récentes d'abord."""
    prepared = Path(prepared or BASE_DIR / "static" / "prepared" / "invités")
    found = [(prepared / (Path(e["file"]).stem + ".jpg"), e["name"]) for e in _load()["entries"].get(week(day), [])]
    return [(str(p), name) for p, name in reversed(found) if p.is_file()]
