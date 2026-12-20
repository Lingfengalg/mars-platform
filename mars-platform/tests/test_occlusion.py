"""混叠分件、遮挡图、负对照、盲区和导入边界。"""

from dataclasses import replace
from io import BytesIO

import numpy as np
import pytest

from mars_vision.io import pack, unpack
from mars_vision.identity import associate
from mars_vision.occlusion import possible_stacks
from mars_vision.report import inspect_capture
from mars_vision.study import capture_study
from mars_vision.volume import CLEAR, CONFLICT, SHADOW, SINGLE, SURFACE


@pytest.fixture(scope="module")
def study():
    cap, truth, items = capture_study(truth=True)
    assert all(f.labels is None for f in cap.frames)
    return cap, truth, items, inspect_capture(cap)


def matched(cap, truth, assoc):
    table = {}
    for t in assoc.tracks:
        targets = np.concatenate([truth[f.view][0][ids == t.key] for f, ids in zip(cap.frames, assoc.maps)])
        counts = np.bincount(targets)
        assert counts.max() > .95*len(targets)
        table[t.key] = int(counts.argmax())
    return table


def test_blind_detection_and_opposing_sightlines(study):
    cap, gt, items, (assoc, occ, vol) = study
    table = matched(cap, gt, assoc)
    assert len(table) == 12 and set(table.values()) == set(range(1, len(items)))
    assert len(occ[0].visible) == 9
    edges = [{(table[e["front"]], table[e["back"]]) for e in o.edges} for o in occ]
    assert {(4, 6), (4, 11), (1, 10)} <= edges[0]
    assert (10, 1) in set.union(*edges[1:])
    assert 6 not in {table[k] for k in occ[0].visible}
    assert 6 in {table[k] for k in occ[0].ghosts}
    stacks = {(table[e["base"]], table[e["top"]]) for e in possible_stacks(cap, assoc)}
    assert stacks == {(1, 2), (2, 3), (4, 5)}
    assert not vol.blocked
    assert (vol.cells[vol.shadows[0] > 0] == CLEAR).any()
    assert (vol.cells[vol.shadows[0] > 0] == SHADOW).any()


def test_sealed_item_has_no_observable_signal(study):
    cap, _, _, (_, _, vol) = study
    empty = capture_study(concealed=False)
    for a, b in zip(cap.frames, empty.frames):
        for name in ("rgb", "depth_mm", "confidence"):
            assert np.array_equal(getattr(a, name), getattr(b, name))
    assert not np.isin(vol.cells[3:10, 15:23, 20:28], [CLEAR, SINGLE, SURFACE]).any()


def test_duplicate_view_is_not_independent_space_evidence(study):
    cap, _, _, _ = study
    f = cap.frames[0]
    for frames in [(f,), (f, replace(f, view="copy"))]:
        assoc, occ, vol = inspect_capture(replace(cap, frames=frames))
        assert not (vol.cells == CLEAR).any()
        assert not occ[0].edges
        assert not (vol.cells == CONFLICT).any()


def test_unsegmented_foreground_still_blocks_rays(study):
    cap, _, _, _ = study
    f = cap.frames[0]
    blank = replace(f, labels=np.zeros(f.valid.shape, np.uint16))
    assoc, _, vol = inspect_capture(replace(cap, frames=(blank,)))
    assert not assoc.tracks
    assert (vol.shadows[0] == -1).any()
    assert (vol.cells == SURFACE).any() and not (vol.cells == CLEAR).any()


def test_local_ids_shuffled_and_input_reversed():
    cap, gt, items = capture_study(masks=True, truth=True)
    for frames in (cap.frames, cap.frames[::-1]):
        c = replace(cap, frames=frames)
        a = associate(c)
        assert sorted(matched(c, gt, a).values()) == list(range(1, len(items)))


def test_no_backfill_on_coplanar_or_single_view(study):
    cap = study[0]
    a = associate(replace(cap, frames=cap.frames[:1]))
    assert len(a.tracks) == 9 and all("single_view" in t.flags for t in a.tracks)
    assert not a.planes


def test_npz_roundtrip_and_malformed_inputs(study):
    cap = replace(study[0], frames=study[0].frames[:1])
    saved = pack(cap)
    loaded = unpack(saved)
    assert np.array_equal(loaded.frames[0].world, cap.frames[0].world, equal_nan=True)
    with np.load(BytesIO(saved), allow_pickle=False) as raw:
        fields = dict(raw)
    for patch in ({"meta": np.frombuffer(fields["meta"].tobytes().replace(b'"mm"', b'"m"'), np.uint8)},
                  {"depth_mm": fields["depth_mm"][:, :, :-1]}, {"labels": np.ones((1,), dtype=object)},
                  {"axes": -fields["axes"]}, {"extra": np.zeros(1)}, {"confidence": np.zeros_like(fields["confidence"])}):
        out = BytesIO()
        np.savez(out, **{**fields, **patch})
        with pytest.raises(ValueError):
            unpack(out.getvalue())
    with pytest.raises(ValueError):
        unpack(b"not an npz")


def test_http_inspect_without_writing_a_scene():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from backend.vision import router
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as api:
        head = {"Content-Type": "application/octet-stream"}
        assert api.post("/api/occlusion/inspect", content=b"no", headers=head).status_code == 422
        cap = capture_study(views=["front"])
        r = api.post("/api/occlusion/inspect", content=pack(cap), headers=head)
        assert r.status_code == 200 and r.headers["Cache-Control"] == "no-store"
        body = r.json()
        assert not body["execution_authorized"] and body["clear_cells"] == 0 and len(body["frames"]) == 1
