"""物品建模回归：几何而不是渲染截图作为主要断言。"""

import json
import struct
from base64 import b64encode
from typing import get_args

import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from mars_core.catalog import NewCabinet, NewObject, add_object, new_cabinet
from mars_core.glb import glb_bytes
from mars_core.model_files import MeshFile, from_file
from mars_core.object_models import item_mesh, stl_bytes, template
from mars_core.pipeline import build_dorm_35cm_triarm_scene
from mars_core.resting import check_resting_pose
from mars_core.stage_planner import compute_storage_plan
from mars_core.scan_surface import RegisteredScan, reconstruct
from mars_core.schemas import ItemL2Geometry, ObjectMesh, Profile, SilhouetteSet
from mars_core.shape_study import build_shape_study, pitcher_scan, vase_outline, wrench_outline
from mars_core.silhouettes import from_silhouettes, pack_mask, unpack_mask


@pytest.fixture(scope="module")
def study():
    return build_shape_study()


def file_body(data, fmt="stl", units="mm", axis="Z"):
    return MeshFile(format=fmt, data_base64=b64encode(data).decode(), units=units, up_axis=axis)


def geometry_stats(mesh):
    xyz = np.asarray(mesh.vertices_mm)
    faces = np.asarray(mesh.triangles)
    triangles = xyz[faces]
    normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    assert np.min(np.linalg.norm(normals, axis=1)) > 1e-10
    # 每条边有且仅有两个三角形以相反方向经过。
    edges = faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)
    directed = edges[:, 0] * len(xyz) + edges[:, 1]
    assert np.unique(directed).size == len(directed)
    assert np.array_equal(np.sort(directed), np.sort(edges[:, 1] * len(xyz) + edges[:, 0]))
    assert np.sum(normals * triangles[:, 0]) > 0
    return len(xyz) - len(edges) // 2 + len(faces)


@pytest.mark.parametrize("profile", get_args(Profile))
def test_profile_geometry_and_export(profile):
    mesh = template(profile)
    assert mesh.source == "parametric" and mesh.sample_count == 0
    assert 32 <= len(mesh.triangles) <= 600
    geometry_stats(mesh)
    assert np.ptp(mesh.vertices_mm, axis=0) == pytest.approx([100, 100, 100])
    stl = stl_bytes(mesh)
    assert len(stl) == 84 + 50 * len(mesh.triangles)
    assert int.from_bytes(stl[80:84], "little") == len(mesh.triangles)
    imported, dims = from_file(file_body(stl))
    assert dims == pytest.approx([100, 100, 100])
    tri = np.asarray(mesh.vertices_mm)[np.asarray(mesh.triangles)]
    back = np.asarray(imported.vertices_mm)[np.asarray(imported.triangles)]
    assert np.allclose(tri, back, atol=1e-5)


@pytest.mark.parametrize("which,chi", [(0, 0), (1, 2), (2, 0)])
def test_actual_curved_geometry_and_holes(study, which, chi):
    item = study.items[which]
    mesh = item_mesh(item)
    assert mesh.source == ("synthetic_point_surface" if which == 0 else "silhouette")
    assert mesh.source_digest and not item.geometry.profile
    assert np.all(np.abs(np.asarray(mesh.vertices_mm)) <= np.array(item.geometry.dims_mm) / 2 + 1e-5)
    # 这三个固定样例：壶耳和扳手贯穿孔保留，花瓶为无孔回转体。不是对任意扫描可打印的承诺。
    assert geometry_stats(mesh) == chi
    assert item.review_status == "draft"
    assert not item.attributes.vote_runs
    assert len(stl_bytes(mesh)) == 84 + 50 * len(mesh.triangles)


def test_analytic_scan_is_not_fitted_to_a_box_or_double_scaled(study):
    original = pitcher_scan()
    pts = np.asarray(original.points)
    body = original.model_copy(update={"scale_mm_per_unit": 850})
    cab = new_cabinet(NewCabinet(title="试验", inner_mm=(520, 230, 280), board_mm=16))
    item = add_object(cab, NewObject(name="自定义名字", comp_id="comp_01", scan=body))
    g = item.geometry
    assert g.surface.source == "point_surface"
    assert g.point_count == len(pts) == 28860 and len(g.surface.preview_mm) == 1536
    assert g.surface.observed_span_mm == pytest.approx(np.ptp(pts, axis=0))
    assert g.dims_mm == study.items[0].geometry.dims_mm
    assert g.surface.triangles == study.items[0].geometry.surface.triangles
    assert np.all(np.abs(pts - g.center_before_mm) <= np.asarray(g.dims_mm) / 2)
    assert g.unreliable_axes == ["X", "Y", "Z"]
    assert g.surface.pitch_mm < 4
    with pytest.raises(ValueError, match="批次"):
        add_object(cab, NewObject(name="另一件", comp_id="comp_01", scan=original))


def test_no_large_unobserved_backface_is_filled():
    theta, height = np.meshgrid(np.linspace(-np.pi, 0, 110), np.linspace(0, 125, 86))
    points = np.column_stack([(40 * np.cos(theta)).ravel(), (40 * np.sin(theta)).ravel(), height.ravel()])
    g = reconstruct(points, "o", "c")
    xyz = np.asarray(g.surface.vertices_mm) + g.center_before_mm
    assert xyz[:, 1].max() < 2 * g.surface.pitch_mm
    assert not np.any((np.abs(xyz[:, 0]) < 20) & (xyz[:, 1] > -18))
    assert not g.symmetry_completed


@pytest.mark.parametrize("bad", [{"units": "m"}, {"coordinate_frame": "camera"}, {"scale_mm_per_unit": 0},
                                {"resolution": 1000}, {"points": [[0, 1, float("inf")]] * 121}])
def test_registered_scan_contract(bad):
    data = dict(capture_id="a", units="mm", coordinate_frame="cabinet_l25",
                points=[[0, 1, 2]] * 121, scale_mm_per_unit=1)
    with pytest.raises(ValidationError):
        RegisteredScan(**(data | bad))


def test_do_not_invent_thickness_or_mix_sources():
    u, v = np.mgrid[:19, :18]
    pts = np.column_stack([u.ravel(), v.ravel(), (u + v).ravel()])
    for points in [pts, np.full((125, 3), 1.0), pts[:90], pts.astype(float) + np.nan]:
        with pytest.raises(ValueError):
            reconstruct(points, "o", "c")
    c = new_cabinet(NewCabinet(title="单格", inner_mm=(350, 300, 450), board_mm=16))
    with pytest.raises(ValueError):
        add_object(c, NewObject(name="不能混用", comp_id="comp_01", outline=wrench_outline(), profile="case"))
    assert not c.items
    with pytest.raises(ValidationError):
        ItemL2Geometry(item_id="xx", dims_mm=(1, 10, 30), center_before_mm=(50, 60, 80), surface=template("mug"))


def test_bad_topology_cannot_be_rendered():
    original = template("mug").model_dump()
    for bad in ({"triangles": [(1, 1, 2)] * len(original["triangles"])},
                {"triangles": [(0, 1, 90000)] * len(original["triangles"])}, {"sections": []}):
        with pytest.raises(ValidationError):
            ObjectMesh(**(original | bad))


def test_masks_require_one_connected_shape_and_declared_views():
    mask = np.zeros((256, 256), dtype=bool)
    mask[20:150, 30:180] = True
    mask[190:220, 180:215] = True
    with pytest.raises(ValueError):
        unpack_mask(pack_mask(mask))
    with pytest.raises(ValidationError):
        SilhouetteSet(method="dual", front=pack_mask(mask))
    with pytest.raises(ValueError):
        from_silhouettes(SilhouetteSet(method="revolve", front=wrench_outline().front), (110, 110, 200))
    with pytest.raises(ValueError):
        from_silhouettes(vase_outline(), (70, 155, 230))
    extruded = from_silhouettes(SilhouetteSet(method="extrude", front=wrench_outline().front), (130, 18, 305))
    assert np.ptp(extruded.vertices_mm, axis=0) == pytest.approx([130, 18, 305])
    assert geometry_stats(extruded) == 0


OBJ = b"""mtllib ignored.mtl
v 0 0 0
v 2 0 0
v 0 3 0
v 0 0 4
f -4 -2 -3
f 1/1 2/2 4/3
f 2 3 4
f 3 1 4
"""


def test_obj_import_respects_declared_units_and_axis():
    mesh, dims = from_file(file_body(OBJ, "obj", "cm", "Y"))
    assert mesh.source == "asset"
    assert dims == (20, 40, 30)
    assert geometry_stats(mesh) == 2
    assert "ignored" not in mesh.model_dump_json()
    ascii_data = "\n".join(["solid t", *[
        "facet normal 0 0 1\nouter loop\n" + "\n".join(
            "vertex %g %g %g" % mesh.vertices_mm[j] for j in f
        ) + "\nendloop\nendfacet" for f in mesh.triangles], "endsolid t"])
    converted, dims2 = from_file(file_body(ascii_data.encode()))
    assert dims == dims2 and geometry_stats(converted) == 2


@pytest.mark.parametrize("data,kind", [(OBJ + b"f 1 0 3", "obj"), (OBJ + b"f 1 1 2", "obj"),
                                       (OBJ + b"f 1 2 3 4", "obj"), (OBJ.replace(b"3 0", b"nan 0"), "obj"),
                                       (b"solid x\nendsolid", "stl"), (b"\x00" * 84, "stl")])
def test_malformed_mesh_rejected(data, kind):
    with pytest.raises(ValueError):
        from_file(file_body(data, kind))


def test_glb_alignment_indices_materials_and_local_axes():
    item = build_dorm_35cm_triarm_scene().items[4]
    m = item_mesh(item)
    data = glb_bytes(m, item.geometry.color_hex)
    magic, version, size, json_len, key = struct.unpack_from("<4sIII4s", data)
    assert (magic, version, size, key) == (b"glTF", 2, len(data), b"JSON")
    assert json_len % 4 == 0
    root = json.loads(data[20:20 + json_len])
    length, key = struct.unpack_from("<I4s", data, 20 + json_len)
    blob = data[28 + json_len:]
    assert key == b"BIN\0" and length == len(blob) == root["buffers"][0]["byteLength"]
    assert not any(x in data for x in (b"uri", b"borrower", b"ledger"))
    def read(i):
        a = root["accessors"][i]
        view = root["bufferViews"][a["bufferView"]]
        assert view["byteOffset"] % 4 == 0 and view["byteOffset"] + view["byteLength"] <= len(blob)
        dtype = "<f4" if a["componentType"] == 5126 else "<u4"
        return np.frombuffer(blob, dtype, count=view["byteLength"] // 4, offset=view["byteOffset"]).reshape(a["count"], -1)
    assert np.ptp(read(0), axis=0) == pytest.approx(np.array(item.geometry.dims_mm)[[0, 2, 1]] * 0.001)
    assert np.allclose(np.linalg.norm(read(1), axis=1), 1)
    faces = np.concatenate([read(p["indices"]) for p in root["meshes"][0]["primitives"]]).reshape(-1, 3)
    assert np.array_equal(faces, m.triangles)
    assert len(root["materials"]) >= 4


def test_preview_immutable_commit_roundtrip_and_undo(tmp_path, monkeypatch):
    monkeypatch.setenv("MARS_DB_PATH", str(tmp_path / "test.sqlite"))
    from backend import main as bm
    from backend.storage import MarsStore
    monkeypatch.setattr(bm, "store", MarsStore(tmp_path / "test.sqlite"))
    api = TestClient(bm.app)
    cabinet = api.post("/api/scenes", json={"title": "测试柜", "inner_mm": [450, 230, 350], "board_mm": 16}).json()
    path = "/api/scenes/" + cabinet["scene_id"]
    body = {"name": "多面体", "asset": file_body(OBJ, "obj", "cm").model_dump(), "comp_id": "comp_01", "left_front_mm": [14, 18]}
    preview = api.post(path + "/model-preview", json=body)
    assert preview.status_code == 200
    assert preview.json()["geometry"]["dims_mm"] == [20, 30, 40]
    assert api.get(path).json()["items"] == []
    assert api.get(path + "/ledger").json()["events"] == []
    saved = api.post(path + "/items", json=body)
    assert saved.status_code == 200
    item = saved.json()["items"][0]
    assert item["review_status"] == "draft" and item["geometry"]["surface"] == preview.json()["geometry"]["surface"]
    prefix = path + "/items/" + item["item_id"]
    assert api.get(prefix + "/model.stl").headers["x-mars-geometry"] == "asset"
    assert api.get(prefix + "/model.glb").content.startswith(b"glTF")
    assert api.patch(prefix, json={"profile": "case"}).status_code == 409
    assert api.patch(prefix, json={"dims_mm": [10, 20, 20]}).status_code == 422
    assert api.post(path + "/ledger/undo").json()["scene"]["items"] == []


@pytest.mark.parametrize("strategy", ["balanced", "compact", "easy_access"])
def test_wrench_is_resting_on_both_ends_in_every_plan(study, strategy):
    wrench = study.items[2]
    g = wrench.geometry
    assert g.rest_pose == "flat"
    assert wrench.attributes.stable_poses.value == ["平躺"]
    assert g.dims_mm == (195, 85, 22)
    xyz = np.asarray(g.surface.vertices_mm) + g.center_before_mm
    assert xyz[:, 2].min() == pytest.approx(0)
    # 扳手头、尾均有实网格着板，不接受仅仅将包围盒底置零。
    bottom = xyz[xyz[:, 2] < 0.12]
    assert np.ptp(bottom[:, 0]) > 0.9 * g.dims_mm[0]
    assert np.ptp(bottom[:, 1]) > 0.75 * g.dims_mm[1]
    plan = compute_storage_plan(study.cabinet, study.items, strategy=strategy)
    p = next(p for p in plan.placements if p.item_id == "wrench")
    assert sorted(p.dims_mm[:2]) == [85, 195]
    assert p.center_mm[2] == 11 and p.dims_mm[2] == 22 and p.stacked_on is None
    assert plan.audit["resting"]["wrench"]["margin_mm"] > 10
    assert plan.audit["resting"]["wrench"]["status"] == "CONTACT"


def test_old_edge_standing_wrench_is_blocked_even_when_it_fits(study):
    old = study.items[2].model_copy(deep=True)
    g = old.geometry
    g.dims_mm, g.center_before_mm = (85, 22, 195), (110, 110, 97.5)
    g.surface = from_silhouettes(wrench_outline().model_copy(update={"placement": "as_drawn"}), g.dims_mm)
    g.rest_pose = "upright"
    plan = compute_storage_plan(study.cabinet, [old])
    assert plan.audit["status"] == "BLOCKED"
    assert plan.audit["resting"]["wrench"]["reason"] == "EDGE_STANDING"
    assert not plan.placements and not plan.move_steps


def test_dryer_rests_on_nozzle_and_grip_not_the_power_cord():
    scene = build_dorm_35cm_triarm_scene()
    item = scene.items[4]
    assert item.geometry.rest_pose == "side"
    assert item.geometry.dims_mm == (170, 178, 86)
    patch = check_resting_pose(item)
    assert patch["margin_mm"] > 4
    assert patch["area_mm2"] > 2000
    assert patch["status"] == "CONTACT"
    mesh = item_mesh(item)
    xyz = np.asarray(mesh.vertices_mm) + item.geometry.center_before_mm
    floor = scene.cabinet.compartments[1].shelf_z_bottom
    assert xyz[:, 2].min() == pytest.approx(floor, abs=1e-4)
    assert np.ptp(xyz[xyz[:, 2] < floor + 0.1, 1]) > 100
    # 末段的线缆不作为支撑点。
    cable_faces = mesh.triangles[-mesh.sections[-1].faces:]
    assert xyz[np.asarray(cable_faces), 2].min() > floor + 1


def test_no_flat_and_upright_conflict_or_loose_sphere(study):
    wrench = study.items[-1].model_copy(deep=True)
    wrench.attributes.orientation_constraint.value = "必须直立"
    assert check_resting_pose(wrench)["reason"] == "POSE_CONFLICT"
    c = new_cabinet(NewCabinet(title="单格", inner_mm=(350, 300, 450), board_mm=16))
    ball = add_object(c, NewObject(name="球", profile="sphere", comp_id="comp_01",
                                   dims_mm=(85, 85, 85), left_front_mm=(10, 20)))
    p = compute_storage_plan(c.cabinet, [ball])
    assert p.audit["resting"][ball.item_id]["reason"] == "ROLLING"
    assert p.audit["status"] == "BLOCKED"
    assert not p.move_steps


def test_mesh_file_supported_pose_preserves_every_edge():
    template_mesh = template("book")
    m = template_mesh.model_copy(update={"vertices_mm": (np.asarray(template_mesh.vertices_mm) * [1, 0.24, 1.7]).tolist()})
    file = file_body(stl_bytes(m))
    original, _ = from_file(file)
    settled, dims = from_file(file.model_copy(update={"placement": "broad_face_down"}))
    assert dims == pytest.approx((170, 100, 24), abs=0.002)
    def lengths(mesh):
        tri = np.asarray(mesh.vertices_mm)[np.asarray(mesh.triangles)]
        return np.linalg.norm(tri - np.roll(tri, 1, axis=1), axis=2)
    assert np.allclose(lengths(original), lengths(settled))


def test_pump_uses_full_extended_height_but_no_stroke_clearance():
    from mars_core.schemas import PreferenceRule
    can = new_cabinet(NewCabinet(title="刚好放得下", inner_mm=(90, 90, 215), board_mm=16))
    pump = build_dorm_35cm_triarm_scene().items[2]
    pump.geometry.center_before_mm = 45, 45, 107.5
    p = compute_storage_plan(can.cabinet, [pump], lid_clearance_mm=135)
    assert p.placements[0].dims_mm[2] == 215
    assert p.placements[0].lid_clearance_mm == 0
    assert np.ptp(item_mesh(pump).vertices_mm, axis=0)[2] == pytest.approx(215)
    rule = PreferenceRule(rule_id="declared", raw_text="另留 30 mm", target_item_id=pump.item_id,
                          constraint_type="LID_CLEARANCE", value_mm=30, source="USER_CONFIRMED")
    assert compute_storage_plan(can.cabinet, [pump], rules=[rule]).unplaced_ids == [pump.item_id]
