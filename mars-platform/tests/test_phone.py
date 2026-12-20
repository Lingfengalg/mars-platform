import gzip
from io import BytesIO
import time

from fastapi.testclient import TestClient
import numpy as np
from PIL import Image
import pytest

from backend import phone
from backend.phone_link import request, response, ssh_command
from mars_vision.phone_geometry import register, segment, ScanError
from mars_vision.phone_node import receive
from mars_vision.phone_worker import read_photos
from mars_vision.report import report
from mars_vision.study import capture_study

LOCAL = "http://127.0.0.1:8098"
LAN = "camera.invalid"  # Reserved non-routable test hostname; no physical network required.


def client_for(root, runner):
    app = phone.create_app(LAN, 8098, root, runner=runner)
    return TestClient(app, base_url=LOCAL, client=("127.0.0.1", 4500))


def pair(c):
    info = c.post("/api/pair", headers={"x-mars": "pair"}).json()
    assert info["qr"] and info["url"] == f"http://{LAN}:8098/"
    c.headers["Authorization"] = "Bearer "+info["token"]


def test_isolated_and_paired_only(tmp_path):
    with client_for(tmp_path, None) as c:
        assert c.get("/").is_success
        assert c.get("/static/phone.js").is_success
        assert c.get("/api/status").status_code == 403
        assert c.post("/api/pair", headers={"host": LAN+":8098", "x-mars": "pair"}).status_code == 403
        assert c.post("/api/pair", headers={"origin": "http://other", "x-mars": "pair"}).status_code == 403
        pair(c)
        assert c.get("/api/status", headers={"host": LAN+":8098"}).json() == {"stage": "idle"}
        assert c.get("/api/scenes").status_code == c.get("/static/app.js").status_code == 404
        assert c.post("/api/batches/desk/13").status_code == 400
        assert c.post("/api/batches/other/5").status_code == 400
        assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("fail", [True, False])
def test_last_upload_starts_once_and_results_scoped(tmp_path, monkeypatch, fail):
    calls = []
    monkeypatch.setattr(phone, "MAX_FILE", 4)
    monkeypatch.setattr(phone, "MAX_BATCH", 8)

    def runner(path):
        calls.append(path)
        assert len(list(path.glob("*.photo"))) == 4
        if fail:
            (path/"issue").write_text("需要补拍", "utf8")
            raise ValueError("internal detail")
        (path/"report.json.gz").write_bytes(gzip.compress(b'{"test":true}'))
        (path/"capture.npz").write_bytes(b"test")

    with client_for(tmp_path, runner) as c:
        pair(c)
        job = c.post("/api/batches/desk/4").json()["id"]
        assert c.post("/api/batches/floor/4").status_code == 409
        url = "/api/batches/"+job
        assert c.put(url+"/1", content=b"1").status_code == 409
        assert c.put(url+"/0", content=b"").status_code == 400
        assert c.put(url+"/0", content=b"12345").status_code == 413
        for i in range(3):
            assert c.put(url+f"/{i}", content=b"xx").is_success
        assert not calls
        assert c.put(url+"/3", content=b"xxx").status_code == 413
        assert c.put(url+"/3", content=b"xx").is_success
        assert c.put(url+"/3", content=b"xx").status_code == 409
        for _ in range(100):
            state = c.get("/api/status").json()
            if state["stage"] in ("done", "failed"):
                break
            time.sleep(.01)
        assert state["stage"] == ("failed" if fail else "done")
        result = c.get(f"/api/result/{job}/report")
        if fail:
            assert result.status_code == 409 and state["message"] == "需要补拍"
        else:
            assert result.json() == {"test": True}
        assert len(calls) == 1 and not list(calls[0].glob("*.photo"))
        assert c.delete(url).is_success
        assert c.get(f"/api/result/{job}/report").status_code == 404
        assert not list(tmp_path.iterdir())


def test_binary_link(tmp_path):
    (tmp_path/"area").write_text("floor", "ascii")
    for i in range(4):
        (tmp_path/f"{i}.photo").write_bytes(bytes([0, 10, 255, i]))
    dest = tmp_path/"reception"
    dest.mkdir()
    buf = BytesIO()
    request(tmp_path, buf)
    receive(buf, dest)
    assert (dest/"03.photo").read_bytes() == bytes([0, 10, 255, 3])
    with pytest.raises(ValueError):
        receive(BytesIO(buf.getvalue()[:-2]), dest)
    with pytest.raises(ValueError):
        response(dest, BytesIO(b'{"sizes":[4,4]}\n12345'))
    with pytest.raises(ValueError):
        ssh_command("-oProxyCommand=false")
    assert "--remote-gpu" in ssh_command("mars-4090")[-1]


def test_decode_orientation_and_duplicates(tmp_path):
    image = Image.new("RGB", (400, 300))
    exif = Image.Exif()
    exif[274] = 6
    path = tmp_path/"image.photo"
    image.save(path, "JPEG", exif=exif)
    assert read_photos([path])[0].size == (300, 400)
    with pytest.raises(ScanError, match="相同"):
        read_photos([path, path])
    path.write_bytes(b"not a photo")
    with pytest.raises(ScanError, match="解码"):
        read_photos([path])


def test_missing_paper_or_parallax_never_guesses_units():
    h, w = 240, 320
    rgb = np.zeros((4, h, w, 3), "u1")
    depth = np.ones((4, h, w))
    k = np.repeat([[[300, 0, 160], [0, 300, 120], [0, 0, 1]]], 4, axis=0)
    ext = np.repeat(np.eye(4)[None], 4, axis=0)
    for paper in (False, True):
        if paper:
            rgb[:, 80:144, 110:200] = 255
        with pytest.raises(ScanError, match="A4"):
            register(rgb, depth, depth, k, ext, "test", "desk")


def test_real_model_archive_geometry_only():
    archive = phone.ROOT.parent/"ai-storage-assistant/role_a_recon/outputs/A_run_08_da3large_syn8"
    with np.load(archive/"da3_cameras.npz") as d, np.load(archive/"pointmaps.npz") as b:
        cap, diag = register(b["colors"], d["depth"], b["conf"], d["intrinsics"],
                             d["extrinsics"], "archive", "desk")
    assert len(diag["views"]) >= 3 and not diag["height_verified"]
    assert all(f.cam.eye_mm[2] > 0 for f in cap.frames)


def test_semantics_follow_3d_not_local_numbers():
    cap, gt, _ = capture_study(views=["front", "front_left", "front_right", "high"], truth=True)
    detections = []
    for i, f in enumerate(cap.frames):
        masks = gt[f.view][0]
        detections.append([("bottle", .91, masks == 7), ("cup", .88, masks == 6)][::(-1)**i])
    cap, classes = segment(cap, detections)
    doc = report(cap, categories=classes)
    assert any(t.get("category") == "瓶子" for t in doc["tracks"])
    assert any("category" not in t for t in doc["tracks"])
    assert not doc["execution_authorized"]


def test_ssh_config_is_local_only_and_explicit(tmp_path, monkeypatch):
    monkeypatch.delenv("MARS_SSH_CONFIG", raising=False)
    original = ssh_command("mars-node")
    assert "-F" not in original and "StrictHostKeyChecking=yes" in original
    monkeypatch.setenv("MARS_SSH_CONFIG", "relative")
    with pytest.raises(ValueError):
        ssh_command("mars-node")
    config = tmp_path/"trusted config"
    monkeypatch.setenv("MARS_SSH_CONFIG", str(config))
    with pytest.raises(ValueError):
        ssh_command("mars-node")
    config.write_text("Host mars-node\n", encoding="ascii")
    cmd = ssh_command("mars-node")
    assert cmd[1:3] == ["-F", str(config)]
    assert cmd[3:] == original[1:]
