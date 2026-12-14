from uuid import uuid4

from app.perception import estimate_mask_principal_axis_deg


def test_natural_language_rule_draft_and_sqlite_cache(client):
    before = client.get("/api/scene").json()
    payload = {
        "text": "参考书不要动；耳机盒每天使用；相机收纳盒盖子要能打开，上方留空120mm",
        "example_placements": [["文具盒", "上层"], ["耳机盒", "下层"]],
    }
    first = client.post("/api/rules/infer-draft", json=payload)
    assert first.status_code == 200, first.text
    body1 = first.json()
    assert body1["cache_hit"] is False
    assert body1["summary"].startswith("# Summary:")
    assert "数码" in body1["extracted_categories"]
    types = {r["constraint_type"] for r in body1["draft_rules"]}
    assert {"IMMOBILE", "ACCESS_PREFERENCE", "CLEARANCE_ABOVE", "SHELF_PREFERENCE"} <= types
    assert all(r["source"] == "LLM_DRAFT" for r in body1["draft_rules"])
    # Draft inference is read-only and must not mutate the active scene version.
    assert client.get("/api/scene").json() == before

    # Second identical request hits SQLite llm_cache
    second = client.post("/api/rules/infer-draft", json=payload)
    assert second.status_code == 200
    assert second.json()["cache_hit"] is True
    assert second.json()["draft_rules"] == body1["draft_rules"]


def test_rule_conflict_detection_and_confirmation_guard(client):
    # Camera height is 130 mm, shelf height is 300 mm -> 220 mm clearance (total 350 mm) conflicts!
    draft = client.post(
        "/api/rules/infer-draft",
        json={"text": "相机收纳盒要能打开，上方留空220mm；把耳机盒放在相机收纳盒上面"},
    ).json()
    assert len(draft["conflicts"]) >= 1

    # Confirming valid rules updates scene version and syncs item attributes
    valid_draft = client.post(
        "/api/rules/infer-draft",
        json={"text": "相机收纳盒盖子要能打开，上方留空120mm；耳机盒每天使用"},
    ).json()
    confirm_res = client.post(
        "/api/rules/confirm",
        json={
            "request_id": str(uuid4()),
            "expected_version": 1,
            "rules": valid_draft["draft_rules"],
            "sync_item_attributes": True,
        },
    )
    assert confirm_res.status_code == 200, confirm_res.text
    updated = confirm_res.json()
    assert updated["version"] == 2
    assert all(r["source"] == "USER_CONFIRMED" for r in updated["rules"])
    cam = next(i for i in updated["items"] if i["id"] == "camera")
    hp = next(i for i in updated["items"] if i["id"] == "headphones")
    assert cam["clearance_above_mm"] == 120
    assert hp["usage_freq"] == "high"


def test_create_and_update_item_and_perception_candidates(client):
    sim = client.post(
        "/api/perception/simulate-candidates",
        json={"preset": "supplement_stationery", "calibration_edge_mm": 210},
    )
    assert sim.status_code == 200
    cand = sim.json()["candidates"][0]

    create_res = client.post(
        "/api/items",
        json={
            "request_id": str(uuid4()),
            "expected_version": 1,
            "id": cand["candidate_id"],
            "name": cand["name"],
            "category": cand["suggested_category"],
            "size": cand["size"],
            "placement": cand["suggested_placement"],
            "movable": cand["movable"],
            "allow_rotation": True,
            "usage_freq": cand["usage_freq"],
            "clearance_above_mm": cand["clearance_above_mm"],
            "measurement_source": "visual_est",
            "category_source": "llm_draft",
        },
    )
    assert create_res.status_code == 200, create_res.text
    assert len(create_res.json()["items"]) == 7

    patch_res = client.patch(
        f"/api/items/{cand['candidate_id']}/attributes",
        json={
            "request_id": str(uuid4()),
            "expected_version": 2,
            "clearance_above_mm": 80,
            "measurement_source": "manual",
        },
    )
    assert patch_res.status_code == 200
    patched_item = next(
        i for i in patch_res.json()["items"] if i["id"] == cand["candidate_id"]
    )
    assert patched_item["clearance_above_mm"] == 80
    assert patched_item["measurement_source"] == "manual"


def test_dual_mode_planning_and_move_steps(client):
    # Mark headphones high-freq and camera with lid clearance
    client.patch(
        "/api/items/headphones/attributes",
        json={
            "request_id": str(uuid4()),
            "expected_version": 1,
            "usage_freq": "high",
        },
    )
    plan_access = client.post(
        "/api/plans",
        json={"expected_version": 2, "mode": "access_first", "algorithm": "greedy-shelf-v1"},
    ).json()
    plan_min_move = client.post(
        "/api/plans",
        json={"expected_version": 2, "mode": "min_move", "algorithm": "cpsat-interface-v1"},
    ).json()
    assert plan_access["status"] == "FEASIBLE"
    assert plan_min_move["status"] == "FEASIBLE"
    assert plan_min_move["moved_count"] <= plan_access["moved_count"]
    assert len(plan_access["steps"]) >= plan_access["moved_count"]
    # High-frequency headphones should be placed at front edge y == 0 in access_first mode
    assert plan_access["placements"]["headphones"]["y"] == 0


def test_mask_principal_axis_helper():
    # Horizontal bar along x-axis -> 0 deg
    pts = [(float(x), 10.0) for x in range(100)]
    cx, cy, deg = estimate_mask_principal_axis_deg(pts)
    assert 49.0 <= cx <= 50.0
    assert cy == 10.0
    assert deg == 0
