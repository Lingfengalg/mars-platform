"""合成记录，无外部文件、个人台账或网络请求。"""
import pytest
from fastapi.testclient import TestClient

from backend import main as bm
from backend.storage import MarsStore
from mars_core.schemas import OpenSpace
from mars_core.space_sheet import HEAD, MAX_ROWS, prepare
from mars_core.spaces import new_space, NewSpace

HEADER = ",".join(HEAD)
WORK = "D,读写桌,desk,1300,650,720,1600,1880,-8,地面,24000,15000,读写,重型家具"
PAPER = "P,讲义,book,250,175,24,2000,1890,-8,D,240,,读写,物品"
LAMP = "L,台灯,lamp,240,206,410,260,380,25,地面,510,,读写,物品"
CUP = "C,按压瓶,sprayer,95,70,215,2600,230,15,地面,560,,清洁,"
SHEET = "\n".join([HEADER, PAPER, WORK, LAMP, CUP])


def room():
    return new_space(NewSpace(title="盘点", space=OpenSpace(width_mm=3400, depth_mm=2550)))


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(bm, "store", MarsStore(tmp_path / "sheet.sqlite"))
    sc = room()
    bm.store.save_scene(sc)
    return TestClient(bm.app), "/api/scenes/" + sc.scene_id


@pytest.mark.parametrize("separator", [",", "\t"])
def test_chinese_spreadsheet_preview_has_no_side_effects_and_resolves_parents(separator):
    sc = room()
    data = "\ufeff" + SHEET.replace(",", separator)
    result, preview = prepare(sc, data)
    assert not sc.items and sc.revision == 0 and not sc.plan.placements
    assert preview["status"] == "PREVIEW"
    assert preview["preview_id"] == prepare(sc, data)[1]["preview_id"]
    assert [it["ref"] for it in preview["rows"]] == ["P", "D", "L", "C"]
    upper, desk, lamp, pump = preview["rows"]
    assert upper["center_mm"] == (2000,1890,732)
    assert desk["locked"] and desk["support"] == "eligible" and desk["yaw_deg"] == 352
    assert lamp["to"] == "读写桌上" and pump["support"] == "forbidden"
    assert all(t.item_name != "读写桌" for t in result.plan.move_steps)


@pytest.mark.parametrize(("source","reason"),[
    ("", "表头"), (HEADER.replace("中心Xmm","Xcm")+"\n"+WORK, "单位"),
    (SHEET + "\n" + WORK, "编号必须唯一"), (SHEET.replace("24000", "nan"), "十进制"),
    (SHEET.replace("24000","=12000*2"), "十进制"),
    (SHEET.replace("250,175","0,175"), "宽深高"),
    (SHEET.replace("book,", "thing,"), "造型代码"), (SHEET.replace("重型家具","物品"), "家具造型"),
    (SHEET.replace("560,,","560,400,"), "不能承重"), (SHEET.replace(",D,240,",",P,240,"), "成环"),
    (SHEET.replace(",D,240,",",R,240,"), "承托编号不存在"), (SHEET.replace(",2600,",",3600,"), "超出"),
    (SHEET.replace("2600,230","260,380"), "相交"),
    (HEADER+"\n"+"\n".join(WORK.replace("D,",f"D{i},") for i in range(MAX_ROWS + 1)), "最多"),
])
def test_malformed_batches_do_not_change_existing_inventory(source,reason):
    sc = room()
    with pytest.raises(ValueError, match=reason):
        prepare(sc, source)
    assert not sc.items and sc.revision == 0


def test_preview_commit_revision_and_undo_are_atomic(api):
    client, url = api
    assert client.get("/api/space-sheet").json()["columns"] == list(HEAD)
    post = url + "/batch?expected_revision=0"
    preview = url + "/batch-preview?expected_revision=0"
    assert client.post(preview, json={"text":SHEET + "\n" + WORK}).status_code == 422
    data = client.post(preview, json={"text":SHEET}).json()
    assert client.get(url).json()["items"] == []
    body = {"text":SHEET,"preview_id":data["preview_id"]}
    assert client.post(post, json=body).status_code == 409
    body["confirmed"] = True
    assert client.post(post, json={**body,"text":SHEET.replace("读写桌","办公桌")}).status_code == 409
    before = client.get(url).json()
    assert before["revision"] == 0 and not before["items"]
    added = client.post(post, json=body)
    assert added.status_code == 200 and added.json()["revision"] == 1
    assert len(added.json()["items"]) == 4
    assert client.post(post, json=body).status_code == 409
    events = bm.store.list_ledger(before["scene_id"])
    assert len(events) == 1 and events[0].action == "add_batch"
    restored = client.post(url+"/ledger/undo?expected_revision=1").json()["scene"]
    assert restored["revision"] == 2 and restored["items"] == []
    assert client.post(url+"/batch?expected_revision=2", json=body).status_code == 409


def test_new_sheet_can_use_an_existing_station_and_not_guess_unknown_mass():
    sc, _ = prepare(room(), HEADER+"\n"+WORK)
    key = sc.items[0].item_id
    data = (HEADER+"\n"+PAPER+"\n"+LAMP).replace(",D,240,",f",@{key},240,").replace("510,",",")
    result, preview = prepare(sc, data)
    assert preview["rows"][0]["from"] == "读写桌上"
    assert preview["rows"][1]["weight_g"] is None
    assert result.plan.placements[-1].comp_id == "floor"
    assert len(sc.items) == 1 and len(result.items) == 3
