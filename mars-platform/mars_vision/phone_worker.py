"""Single-job CPU test or remote GPU process. No remote endpoint, model discovery or example data."""
from __future__ import annotations

from base64 import b64encode
import gc
import gzip
import hashlib
import json
import os
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from .io import pack
from .phone_geometry import register, ScanError, segment
from .report import report

PRIVATE = Path(__file__).resolve().parents[2] / "local_only"
WEIGHTS = PRIVATE / "DA3-LARGE-1.1"
DETECTOR = PRIVATE / "maskrcnn.pth"


def read_photos(paths):
    seen, images = set(), []
    for i, path in enumerate(paths, 1):
        try:
            with Image.open(path, formats=("JPEG", "PNG", "WEBP", "HEIF")) as src:
                w, h = src.size
                if min(w, h) < 240 or w*h > 52_000_000 or max(w, h) > 2.3*min(w, h):
                    raise ScanError(f"第 {i} 张尺寸不合适，请用普通相机 1× 拍照（长边不超过短边 2.3 倍，最多 5200 万像素）。")
                src.draft("RGB", (1008, 1008))
                src.thumbnail((1600, 1600))
                image = ImageOps.exif_transpose(src).convert("RGB")
        except ScanError:
            raise
        except Exception as exc:
            raise ScanError(f"第 {i} 张无法解码，请换成 JPEG、HEIC、PNG 或 WebP 照片。") from exc
        if images and abs(image.width/image.height / (images[0].width/images[0].height) - 1) > .03:
            raise ScanError(f"第 {i} 张的方向或比例不同，请整组保持横拍或竖拍。")
        key = hashlib.sha256(image.tobytes()).digest()
        if key in seen:
            raise ScanError(f"第 {i} 张与前面的照片相同，请换一个位置补拍。")
        seen.add(key)
        images.append(image)
    return images


def predict(images, device):
    import torch
    from depth_anything_3.api import DepthAnything3

    if device == "cuda":
        if not torch.cuda.is_available():
            raise ScanError("远端节点没有可用 GPU，请检查资源分配。")
        cls = DepthAnything3
    else:
        class CPUModel(DepthAnything3):
            # Avoid the GPU-oriented autocast path; evaluate the same network in FP32.
            def forward(self, image, *args, **kwargs):
                return self.model(image, *args, **kwargs)
        cls = CPUModel
    model = cls.from_pretrained(str(WEIGHTS)).eval().to(device)
    with torch.inference_mode():
        pred = model.inference(images, process_res=448, use_ray_pose=True)
    if any(getattr(pred, k, None) is None for k in
           ("processed_images", "depth", "conf", "extrinsics", "intrinsics")):
        raise ScanError("本次没有返回完整相机参数、深度或置信图，不能推算空间。")
    return pred


def detect(frames, device):
    import torch
    from torchvision.models.detection import maskrcnn_resnet50_fpn_v2, MaskRCNN_ResNet50_FPN_V2_Weights

    net = maskrcnn_resnet50_fpn_v2(weights=None, weights_backbone=None, box_score_thresh=.5,
                                   box_detections_per_img=32)
    net.load_state_dict(torch.load(DETECTOR, map_location="cpu", weights_only=True))
    net.to(device).eval()
    categories = MaskRCNN_ResNet50_FPN_V2_Weights.COCO_V1.meta["categories"]
    with torch.inference_mode():
        for f in frames:
            img = torch.tensor(f.rgb, device=device).permute(2, 0, 1).float()/255
            result = net([img])[0]
            yield [(categories[int(label)], float(score), mask[0].cpu().numpy() > .55)
                   for label, score, mask in zip(result["labels"], result["scores"], result["masks"])]


def cloud(cap):
    # At most ~30k samples, XYZ (uint16 mm) followed by RGB (uint8), no inferred backs.
    chunks = []
    for frame in cap.frames:
        inside = cap.in_region(frame.world)
        pts, colors = frame.world[inside], frame.rgb[inside]
        step = max(1, int(np.ceil(len(pts)*len(cap.frames)/30000)))
        coords = np.rint(pts[::step]).astype("<u2").view("u1")
        chunks.append(np.column_stack((coords, colors[::step])).tobytes())
    return b64encode(b"".join(chunks)).decode("ascii")


def run(folder, progress, device):
    from pillow_heif import register_heif_opener
    register_heif_opener()
    photos = sorted(folder.glob("*.photo"))
    if not 4 <= len(photos) <= 12:
        raise ScanError("需要同一场景的 4–12 张照片。")
    images = read_photos(photos)
    progress("reconstruct")
    import torch
    torch.set_num_threads(min(6, os.cpu_count() or 1))
    torch.manual_seed(0)
    pred = predict(images, device)
    gc.collect()
    if device == "cuda":
        torch.cuda.empty_cache()
    progress("calibrate")
    cap, quality = register(pred.processed_images, pred.depth, pred.conf, pred.intrinsics,
                            pred.extrinsics, folder.name, (folder/"area").read_text("ascii"))
    del pred, images
    progress("segment")
    cap, classes = segment(cap, detect(cap.frames, device))
    progress("occlusion")
    doc = report(cap, categories=classes)
    doc["calibration"] = quality
    doc["cloud"] = cloud(cap)
    doc["device"] = device
    doc["method"] = "DA3-LARGE-1.1 · Mask R-CNN"
    with gzip.open(folder/"report.json.gz", "wt", encoding="utf8", compresslevel=2) as out:
        json.dump(doc, out, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    (folder/"capture.npz").write_bytes(pack(cap))
