import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

// State
let currentScene = null;
let viewMode = 'after'; // 'before' | 'after' | 'overlay'
let selectedItemId = null;
let animTargetMap = new Map(); // item_id -> { pos: Vector3, scale: Vector3, visible: bool }

// Three.js objects
const canvas = document.getElementById('threeCanvas');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: false });
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.setClearColor(0xedf1f5, 1);

const threeScene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(42, 1.5, 0.02, 40);
const controls = new OrbitControls(camera, canvas);
controls.enableDamping = true;
controls.dampingFactor = 0.08;

// Lighting (clean studio daylight)
threeScene.add(new THREE.HemisphereLight(0xffffff, 0xcad4df, 0.95));
const dirLight = new THREE.DirectionalLight(0xffffff, 0.9);
dirLight.position.set(1.6, 2.4, 2.2);
dirLight.castShadow = true;
dirLight.shadow.mapSize.set(1024, 1024);
threeScene.add(dirLight);

const fillLight = new THREE.DirectionalLight(0xdde9f5, 0.35);
fillLight.position.set(-1.5, 1.2, -1.2);
threeScene.add(fillLight);

// Scene groups (1 unit = 1 meter, mapped cleanly from mm: X_three = x_mm/1000, Y_three = z_mm/1000, Z_three = -y_mm/1000)
const cabinetGroup = new THREE.Group();
const itemsGroup = new THREE.Group();
const clearanceGroup = new THREE.Group();
const cloudGroup = new THREE.Group();
threeScene.add(cabinetGroup, itemsGroup, clearanceGroup, cloudGroup);

const itemMeshMap = new Map();
const raycaster = new THREE.Raycaster();
const pointer = new THREE.Vector2();

function mmToThree(xMm, yMm, zMm) {
  // Cabinet frame: X=right, Y=inward depth, Z=up height
  // Three.js frame: X=right, Y=up, Z=-inward (so camera at +Z looks straight into cabinet opening!)
  return new THREE.Vector3(xMm / 1000, zMm / 1000, -yMm / 1000);
}

function showToast(msg) {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => { el.hidden = true; }, 2800);
}

async function apiJson(url, opts = {}) {
  const res = await fetch(url, opts);
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `HTTP ${res.status}`);
  }
  return res.json();
}

function clearGroup(grp) {
  while (grp.children.length) {
    const ch = grp.children.pop();
    if (ch.geometry) ch.geometry.dispose();
    if (ch.material) {
      if (Array.isArray(ch.material)) ch.material.forEach((m) => m.dispose());
      else ch.material.dispose();
    }
  }
}

function buildCabinet3D(cab) {
  clearGroup(cabinetGroup);
  const w = cab.compartments[0].inner_width_x / 1000;
  const d = cab.compartments[0].inner_depth_y / 1000;
  const topZ = cab.compartments[cab.compartments.length - 1].shelf_z_top / 1000;
  const t = cab.board_thickness_mm / 1000;

  const boardMat = new THREE.MeshStandardMaterial({
    color: 0xe6dccb,
    roughness: 0.72,
    metalness: 0.02,
    wireframe: document.getElementById('chkWireframe').checked,
  });
  const backMat = new THREE.MeshStandardMaterial({
    color: 0xd9cdb9,
    roughness: 0.82,
    wireframe: document.getElementById('chkWireframe').checked,
  });

  const addBoard = (bw, bh, bd, cx, cy, cz, mat = boardMat) => {
    const geo = new THREE.BoxGeometry(bw, bh, bd);
    const mesh = new THREE.Mesh(geo, mat);
    mesh.position.set(cx, cy, cz);
    mesh.receiveShadow = true;
    mesh.castShadow = true;
    cabinetGroup.add(mesh);
    const edges = new THREE.LineSegments(
      new THREE.EdgesGeometry(geo),
      new THREE.LineBasicMaterial({ color: 0x8b7e6b, transparent: true, opacity: 0.45 })
    );
    edges.position.copy(mesh.position);
    cabinetGroup.add(edges);
  };

  // Floor grid
  const grid = new THREE.GridHelper(2.2, 22, 0xc3cdd8, 0xd8e0e8);
  grid.position.set(w * 0.5, -t, -d * 0.5);
  cabinetGroup.add(grid);

  // Left, Right, Bottom, Top, Back boards
  addBoard(t, topZ + 2 * t, d + t, -t * 0.5, topZ * 0.5, -(d + t) * 0.5 + t * 0.5);
  addBoard(t, topZ + 2 * t, d + t, w + t * 0.5, topZ * 0.5, -(d + t) * 0.5 + t * 0.5);
  addBoard(w, t, d, w * 0.5, -t * 0.5, -d * 0.5);
  addBoard(w, t, d, w * 0.5, topZ + t * 0.5, -d * 0.5);
  addBoard(w + 2 * t, topZ + 2 * t, t, w * 0.5, topZ * 0.5, -d - t * 0.5, backMat);

  // Middle shelves
  for (let i = 1; i < cab.compartments.length; i++) {
    const zBot = cab.compartments[i].shelf_z_bottom / 1000;
    addBoard(w, t, d, w * 0.5, zBot - t * 0.5, -d * 0.5);
  }
}

function buildPointcloud3D(pts) {
  clearGroup(cloudGroup);
  if (!pts || pts.length === 0) return;
  const pos = new Float32Array(pts.length * 3);
  const col = new Float32Array(pts.length * 3);
  for (let i = 0; i < pts.length; i++) {
    const [x, y, z, r, g, b] = pts[i];
    const v = mmToThree(x, y, z);
    pos[i * 3] = v.x;
    pos[i * 3 + 1] = v.y;
    pos[i * 3 + 2] = v.z;
    col[i * 3] = r;
    col[i * 3 + 1] = g;
    col[i * 3 + 2] = b;
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  geo.setAttribute('color', new THREE.BufferAttribute(col, 3));
  const mat = new THREE.PointsMaterial({ size: 0.011, vertexColors: true, transparent: true, opacity: 0.72 });
  cloudGroup.add(new THREE.Points(geo, mat));
  cloudGroup.visible = document.getElementById('chkPointcloud').checked;
}

function buildItems3D(sceneData) {
  clearGroup(itemsGroup);
  clearGroup(clearanceGroup);
  itemMeshMap.clear();
  animTargetMap.clear();

  const wire = document.getElementById('chkWireframe').checked;
  const placementById = new Map((sceneData.plan?.placements || []).map((p) => [p.item_id, p]));

  for (const it of sceneData.items) {
    const isCyl = it.attributes.shape.value === '圆柱';
    const [w0, d0, h0] = it.geometry.dims_mm;
    const baseGeo = isCyl
      ? new THREE.CylinderGeometry(0.5, 0.5, 1.0, 28)
      : new THREE.BoxGeometry(1.0, 1.0, 1.0);
    const mat = new THREE.MeshStandardMaterial({
      color: new THREE.Color(it.geometry.color_hex || '#2D6A9F'),
      roughness: 0.45,
      metalness: 0.05,
      wireframe: wire,
      transparent: it.inventory_status !== 'stored',
      opacity: it.inventory_status === 'stored' ? 0.96 : 0.22,
    });
    const mesh = new THREE.Mesh(baseGeo, mat);
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    mesh.userData.itemId = it.item_id;

    // Selection / outline wireframe
    const edgeGeo = new THREE.EdgesGeometry(baseGeo);
    const edgeMat = new THREE.LineBasicMaterial({
      color: selectedItemId === it.item_id ? 0x0e5a75 : 0x13202e,
      transparent: true,
      opacity: selectedItemId === it.item_id ? 1.0 : 0.32,
    });
    const edge = new THREE.LineSegments(edgeGeo, edgeMat);
    mesh.add(edge);
    mesh.userData.edgeMat = edgeMat;

    // Initial position
    const target = computeItemTarget(it, placementById.get(it.item_id));
    mesh.position.copy(target.pos);
    mesh.scale.copy(target.scale);
    mesh.visible = target.visible;

    itemsGroup.add(mesh);
    itemMeshMap.set(it.item_id, mesh);
    animTargetMap.set(it.item_id, target);
  }
  rebuildClearanceBoxes(sceneData);
}

function computeItemTarget(it, placement) {
  const stored = it.inventory_status === 'stored';
  if (viewMode === 'after' && placement && stored) {
    const [cx, cy, cz] = placement.center_mm;
    const [w, d, h] = placement.dims_mm;
    return {
      pos: mmToThree(cx, cy, cz),
      scale: new THREE.Vector3(w / 1000, h / 1000, d / 1000),
      visible: true,
    };
  }
  const [cx, cy, cz] = it.geometry.center_before_mm;
  const [w, d, h] = it.geometry.dims_mm;
  return {
    pos: mmToThree(cx, cy, cz),
    scale: new THREE.Vector3(w / 1000, h / 1000, d / 1000),
    visible: stored,
  };
}

function rebuildClearanceBoxes(sceneData) {
  clearGroup(clearanceGroup);
  const showClr = document.getElementById('chkClearance').checked;
  clearanceGroup.visible = showClr;
  if (!showClr || !sceneData.plan) return;

  for (const pl of sceneData.plan.placements) {
    if (pl.lid_clearance_mm <= 0 || viewMode !== 'after') continue;
    const [cx, cy, cz] = pl.center_mm;
    const [w, d, h] = pl.dims_mm;
    const ch = pl.lid_clearance_mm;
    const geo = new THREE.BoxGeometry(w / 1000, ch / 1000, d / 1000);
    const mat = new THREE.MeshBasicMaterial({
      color: 0x0e5a75,
      transparent: true,
      opacity: 0.14,
      depthWrite: false,
    });
    const box = new THREE.Mesh(geo, mat);
    box.position.copy(mmToThree(cx, cy, cz + h * 0.5 + ch * 0.5));
    const edges = new THREE.LineSegments(
      new THREE.EdgesGeometry(geo),
      new THREE.LineBasicMaterial({ color: 0x0e5a75, transparent: true, opacity: 0.6 })
    );
    edges.position.copy(box.position);
    clearanceGroup.add(box, edges);
  }
}

function updateTargetsForMode() {
  if (!currentScene) return;
  const placementById = new Map((currentScene.plan?.placements || []).map((p) => [p.item_id, p]));
  for (const it of currentScene.items) {
    const tgt = computeItemTarget(it, placementById.get(it.item_id));
    animTargetMap.set(it.item_id, tgt);
    const mesh = itemMeshMap.get(it.item_id);
    if (mesh) mesh.visible = tgt.visible;
  }
  rebuildClearanceBoxes(currentScene);
}

function setCameraPreset(preset) {
  if (!currentScene) return;
  const c0 = currentScene.cabinet.compartments[0];
  const topZ = currentScene.cabinet.compartments[currentScene.cabinet.compartments.length - 1].shelf_z_top;
  const cx = c0.inner_width_x * 0.5;
  const cy = c0.inner_depth_y * 0.5;
  const cz = topZ * 0.48;
  const span = Math.max(c0.inner_width_x, topZ);
  const tgt = mmToThree(cx, cy, cz);

  if (preset === 'front') {
    camera.position.copy(mmToThree(cx, -span * 1.65, cz));
  } else if (preset === 'top') {
    camera.position.copy(mmToThree(cx, -span * 0.55, cz + span * 1.45));
  } else if (preset === 'matched' && currentScene.cameras?.length) {
    const cam0 = currentScene.cameras[0];
    camera.position.copy(mmToThree(...cam0.cam_pos_cab_mm));
    controls.target.copy(mmToThree(...cam0.cam_target_cab_mm));
    controls.update();
    return;
  } else {
    camera.position.copy(mmToThree(cx + span * 0.55, -span * 1.45, cz + span * 0.42));
  }
  controls.target.copy(tgt);
  controls.update();
}

function updateOverlayUI() {
  const img = document.getElementById('photoOverlay');
  const bar = document.getElementById('overlayBar');
  const hasPhoto = Boolean(currentScene?.cameras?.[0]?.image_path);
  if (viewMode === 'overlay' && hasPhoto) {
    img.src = currentScene.cameras[0].image_path;
    img.hidden = false;
    bar.hidden = false;
    setCameraPreset('matched');
  } else {
    img.hidden = true;
    bar.hidden = true;
    if (viewMode === 'overlay' && !hasPhoto) {
      showToast('当前演示场景未附带实拍底图，切换到 4090 D 实测场景可体验原机位叠图核对');
    }
  }
}

// Render Inspector UI
function renderSceneUI(sc) {
  currentScene = sc;
  document.getElementById('sceneDesc').textContent = sc.description;

  const pcWrap = document.getElementById('chkPointcloudWrap');
  const pcChk = document.getElementById('chkPointcloud');
  const pcLbl = document.getElementById('chkPointcloudLabel');
  const pcCount = (sc.pointcloud_preview || []).length;
  if (pcCount > 0) {
    pcWrap.hidden = false;
    pcLbl.textContent = `叠真实点云 (${pcCount})`;
  } else {
    pcChk.checked = false;
    cloudGroup.visible = false;
    pcWrap.hidden = true;
  }

  const c0 = sc.cabinet.compartments[0];
  const topZ = sc.cabinet.compartments[sc.cabinet.compartments.length - 1].shelf_z_top;
  const storedCount = sc.items.filter((i) => i.inventory_status === 'stored').length;
  const confirmedCount = sc.items.filter((i) => i.review_status === 'confirmed').length;
  document.getElementById('canvasSummary').textContent =
    `L2.5 内腔 ${c0.inner_width_x} × ${c0.inner_depth_y} × ${topZ} mm | 在库 ${storedCount}/${sc.items.length} 件 | 已审核 ${confirmedCount}/${sc.items.length}`;

  // 1. Plan panel
  const plan = sc.plan;
  if (plan) {
    document.getElementById('strategySelect').value = plan.strategy;
    document.getElementById('planMetrics').innerHTML = `
      <div class="metric-cell">
        <div class="metric-label">高频物品前排可达率</div>
        <div class="metric-value">${plan.front_access_before_pct}% → ${plan.front_access_after_pct}%</div>
      </div>
      <div class="metric-cell">
        <div class="metric-label">向上开盖净空达标率</div>
        <div class="metric-value">${plan.lid_clear_before_pct}% → ${plan.lid_clear_after_pct}%</div>
      </div>
      <div class="metric-cell">
        <div class="metric-label">三维空间碰撞数</div>
        <div class="metric-value">${plan.collision_count} 处</div>
      </div>
      <div class="metric-cell">
        <div class="metric-label">底面积占用（整理前/后）</div>
        <div class="metric-value">${plan.utilization_before_pct}% → ${plan.utilization_after_pct}%</div>
      </div>
    `;
    document.getElementById('planSolverMeta').textContent =
      `求解引擎：${plan.solver_backend || 'OR-Tools CP-SAT'} | 耗时 ${plan.solve_time_ms ?? 0} ms | 临时缓冲区峰值 ${plan.buffer_peak_count ?? 0} 件`;
    const ctBody = document.querySelector('#constraintTable tbody');
    ctBody.innerHTML = plan.constraint_checks
      .map(
        (ck) => `
        <tr>
          <td>${ck.name}</td>
          <td class="status-cell ${ck.passed ? 'status-pass' : 'status-fail'}">${ck.passed ? '通过' : '未通过'}</td>
          <td>${ck.detail}</td>
        </tr>`
      )
      .join('');
    document.getElementById('planSteps').innerHTML = plan.steps.map((s) => `<li>${s.replace(/^\d+\.\s*/, '')}</li>`).join('');
  }

  // 1b. Natural language preference rules
  renderRulesList(sc.rules || []);

  // 2. Draft review list
  const listEl = document.getElementById('itemList');
  listEl.innerHTML = sc.items
    .map((it) => {
      const [w, d, h] = it.geometry.dims_mm;
      const nm = it.attributes.name.value || it.item_id;
      const invText = it.inventory_status === 'stored' ? '' : (it.inventory_status === 'lent' ? `（已借给 ${it.borrower || '同学'}）` : '（已取出）');
      const revCls = it.review_status === 'confirmed' ? 'status-pass' : 'status-warn';
      const revLabel = it.review_status === 'confirmed' ? '已确认' : '待审核';
      const fixText = it.movable === false ? ' | 固定不可动' : '';
      const symText = it.geometry.symmetry_completed ? ' | 已对称补全背面' : '';
      return `
        <li class="item-row ${selectedItemId === it.item_id ? 'is-selected' : ''}" data-item-id="${it.item_id}">
          <div class="item-row-main">
            <span class="swatch" style="background:${it.geometry.color_hex}"></span>
            <div>
              <div class="item-name">${nm}${invText}</div>
              <div class="item-sub">${w}×${d}×${h} mm | ${it.attributes.movable_or_open_direction.value || '未知开合'}${fixText}${symText}</div>
            </div>
          </div>
          <span class="item-state-text ${revCls}">${revLabel}</span>
        </li>`;
    })
    .join('');

  listEl.querySelectorAll('.item-row').forEach((row) => {
    row.addEventListener('click', () => selectItem(row.dataset.itemId));
  });

  if (selectedItemId && sc.items.some((i) => i.item_id === selectedItemId)) {
    populateItemEditor(sc.items.find((i) => i.item_id === selectedItemId));
  } else if (sc.items.length > 0) {
    selectedItemId = sc.items[0].item_id;
    populateItemEditor(sc.items[0]);
  }

  // 3. Pipeline & Calibration panel
  const r = sc.recon;
  const cal = sc.calibration;
  document.getElementById('reconMetrics').innerHTML = `
    <div class="metric-cell">
      <div class="metric-label">重建模型与倾斜纠正</div>
      <div class="metric-value">${r.model_name.split(' ')[0]} · ${sc.cabinet.tilt_corrected_deg}°</div>
    </div>
    <div class="metric-cell">
      <div class="metric-label">天空/背景飞点剔除</div>
      <div class="metric-value">${r.sky_filter_removed_pct}%</div>
    </div>
    <div class="metric-cell">
      <div class="metric-label">Role D 尺度与各向异性</div>
      <div class="metric-value">${cal.anisotropy_pct}% ${cal.anisotropy_alert ? '告警' : '正常'}</div>
    </div>
    <div class="metric-cell">
      <div class="metric-label">独立验算平均相对误差</div>
      <div class="metric-value">${cal.mre_pct ?? '-'}%（合格 ${cal.pass_rate_2pct ?? '-'}%）</div>
    </div>
  `;
  const calBody = document.querySelector('#calibTable tbody');
  calBody.innerHTML = (cal.independent_checks || [])
    .map(
      (ck) => `
      <tr>
        <td>${ck.name}</td>
        <td>${ck.gt_mm}</td>
        <td>${ck.pred_mm}</td>
        <td class="status-cell ${ck.passed ? 'status-pass' : 'status-warn'}">${ck.abs_err_mm} mm (${ck.rel_err_pct}%)</td>
      </tr>`
    )
    .join('');
  document.getElementById('pipelineLogs').textContent = (sc.pipeline_logs || []).join('\n');

  // 4. Ledger item select
  const legSel = document.getElementById('ledgerItemSelect');
  legSel.innerHTML = sc.items
    .map((it) => `<option value="${it.item_id}">${it.attributes.name.value || it.item_id}（${it.inventory_status === 'stored' ? '在库' : it.inventory_status === 'lent' ? '已借出' : '已取出'}）</option>`)
    .join('');
}

function populateItemEditor(it) {
  document.getElementById('itemEditorBlock').hidden = false;
  document.getElementById('editorTitle').textContent = `审核物品：${it.attributes.name.value || it.item_id}`;
  const unrel = it.geometry.unreliable_axes?.length ? `遮挡告警轴：${it.geometry.unreliable_axes.join('/')}` : '六面可见完整';
  document.getElementById('editorMeta').textContent =
    `${it.attributes.model_used} | 3 次重复波动 ${it.attributes.flip_count}/8 项 | ${unrel}`;

  document.getElementById('editName').value = it.attributes.name.value || '';
  document.getElementById('editShape').value = it.attributes.shape.value || '长方体';
  document.getElementById('editOpen').value = it.attributes.movable_or_open_direction.value || '无法判断';
  document.getElementById('editOrient').value = it.attributes.orientation_constraint.value || '无法判断';
  document.getElementById('editFreq').value = it.geometry.access_frequency;
  document.getElementById('editWeight').value = it.geometry.weight_class;
  document.getElementById('editW').value = it.geometry.dims_mm[0];
  document.getElementById('editD').value = it.geometry.dims_mm[1];
  document.getElementById('editH').value = it.geometry.dims_mm[2];
  document.getElementById('editNoStack').checked = Boolean(it.attributes.no_stack_above.value);
  document.getElementById('editImmobile').checked = it.movable === false;

  const a = it.attributes;
  const fixesText = a.postprocess_fixes?.length ? `P1.1 后处理自动修正：${a.postprocess_fixes.slice(0, 3).join('；')}` : 'P1.1 格式自检零违规';
  const urText = Object.keys(a.unknown_reason || {}).length
    ? `未知原因：${Object.entries(a.unknown_reason).map(([k, v]) => `${k}=${v}`).join('；')}`
    : '';
  document.getElementById('vlmEvidenceList').innerHTML = `
    <p><strong>开合依据</strong>（${a.movable_or_open_direction.source_type}）：${a.movable_or_open_direction.evidence || '无'}</p>
    <p><strong>朝向与禁叠依据</strong>（${a.orientation_constraint.source_type}）：${a.orientation_constraint.evidence || '无'}</p>
    <p><strong>稳态与重心</strong>：${(a.stable_poses.value || []).join('/')}，重心 ${a.center_of_mass_hint.value || '未知'}</p>
    ${urText ? `<p>${urText}</p>` : ''}
    <p>${fixesText}</p>
  `;
}

function selectItem(itemId) {
  selectedItemId = itemId;
  for (const [id, mesh] of itemMeshMap.entries()) {
    const em = mesh.userData.edgeMat;
    if (em) {
      em.color.setHex(id === itemId ? 0x0e5a75 : 0x13202e);
      em.opacity = id === itemId ? 1.0 : 0.32;
    }
  }
  document.querySelectorAll('#itemList .item-row').forEach((r) => {
    r.classList.toggle('is-selected', r.dataset.itemId === itemId);
  });
  const it = currentScene?.items.find((x) => x.item_id === itemId);
  if (it) populateItemEditor(it);
}

async function refreshLedger(sceneId) {
  const data = await apiJson(`/api/scenes/${sceneId}/ledger`);
  const tbody = document.querySelector('#ledgerTable tbody');
  if (!data.events.length) {
    tbody.innerHTML = '<tr><td colspan="3">暂无存取或审核操作记录</td></tr>';
    return;
  }
  tbody.innerHTML = data.events
    .map(
      (ev) => `
      <tr>
        <td>${ev.created_at.slice(5)}</td>
        <td>${ev.detail}</td>
        <td class="status-cell ${ev.reverted ? 'status-warn' : 'status-pass'}">${ev.reverted ? '已撤回' : '生效中'}</td>
      </tr>`
    )
    .join('');
}

async function loadScene(sceneId) {
  const sc = await apiJson(`/api/scenes/${sceneId}`);
  selectedItemId = sc.items[0]?.item_id || null;
  renderSceneUI(sc);
  buildCabinet3D(sc.cabinet);
  buildPointcloud3D(sc.pointcloud_preview);
  buildItems3D(sc);
  setCameraPreset('iso');
  updateOverlayUI();
  await refreshLedger(sceneId);
}

async function init() {
  const listData = await apiJson('/api/scenes');
  const sel = document.getElementById('sceneSelect');
  sel.innerHTML = listData.scenes.map((s) => `<option value="${s.scene_id}">${s.title}</option>`).join('');

  const gpuCfg = await apiJson('/api/gpu/config');
  document.getElementById('gpuEndpoint').value = gpuCfg.endpoint_url || '';

  if (listData.scenes.length > 0) {
    await loadScene(listData.scenes[0].scene_id);
  }
}

// Event wiring
document.getElementById('sceneSelect').addEventListener('change', (e) => loadScene(e.target.value));

document.querySelectorAll('[data-view-mode]').forEach((btn) => {
  btn.addEventListener('click', () => {
    viewMode = btn.dataset.viewMode;
    document.querySelectorAll('[data-view-mode]').forEach((b) => {
      const act = b === btn;
      b.classList.toggle('is-active', act);
      b.setAttribute('aria-selected', String(act));
    });
    updateTargetsForMode();
    updateOverlayUI();
  });
});

document.querySelectorAll('[data-cam]').forEach((btn) => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('[data-cam]').forEach((b) => b.classList.toggle('is-active', b === btn));
    setCameraPreset(btn.dataset.cam);
  });
});

document.getElementById('chkPointcloud').addEventListener('change', (e) => {
  cloudGroup.visible = e.target.checked;
  if (e.target.checked && (!currentScene?.pointcloud_preview?.length)) {
    showToast('当前场景无真实 4090 D 点云包，切换到 4090 D 实测场景即可叠加真实点云');
  }
});

document.getElementById('chkWireframe').addEventListener('change', () => {
  if (!currentScene) return;
  buildCabinet3D(currentScene.cabinet);
  buildItems3D(currentScene);
});

document.getElementById('chkClearance').addEventListener('change', () => {
  if (currentScene) rebuildClearanceBoxes(currentScene);
});

document.getElementById('overlayOpacity').addEventListener('input', (e) => {
  const v = Number(e.target.value);
  document.getElementById('photoOverlay').style.opacity = String(v / 100);
  document.getElementById('overlayOpacityVal').textContent = `${v}%`;
});

document.querySelectorAll('.tab-btn').forEach((btn) => {
  btn.addEventListener('click', () => {
    const tab = btn.dataset.tab;
    document.querySelectorAll('.tab-btn').forEach((b) => {
      const act = b === btn;
      b.classList.toggle('is-active', act);
      b.setAttribute('aria-selected', String(act));
    });
    document.querySelectorAll('.tab-panel').forEach((p) => {
      p.classList.toggle('is-active', p.id === `panel-${tab}`);
    });
  });
});

async function triggerReplan() {
  if (!currentScene) return;
  const strategy = document.getElementById('strategySelect').value;
  const updated = await apiJson(`/api/scenes/${currentScene.scene_id}/plan`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ strategy }),
  });
  renderSceneUI(updated);
  updateTargetsForMode();
  showToast('已按最新约束重新生成三维排布方案');
}

document.getElementById('btnReplan').addEventListener('click', triggerReplan);
document.getElementById('strategySelect').addEventListener('change', triggerReplan);

document.getElementById('itemForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  if (!currentScene || !selectedItemId) return;
  const body = {
    name: document.getElementById('editName').value.trim(),
    shape: document.getElementById('editShape').value,
    movable_or_open_direction: document.getElementById('editOpen').value,
    orientation_constraint: document.getElementById('editOrient').value,
    access_frequency: document.getElementById('editFreq').value,
    weight_class: document.getElementById('editWeight').value,
    dims_mm: [
      Number(document.getElementById('editW').value),
      Number(document.getElementById('editD').value),
      Number(document.getElementById('editH').value),
    ],
    no_stack_above: document.getElementById('editNoStack').checked,
    movable: !document.getElementById('editImmobile').checked,
    review_status: 'confirmed',
  };
  const updated = await apiJson(`/api/scenes/${currentScene.scene_id}/items/${selectedItemId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  renderSceneUI(updated);
  buildItems3D(updated);
  await refreshLedger(updated.scene_id);
  showToast('已保存修改并确认入库，三维排布已同步更新');
});

document.getElementById('btnRerunPipeline').addEventListener('click', async () => {
  if (!currentScene) return;
  showToast('正在后端重新执行三阶段滤波与 L2.5 平面拟合...');
  const updated = await apiJson(`/api/scenes/${currentScene.scene_id}/rerun-pipeline`, { method: 'POST' });
  renderSceneUI(updated);
  buildCabinet3D(updated.cabinet);
  buildPointcloud3D(updated.pointcloud_preview);
  buildItems3D(updated);
  showToast('后端真实 L2.5 + L2 + 规划流水线重跑完成');
});

document.getElementById('btnSaveGpu').addEventListener('click', async () => {
  const endpoint_url = document.getElementById('gpuEndpoint').value.trim();
  await apiJson('/api/gpu/config', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ endpoint_url }),
  });
  document.getElementById('gpuStatusNote').textContent = endpoint_url
    ? `已保存远程 GPU 节点：${endpoint_url}`
    : '已切换为本地实测数据包模式';
  showToast('远程推理配置已保存');
});

document.getElementById('btnUploadPhotos').addEventListener('click', async () => {
  const input = document.getElementById('photoInput');
  if (!input.files?.length) {
    showToast('请先选择 6 到 8 张手机无压缩原图');
    return;
  }
  const fd = new FormData();
  for (const f of input.files) fd.append('files', f);
  const res = await apiJson('/api/scenes/upload-photos', { method: 'POST', body: fd });
  document.getElementById('gpuStatusNote').textContent = `已无损保存 ${res.count} 张原图至 ${res.batch_dir}`;
  showToast(`已接收 ${res.count} 张无压缩原图`);
});

document.querySelectorAll('[data-inv-action]').forEach((btn) => {
  btn.addEventListener('click', async () => {
    if (!currentScene) return;
    const itemId = document.getElementById('ledgerItemSelect').value;
    const borrower = document.getElementById('borrowerInput').value.trim();
    const updated = await apiJson(`/api/scenes/${currentScene.scene_id}/items/${itemId}/inventory`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action: btn.dataset.invAction, borrower: borrower || null }),
    });
    renderSceneUI(updated);
    buildItems3D(updated);
    await refreshLedger(updated.scene_id);
    showToast('台账已更新，三维柜格与空间方案已同步重算');
  });
});

document.getElementById('btnUndo').addEventListener('click', async () => {
  if (!currentScene) return;
  try {
    const res = await apiJson(`/api/scenes/${currentScene.scene_id}/ledger/undo`, { method: 'POST' });
    renderSceneUI(res.scene);
    buildItems3D(res.scene);
    await refreshLedger(currentScene.scene_id);
    showToast(res.message);
  } catch (e) {
    showToast(e.message);
  }
});

function ruleTypeText(r) {
  const m = {
    IMMOBILE: '固定不可移动',
    NO_STACK_ABOVE: '上方禁止叠放',
    PREFER_FRONT: '优先前排易取',
    PREFER_BOTTOM: '优先放置下层',
    PREFER_TOP_COMP: '优先放置上层',
    LID_CLEARANCE: `顶部留空 ≥ ${Math.round(r.value_mm || 65)} mm`,
  };
  return m[r.constraint_type] || r.constraint_type;
}

function renderRulesList(rules) {
  const ul = document.getElementById('ruleList');
  if (!rules.length) {
    ul.innerHTML = '<li class="item-sub">当前暂无自定义偏好规则，可在上方直接输入中文要求。</li>';
    return;
  }
  ul.innerHTML = rules
    .map((r) => {
      const confirmed = r.source === 'USER_CONFIRMED';
      const srcText = confirmed ? '已确认生效' : '草稿待确认';
      const srcCls = confirmed ? 'status-pass' : 'status-warn';
      return `
        <li class="rule-row ${confirmed ? 'is-confirmed' : ''}">
          <div class="rule-main">
            <div class="rule-title">${r.target_label} · ${ruleTypeText(r)} <span class="status-cell ${srcCls}">[${srcText}]</span></div>
            <div class="rule-sub">原文：「${r.raw_text}」</div>
            ${r.conflict_note ? `<div class="rule-conflict">冲突提示：${r.conflict_note}</div>` : ''}
          </div>
          <div class="rule-actions">
            ${confirmed ? '' : `<button type="button" class="text-action-btn" data-confirm-rule="${r.rule_id}">确认生效</button>`}
            <button type="button" class="text-action-btn is-danger" data-delete-rule="${r.rule_id}">移除</button>
          </div>
        </li>`;
    })
    .join('');

  ul.querySelectorAll('[data-confirm-rule]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      if (!currentScene) return;
      const updated = await apiJson(`/api/scenes/${currentScene.scene_id}/rules/${btn.dataset.confirmRule}/confirm`, {
        method: 'POST',
      });
      renderSceneUI(updated);
      buildItems3D(updated);
      await refreshLedger(updated.scene_id);
      showToast('规则已确认生效，OR-Tools CP-SAT 已重新求解');
    });
  });

  ul.querySelectorAll('[data-delete-rule]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      if (!currentScene) return;
      const updated = await apiJson(`/api/scenes/${currentScene.scene_id}/rules/${btn.dataset.deleteRule}`, {
        method: 'DELETE',
      });
      renderSceneUI(updated);
      buildItems3D(updated);
      await refreshLedger(updated.scene_id);
      showToast('已移除规则并同步刷新排布');
    });
  });
}

async function handleParseRule() {
  if (!currentScene) return;
  const inp = document.getElementById('ruleInput');
  const text = inp.value.trim();
  if (!text) {
    showToast('请先输入一句中文收纳偏好');
    return;
  }
  try {
    const res = await apiJson(`/api/scenes/${currentScene.scene_id}/rules/parse`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }),
    });
    inp.value = '';
    renderSceneUI(res.scene);
    await refreshLedger(res.scene.scene_id);
    showToast(`已解析 ${res.parsed_count} 条草稿规则，请核对后点击「确认生效」`);
  } catch (e) {
    showToast(e.message);
  }
}

document.getElementById('btnParseRule').addEventListener('click', handleParseRule);
document.getElementById('ruleInput').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') {
    e.preventDefault();
    handleParseRule();
  }
});

// 3D click-to-select item
canvas.addEventListener('click', (e) => {
  const rect = canvas.getBoundingClientRect();
  pointer.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
  pointer.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
  raycaster.setFromCamera(pointer, camera);
  const hits = raycaster.intersectObjects(Array.from(itemMeshMap.values()), false);
  if (hits.length > 0) {
    const id = hits[0].object.userData.itemId;
    if (id) {
      selectItem(id);
      // Switch to draft review tab so user immediately sees its attributes
      document.querySelector('.tab-btn[data-tab="draft"]').click();
    }
  }
});

// Resize & smooth animation loop
function resizeRenderer() {
  const shell = canvas.parentElement;
  const w = Math.max(shell.clientWidth, 300);
  const h = Math.max(shell.clientHeight, 300);
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}

window.addEventListener('resize', resizeRenderer);
resizeRenderer();

function animate() {
  requestAnimationFrame(animate);
  for (const [id, tgt] of animTargetMap.entries()) {
    const mesh = itemMeshMap.get(id);
    if (!mesh) continue;
    mesh.position.lerp(tgt.pos, 0.14);
    mesh.scale.lerp(tgt.scale, 0.14);
  }
  controls.update();
  renderer.render(threeScene, camera);
}

animate();
init().catch((err) => {
  console.error(err);
  showToast(`初始化失败: ${err.message}`);
});
