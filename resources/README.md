# Modèles

- `face_detection_yunet_2023mar.onnx` : détecteur de visages YuNet (OpenCV Zoo, licence MIT,
  https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet). Sert au recadrage
  intelligent qui garde les visages entiers (`utils/faces.py`).

- SFace (`face_recognition_sface_2021dec.onnx`, 37 Mo, OpenCV Zoo, licence Apache 2.0,
  https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface) n'est pas dans le dépôt : la page
  Prénoms le télécharge à la demande et vérifie son empreinte (`utils/family.py`).

# Cartes

- `world_countries.json` : contours des pays, Natural Earth 1:50m (domaine public, https://www.naturalearthdata.com/),
  coordonnées arrondies à 0,01° et noms des pays en fr/en/es/de/ja. Fond de carte hors ligne de la carte des voyages
  (administration) et des cartes dessinées sur le cadre (`utils/trips.py`, `utils/trip_map.py`).

> Ce dossier fait partie d'un fork personnel de [Pimmich](https://github.com/gotenash/pimmich) (usage purement perso).
