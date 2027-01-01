"""
Ordre du diaporama : d'abord les photos vues il y a le plus longtemps (même après un redémarrage), pour qu'une photo
ne revienne pas avant que les autres soient passées. L'ordre change à chaque tour.
"""
import random

MIN_REBUILD = 20  # en dessous, la liste est rejouée telle quelle : la refaire à chaque tour coûterait trop souvent


def arrange(playlist, last_seen, is_message=lambda path: False, rng=None):
    """
    Ordonne `playlist` (une photo favorite ou récente peut y figurer plusieurs fois : ses passages sont espacés
    régulièrement). `last_seen(chemin)` : heure du dernier affichage, 0 si jamais vue.
    """
    rng = rng or random.Random()
    copies = {}
    for path in playlist:
        copies[path] = copies.get(path, 0) + 1
    photos = [p for p in copies if not is_message(p)]
    rng.shuffle(photos)  # départage celles jamais vues, ou vues en même temps
    photos.sort(key=last_seen)
    # Mélange par quarts : l'ordre change à chaque tour, et une photo attend au moins les trois quarts d'un tour
    size = max(2, len(photos) // 4) if len(photos) >= 4 else 1
    mixed = []
    for start in range(0, len(photos), size):
        part = photos[start:start + size]
        rng.shuffle(part)
        mixed += part
    placed = [((i + 0.5) / len(mixed), p) for i, p in enumerate(mixed)]
    placed += [(rng.random(), p) for p in copies if is_message(p)]  # messages : répartis au hasard parmi les photos
    spread = [((at + k / copies[p]) % 1, p) for at, p in placed for k in range(copies[p])]
    return [p for _, p in sorted(spread, key=lambda item: item[0])]
