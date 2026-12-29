"""Isolated paired capture service. Never mount the ledger or the raw upload directory."""
from __future__ import annotations

import argparse
import asyncio
import base64
from contextlib import ExitStack
import ipaddress
from functools import partial
from pathlib import Path
import secrets
import socket
import tempfile
import uuid

import cv2
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
import uvicorn

from mars_vision.phone_geometry import AREAS

from .phone_link import ROOT, PRIVATE, STAGES, run_job, ssh_command

MAX_FILE = 24*1024**2
MAX_BATCH = 144*1024**2
PUBLIC = {"phone.js", "phone.css", "occlusion.js", "occlusion.css", "styles.css", "occlusion.html"}


def qr(url):
    code = cv2.QRCodeEncoder_create().encode(url)
    code = cv2.copyMakeBorder(code, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255)
    ok, png = cv2.imencode(".png", cv2.resize(code, None, fx=6, fy=6, interpolation=cv2.INTER_NEAREST))
    if not ok:
        raise HTTPException(500, "无法生成二维码")
    return base64.b64encode(png).decode()


class Batch:
    def __init__(self, root, area, count):
        self.tmp = tempfile.TemporaryDirectory(dir=root, prefix="scan_")
        self.path = Path(self.tmp.name)
        self.id = uuid.uuid4().hex
        (self.path/"area").write_text(area, "ascii")
        self.count = count
        self.received = self.size = 0
        self.stage = "upload"
        self.message = ""
        self.busy = False
        self.task = None

    def status(self):
        if self.stage in STAGES and (self.path/"step").is_file():
            step = (self.path/"step").read_text("ascii")
            if step in STAGES:
                self.stage = step
        return {"id": self.id, "count": self.count, "received": self.received,
                "stage": self.stage, "message": self.message}

    async def compute(self, runner):
        try:
            await asyncio.to_thread(runner, self.path)
            if not all((self.path/f).is_file() for f in ("report.json.gz", "capture.npz")):
                raise RuntimeError("incomplete")
            self.stage = "done"
        except Exception:
            issue = self.path/"issue"
            self.message = (issue.read_text("utf8") if issue.is_file() else
                            "处理未完成，请在电脑检查远端 SSH 连接、实例剩余时间和模型环境。未使用示例结果。")
            self.stage = "failed"
        finally:
            for photo in self.path.glob("*.photo"):
                photo.unlink(missing_ok=True)


def create_app(address, port, root, *, runner):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    desktop = f"127.0.0.1:{port}"
    origin = f"{address}:{port}"
    token = secrets.token_urlsafe(32)
    batch = None

    @app.middleware("http")
    async def access(req: Request, call_next):
        host = req.headers.get("host")
        denied = (host not in {origin, desktop}
                  or req.headers.get("origin", "http://"+host) != "http://"+host)
        if req.url.path == "/api/pair":
            denied |= (host != desktop or not req.client or req.client.host != "127.0.0.1"
                       or req.headers.get("x-mars") != "pair")
        elif req.url.path.startswith("/api/"):
            denied |= not secrets.compare_digest(req.headers.get("authorization", "").encode(),
                                                  ("Bearer "+token).encode())
        if denied:
            return JSONResponse({"detail": "请重新扫描电脑上的二维码配对。"}, 403)
        resp = await call_next(req)
        resp.headers.update({"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                             "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
                             "Content-Security-Policy": "default-src 'self'; img-src 'self' data: blob:; "
                                                        "style-src 'self' 'unsafe-inline'; frame-ancestors 'none'"})
        return resp

    @app.get("/")
    def page():
        return FileResponse(ROOT/"frontend/phone.html")

    @app.get("/static/{name}")
    def asset(name: str):
        if name not in PUBLIC:
            raise HTTPException(404)
        return FileResponse(ROOT/"frontend"/name)

    @app.post("/api/pair")
    def pair():
        url = f"http://{origin}/"
        return {"token": token, "url": url, "qr": qr(url+"#"+token) if origin != desktop else None}

    @app.get("/api/status")
    async def status():
        return batch.status() if batch else {"stage": "idle"}

    @app.post("/api/batches/{area}/{count}")
    async def begin(area: str, count: int):
        nonlocal batch
        if area not in AREAS or not 4 <= count <= 12:
            raise HTTPException(400, "请选择工作范围和 4–12 张照片。")
        if batch:
            raise HTTPException(409, "已有一批照片，请等待或清除上一批。")
        batch = Batch(root, area, count)
        return batch.status()

    def current(job):
        if not batch or batch.id != job:
            raise HTTPException(404, "本批已清除，请回到采集页。")
        return batch

    @app.put("/api/batches/{job}/{number}")
    async def receive(job: str, number: int, req: Request):
        b = current(job)
        if b.busy or b.stage != "upload" or number != b.received:
            raise HTTPException(409, "照片顺序已变化，请刷新。")
        b.busy = True
        path = b.path/f"{number:02}.photo"
        try:
            size = 0
            async with asyncio.timeout(120):
                with path.open("wb") as out:
                    async for chunk in req.stream():
                        size += len(chunk)
                        if size > MAX_FILE or size+b.size > MAX_BATCH:
                            raise HTTPException(413, "照片过大：单张最多 24 MiB，整批最多 144 MiB。")
                        out.write(chunk)
            if not size:
                raise HTTPException(400, "空文件，请重新选择。")
            b.size += size
            b.received += 1
            if b.received == b.count:
                b.stage = "decode"
                b.task = asyncio.create_task(b.compute(runner))
            return b.status()
        except TimeoutError:
            raise HTTPException(408, "传输超时，请检查 Wi-Fi。")
        finally:
            if b.received == number:
                path.unlink(missing_ok=True)
            b.busy = False

    @app.get("/api/result/{job}/{name}")
    async def result(job: str, name: str):
        b = current(job)
        if b.stage != "done" or name not in {"report", "capture"}:
            raise HTTPException(409, "结果尚未就绪。")
        if name == "report":
            return FileResponse(b.path/"report.json.gz", media_type="application/json",
                                headers={"Content-Encoding": "gzip"})
        return FileResponse(b.path/"capture.npz", media_type="application/octet-stream")

    @app.delete("/api/batches/{job}")
    async def clear(job: str):
        nonlocal batch
        b = current(job)
        if b.busy or b.stage in STAGES or (b.task and not b.task.done()):
            raise HTTPException(409, "正在处理，请稍后再清除。")
        b.tmp.cleanup()
        batch = None
        return {"stage": "idle"}

    return app


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--ssh", required=True, help="已验证的远端 SSH 主机别名")
    parser.add_argument("--lan", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8098)
    args = parser.parse_args()
    ip = ipaddress.IPv4Address(args.lan)
    # RFC 1918 network prefixes only, not deployment addresses. Bind only an explicit local interface.
    if args.lan != "127.0.0.1" and not any(ip in ipaddress.ip_network(cidr) for cidr in
                                            ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
        parser.error("请选择本机私有 Wi-Fi IPv4 地址")
    PRIVATE.mkdir(exist_ok=True)
    app = create_app(args.lan, args.port, PRIVATE, runner=partial(run_job, command=ssh_command(args.ssh)))
    with ExitStack() as stack:
        sockets = []
        for addr in dict.fromkeys(("127.0.0.1", args.lan)):
            sock = stack.enter_context(socket.socket())
            sock.bind((addr, args.port))
            sock.listen(32)
            sock.setblocking(False)
            sockets.append(sock)
        print(f"电脑配对页 http://127.0.0.1:{args.port}/", flush=True)
        config = uvicorn.Config(app, proxy_headers=False, access_log=False, limit_concurrency=24)
        uvicorn.Server(config).run(sockets=sockets)


if __name__ == "__main__":
    main()
