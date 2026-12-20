"""One public CC0 mug photo, cropped only by thumbnail. Not an occlusion benchmark."""
import os
os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
from pathlib import Path
import sys
from types import SimpleNamespace

import numpy as np
from PIL import Image, ImageOps
import torch

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT/"mars-platform"))
from mars_vision.phone_worker import detect

if __name__ == "__main__":
    torch.set_num_threads(4)
    base = ROOT/"ai-storage-assistant/integration_lab/mars_cad_c_delivery"
    photo = next(base.glob("02*/public_images/img_pub_02.jpg"))
    with Image.open(photo) as src:
        img = ImageOps.exif_transpose(src).convert("RGB")
        img.thumbnail((448, 448))
    result = next(detect([SimpleNamespace(rgb=np.asarray(img))], "cpu"))
    print([(category, round(score, 4), int(mask.sum())) for category, score, mask in result])
