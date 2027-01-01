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

# Ciel

- `sky.json` : étoiles jusqu'à la magnitude 5, lignes et noms des constellations (fr/en/es/de/ja), tirés de d3-celestial
  (https://github.com/ofrohn/d3-celestial, licence BSD 3 clauses ci-dessous). Sert au « Ciel du soir » (`slideshow/live.py`).

```
Copyright (c) 2015, Olaf Frohn
All rights reserved.

Redistribution and use in source and binary forms, with or without modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice, this list of conditions and the following disclaimer in the documentation and/or other materials provided with the distribution.

3. Neither the name of the copyright holder nor the names of its contributors may be used to endorse or promote products derived from this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

> Ce dossier fait partie d'un fork personnel de [Pimmich](https://github.com/gotenash/pimmich) (usage purement perso).
