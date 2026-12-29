"""离线交换包。仅接收固定键、定长数组的 NPZ；不解压到文件系统、不接受路径/网址/对象序列化。"""

from __future__ import annotations

from io import BytesIO
from zipfile import BadZipFile, ZipFile
import json
import zlib

import numpy as np

from .capture import Camera, Capture, Frame

SCHEMA = "mars.rgbd.v1"
MAX_BYTES = 36*1024**2
KEYS = {"meta", "intrinsics", "axes", "eye_mm", "rgb", "depth_mm", "confidence"}
FIELDS = {"schema", "units", "depth", "coordinates", "capture_id", "extent_mm",
          "view_ids", "cell_mm", "scale_mm_per_unit", "noise_mm"}


def pack(cap):
    cap.validate()
    meta = dict(schema=SCHEMA, units="mm", depth="camera_z", coordinates="floor_xyz",
                capture_id=cap.capture_id, extent_mm=cap.extent_mm, cell_mm=cap.cell_mm,
                scale_mm_per_unit=cap.scale_mm_per_unit, noise_mm=cap.noise_mm,
                view_ids=[f.view for f in cap.frames])
    arrays = {"meta": np.frombuffer(json.dumps(meta, allow_nan=False).encode(), np.uint8)}
    for name in ("intrinsics", "axes", "eye_mm"):
        arrays[name] = np.stack([getattr(f.cam, name) for f in cap.frames]).astype("<f8")
    for name, dtype in (("rgb", "u1"), ("depth_mm", "<f4"), ("confidence", "<f4"), ("labels", "<u2")):
        if getattr(cap.frames[0], name) is not None:
            arrays[name] = np.stack([getattr(f, name) for f in cap.frames]).astype(dtype)
    raw = BytesIO()
    np.savez_compressed(raw, **arrays)
    return raw.getvalue()


def _array(z, entry):
    # np.load 之前核对头部、实际字节数和类型，防止伪造形状导致超额分配。
    with z.open(entry) as raw:
        version = np.lib.format.read_magic(raw)
        if version != (1, 0):
            raise ValueError("需采用标准 NPY 1.0 小数组")
        shape, _, dtype = np.lib.format.read_array_header_1_0(raw, max_header_size=1024)
        if (len(shape) > 4 or not shape or dtype.str not in {"|u1", "<u2", "<f4", "<f8"}
                or any(type(d) is not int or d <= 0 or d > 8192 for d in shape)):
            raise ValueError("采集数组维度、类型不受支持")
        from math import prod
        if prod(shape)*dtype.itemsize + raw.tell() != entry.file_size:
            raise ValueError("数组与声明大小不符")
    return np.load(BytesIO(z.read(entry)), allow_pickle=False, max_header_size=1024)


def unpack(raw):
    if len(raw) > MAX_BYTES:
        raise ValueError("采集包超过 36 MiB，请降低视角分辨率")
    try:
        with ZipFile(BytesIO(raw)) as z:
            entries = z.infolist()
            keys = {entry.filename.removesuffix(".npy") for entry in entries}
            if (keys not in (KEYS, KEYS | {"labels"}) or len(entries) != len(keys)
                    or any(v.filename not in {k+".npy" for k in keys} or v.compress_type not in (0, 8)
                           or v.flag_bits & 1 for v in entries) or sum(v.file_size for v in entries) > MAX_BYTES):
                raise ValueError("NPZ 内容、名称、压缩方式或总量不符合采集规范")
            values = {v.filename[:-4]: _array(z, v) for v in entries}
        meta = values.pop("meta")
        if meta.dtype != np.uint8 or meta.ndim != 1 or meta.size > 8192:
            raise ValueError("采集元数据需为 UTF-8 字节向量")
        obj = json.loads(meta.tobytes().decode("utf-8"))
        if (not isinstance(obj, dict) or set(obj) != FIELDS or obj["schema"] != SCHEMA or obj["units"] != "mm"
                or obj["depth"] != "camera_z" or obj["coordinates"] != "floor_xyz"):
            raise ValueError("需要同批已标定的 floor_xyz 毫米光轴深度；不能猜单位或重复缩放")
        names = obj["view_ids"]
        if (not isinstance(names, list) or not 1 <= len(names) <= 12
                or not isinstance(obj["extent_mm"], list) or len(obj["extent_mm"]) != 3
                or not all(type(x) in (float, int) for x in (*obj["extent_mm"], obj["cell_mm"],
                                                              obj["scale_mm_per_unit"], obj["noise_mm"]))):
            raise ValueError("检查视角清单、工作范围和尺度")
        if (any(len(v) != len(names) for v in values.values()) or values["depth_mm"].ndim != 3
                or any(values[k].dtype.kind != "f" for k in ("intrinsics", "axes", "eye_mm", "depth_mm", "confidence"))
                or "labels" in values and values["labels"].dtype.kind != "u"):
            raise ValueError("检查相机、视角、颜色与深度的顺序和数据类型")
        frames = []
        for i, name in enumerate(names):
            cam = Camera(*(values[k][i].astype(float) for k in ("eye_mm", "axes", "intrinsics")))
            frames.append(Frame(name, cam, values["rgb"][i], values["depth_mm"][i], values["confidence"][i],
                                values["labels"][i] if "labels" in values else None))
        return Capture(obj["capture_id"], tuple(obj["extent_mm"]), obj["cell_mm"], obj["scale_mm_per_unit"],
                       tuple(frames), obj["noise_mm"]).validate()
    except (BadZipFile, OSError, EOFError, TypeError, IndexError, KeyError, zlib.error, OverflowError,
            UnicodeError, json.JSONDecodeError, RecursionError, NotImplementedError) as e:
        raise ValueError("采集包不完整或格式不匹配，请对照示例包") from e
