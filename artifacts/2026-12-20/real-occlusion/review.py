"""Produce a private, portable real-data viewer without serving the dataset or checking it in."""
from base64 import b64decode, b64encode
from collections import Counter
import json
from pathlib import Path
from zipfile import ZipFile

import cv2
import numpy as np

from evaluate import match, truth, OUT
from prepare import DATA, DATASETS, scenes, image


def png(mask):
    return b64encode(cv2.imencode(".png", mask)[1]).decode("ascii")


def data():
    results = json.loads((DATA/"scores.json").read_text("utf8"))
    scores = {row["scene"]: row for row in results}
    for name, (filename, _) in DATASETS.items():
        with ZipFile(DATA/filename) as z:
            counts = Counter(f.rsplit("_", 1)[0] for f in z.namelist() if "/mask_visib/" in f and f.endswith(".png"))
            for key, folder, cam, take in scenes(name, z):
                s = scores[key]
                doc = None if "failure" in s else json.loads((OUT/(key+".json")).read_text("utf8"))
                frames = []
                for j, frame in enumerate(take):
                    if doc:
                        h, w = doc["height"], doc["width"]
                        record = doc["frames"][j]
                        photo = record["photo"]
                        pred = np.frombuffer(b64decode(record["labels"]), "u1").reshape(h, w)
                    else:
                        raw = image(z, f"{folder}/rgb/{frame:06}.png")
                        w, h = 448, round(448*raw.shape[0]/raw.shape[1])
                        photo = b64encode(cv2.imencode(".jpg", cv2.resize(raw, (w, h)))[1]).decode("ascii")
                        pred = np.zeros((h, w), "u1")
                    seen, _ = truth(z, folder, frame, (w, h), counts[f"{folder}/mask_visib/{frame:06}"])
                    reference = np.zeros((h, w), "u1")
                    for k, mask in enumerate(seen, 1):
                        reference[mask] = k
                    pairs = match(pred, seen)
                    frames.append(dict(photo=photo, pred=png(pred), gt=png(reference),
                                       matched={str(i): t+1 for i, t in pairs.items()}))
                yield dict(score=s, frames=frames)


if __name__ == "__main__":
    html = Path(__file__).with_name("review.html").read_text("utf8")
    bundle = json.dumps(list(data()), ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    (OUT/"index.html").write_text(html.replace("/*MARS_RECORDS*/[]", bundle), encoding="utf8")
