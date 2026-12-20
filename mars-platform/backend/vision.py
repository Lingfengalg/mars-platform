"""混叠复核不落库，不从浏览器接收路径；只缓存可公开复跑的合成示例。"""

from functools import lru_cache
import gzip
import json
from threading import Lock

from fastapi import APIRouter, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from mars_vision.io import MAX_BYTES, pack, unpack
from mars_vision.report import report
from mars_vision.study import capture_study

router = APIRouter(prefix="/api/occlusion")
_lock = Lock()


def _serialize(cap):
    return gzip.compress(json.dumps(report(cap), ensure_ascii=False, separators=(",", ":"),
                                    allow_nan=False).encode(), compresslevel=1, mtime=0)


@lru_cache(maxsize=1)
def _study():
    cap = capture_study()
    return _serialize(cap), pack(cap)


def _respond(request, body):
    headers = {"Cache-Control": "no-store", "Vary": "Accept-Encoding"}
    if "gzip" in request.headers.get("accept-encoding", ""):
        headers["Content-Encoding"] = "gzip"
    else:
        body = gzip.decompress(body)
    return Response(content=body, media_type="application/json", headers=headers)


@router.get("/example")
def example(request: Request):
    with _lock:
        return _respond(request, _study()[0])


@router.get("/example.npz")
def download_example():
    with _lock:
        return Response(content=_study()[1], media_type="application/octet-stream",
                        headers={"Content-Disposition": 'attachment; filename="MARS-clutter-rgbd.npz"'})


def _inspect(raw):
    with _lock:
        try:
            return _serialize(unpack(raw))
        except ValueError as e:
            raise HTTPException(422, "采集包不符合要求，请核对视角、尺寸、单位、内外参与置信图。") from e


@router.post("/inspect")
async def inspect(request: Request):
    if request.headers.get("content-type") != "application/octet-stream":
        raise HTTPException(415, "请提交二进制 NPZ")
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_BYTES:
            raise HTTPException(413, "采集包不能超过 36 MiB")
        raw.extend(chunk)
    return _respond(request, await run_in_threadpool(_inspect, raw))
