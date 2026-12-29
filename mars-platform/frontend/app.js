import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

import { makeObject, modelOf, profileOf, sourceLabel, updateHighlight } from './models.js';
import { showRest, restReason, contactDiagram } from './contact.js';
import { setupCatalog } from './catalog.js';
import { setupSheet } from './sheet.js';
import { setupZones } from './zones.js';
import { buildFloor } from './floor.js';
import { roomPanel, roomRequest, fillRoomEditor, showSupport, mobility, parentSlot } from './room-ui.js';

const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, x => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
}[x]));
let library, focused = false, sceneToken = 0;
let surfaceMode = 'mesh', cameraMode = 'iso', showContact = false;
const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
const fmt = n => Number(n.toFixed(1));
const hasScene = (s) => s && s.scene_id === currentScene?.scene_id;

// State
let currentScene = null;
let viewMode = 'before'; // 'before' | 'after' | 'overlay'
let selectedItemId = null;
let animTargetMap = new Map(); // item_id -> { pos: Vector3, scale: Vector3, visible: bool }

// Three.js objects
const canvas = document.getElementById('threeCanvas');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: false });
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFShadowMap;
renderer.setClearColor(0xedf1f5, 1);

const threeScene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(42, 1.5, 0.02, 40);
const controls = new OrbitControls(camera, canvas);
controls.enableDamping = true;
controls.dampingFactor = 0.08;

// Lighting (clean studio daylight)
threeScene.add(new THREE.HemisphereLight(0xffffff, 0xe2eaf4, 1.76));
const dirLight = new THREE.DirectionalLight(0xfff7ec, 2.15);
dirLight.position.set(-1.6, 2.4, 2.2);
Object.assign(dirLight.shadow.camera, {left: -1.35, right: 1.35, top: 1.35, bottom: -1.35, near: 0.1, far: 7});
dirLight.shadow.normalBias = 0.0018;
dirLight.shadow.bias = -0.0003;
dirLight.castShadow = true;
dirLight.shadow.mapSize.set(1536, 1536);
threeScene.add(dirLight, dirLight.target);

const fillLight = new THREE.DirectionalLight(0xdde9f5, 0.9);
fillLight.position.set(1.6, 1.2, -1.1);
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
let localKeys = null, localStation = null, picking = false, hovered = [], stepIndex = null;
const stepAt = () => currentScene?.plan?.move_steps?.[stepIndex - 1];
function stopStep() {
  if (stepIndex === null) return;
  stepIndex = null;
  $('stepPreview').hidden = true;
  document.querySelectorAll('.move-line').forEach(b => b.removeAttribute('aria-current'));
  updateTargetsForMode(true);
  setCameraPreset(cameraMode);
}
function previewStep(n) {
  if (focused) showSingle(false);
  stepIndex = Math.max(0, Math.min(n, currentScene.plan.move_steps.length));
  $('stepPreview').hidden = false;
  const step = stepAt(), total = currentScene.plan.move_steps.length;
  $('stepInfo').textContent = step ? `${stepIndex}/${total}  ${step.item_name} → ${step.to_desc.split(' · ')[0]}` : '起点 · 当前散落位置';
  $('stepPrev').disabled = stepIndex === 0;
  $('stepNext').disabled = stepIndex >= total;
  document.querySelectorAll('.move-line').forEach(b => b.setAttribute('aria-current', String(+b.dataset.step === stepIndex)));
  updateTargetsForMode(true);
  setCameraPreset(cameraMode);
  if (window.innerWidth <= 980) window.scrollTo({top: 0, behavior: 'instant'});
}
function stepTargets() {
  const positions = new Map();
  const goals = new Map(currentScene.plan.placements.map(p => [p.item_id, p]));
  for (const step of currentScene.plan.move_steps.slice(0, stepIndex)) {
    if (step.action === 'move_to_buffer') {
      positions.set(step.item_id, step.staging_center_mm ?
        {center_mm:step.staging_center_mm, yaw_deg:step.staging_yaw_deg || 0} : null);
    } else positions.set(step.item_id, goals.get(step.item_id));
  }
  return positions;
}
$('stepPrev').onclick = () => previewStep(stepIndex - 1);
$('stepNext').onclick = () => previewStep(stepIndex + 1);
$('stopStep').onclick = stopStep;
function stationMembers(key) {
  const parents = viewMode === 'after' ? currentScene.plan.placements.map(p => [p.item_id, p.comp_id]) :
    currentScene.items.map(it => [it.item_id, it.geometry.comp_id_before]);
  const group = new Set([key]);
  for (let previous = 0; previous !== group.size;) {
    previous = group.size;
    for (const [k, parent] of parents) if (group.has(parent)) group.add(k);
  }
  return [...group];
}
function paintGroup(ids) {
  hovered = ids;
  const active = focused ? [] : hovered.length ? hovered : localKeys || [];
  for (const [id, mesh] of itemMeshMap) {
    const fade = active.length && !active.includes(id);
    const inStation = !localStation || focused || localKeys?.includes(id);
    if (animTargetMap.has(id)) mesh.visible = inStation && animTargetMap.get(id).visible;
    for (const mat of mesh.material) {
      mat.transparent = !!fade;
      mat.depthWrite = !fade;
      mat.opacity = fade ? .16 : 1;
      mat.emissive.setHex(stepAt()?.item_id === id ? 0x883800 :
        !focused && active.includes(id) ? 0x102323 : selectedItemId === id ? 0x06161b : 0);
    }
    mesh.castShadow = !fade;
  }
}
function focusGroup(ids, label, station = null) {
  localKeys = ids;
  localStation = station;
  clearanceGroup.visible = !station;
  $('localFocus').hidden = !ids;
  $('localName').textContent = ids ? label : '';
  if (focused) showSingle(false);
  paintGroup([]);
  setCameraPreset(station ? 'front' : 'iso');
}
const panel = roomPanel({
  station(key, name) {
    focusGroup(stationMembers(key), name + ' · 分层查看', key);
    if (window.innerWidth <= 980) window.scrollTo({top: 0, behavior:'instant'});
  },
  focus: focusGroup, paint: updateSelection, hover: paintGroup, step: previewStep, stop: stopStep,
  select(id) {
    selectItem(id);
    document.querySelector('[data-tab="draft"]').click();
    showSingle(true);
  },
  async record() {
    const result = await apiJson(`/api/scenes/${currentScene.scene_id}/record-layout`, {method:'POST'});
    if (!hasScene(result)) return;
    await loadScene(result.scene_id);
    showToast('已记录新位置，可在台账撤回');
  },
});
$('wholeFloor').onclick = () => focusGroup(null);
$('showZones').onchange = () => buildWorkspace(currentScene);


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
  if (currentScene && opts.method && url.startsWith(`/api/scenes/${currentScene.scene_id}/`)
      && !url.includes('?') && !url.endsWith('/model-preview')) {
    url += `?expected_revision=${currentScene.revision}`;
  }
  const res = await fetch(url, opts);
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    const info = Array.isArray(err.detail) ? `请检查输入：${err.detail[0].loc.slice(1).join('.')}` : err.detail;
    throw new Error(info || `HTTP ${res.status}`);
  }
  return res.json();
}

function clearGroup(group) {
  const resources = new Set();
  group.traverse(ch => {
    if (ch.geometry) resources.add(ch.geometry);
    if (ch.material) for (const m of [].concat(ch.material)) {
      resources.add(m);
      if (m.map) resources.add(m.map);
    }
  });
  group.clear();
  resources.forEach(obj => obj.dispose());
}

function buildWorkspace(sc) {
  clearGroup(cabinetGroup);
  if (sc.space) {
    renderer.setClearColor(0xe5ebee);
    controls.maxPolarAngle = Math.PI * .492;
    buildFloor(cabinetGroup, sc, dirLight, $('showZones').checked);
  } else {
    renderer.setClearColor(0xedf1f5);
    controls.maxPolarAngle = Math.PI;
    dirLight.position.set(-1.6, 2.4, 2.2);
    dirLight.target.position.set(0, 0, 0);
    Object.assign(dirLight.shadow.camera, {left: -1.35, right: 1.35, top: 1.35, bottom: -1.35, near: .1, far: 7});
    dirLight.shadow.camera.updateProjectionMatrix();
    buildCabinet3D(sc.cabinet);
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

  const addBoard = (bw, bh, bd, cx, cy, cz, mat = boardMat, top = false) => {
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
    mesh.userData.lid = edges.userData.lid = top;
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
  addBoard(w, t, d, w * 0.5, topZ + t * 0.5, -d * 0.5, boardMat, true);
  if (cab.compartments.every(c => c.back_wall_observed)) addBoard(w + 2 * t, topZ + 2 * t, t, w * 0.5, topZ * 0.5, -d - t * 0.5, backMat);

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

function buildItems3D(sc) {
  clearGroup(itemsGroup);
  itemMeshMap.clear();
  animTargetMap.clear();
  for (const it of sc.items) {
    const mesh = makeObject(it, library, $('chkWireframe').checked,
      sc.plan?.audit?.envelopes?.[it.item_id], sc.plan?.audit?.support?.[it.item_id]);
    const patch = contactDiagram(sc.plan?.audit?.resting?.[it.item_id], mesh.geometry);
    if (patch) { mesh.userData.contact = patch; mesh.add(patch); }
    itemsGroup.add(mesh);
    itemMeshMap.set(it.item_id, mesh);
  }
  updateTargetsForMode(true);
}

function computeItemTarget(it, placement) {
  const placed = viewMode === 'after' && !focused;
  const yaw = placed ? (placement?.yaw_deg ?? (placement?.rotated_90 ? 90 : 0)) : it.geometry.yaw_deg;
  return {
    pos: focused ? new THREE.Vector3() : mmToThree(...(placed && placement ? placement.center_mm : it.geometry.center_before_mm)),
    angle: focused ? 0 : THREE.MathUtils.degToRad(yaw),
    visible: focused ? it.item_id === selectedItemId : it.inventory_status === 'stored' && (!placed || !!placement),
  };
}

function toggleRotation(enabled) {
  controls.autoRotate = enabled;
  controls.autoRotateSpeed = 1.35;
  $('btnRotate').textContent = enabled ? '暂停' : '旋转';
  $('btnRotate').setAttribute('aria-pressed', String(enabled));
}

function showSingle(active) {
  focused = Boolean(active && selectedItemId);
  if (window.matchMedia('(max-width: 980px)').matches) window.scrollTo({top: 0, behavior: 'instant'});
  toggleRotation(false);
  showContact = false;
  surfaceMode = 'mesh';
  $('focusLabel').hidden = !focused;
  $('btnInspect').textContent = focused ? (currentScene.space ? '返回全景' : '返回整柜') : '单件细看';
  $('zonesWrap').hidden = focused || !currentScene.space;
  $('localFocus').hidden = focused || !localKeys;
  controls.maxPolarAngle = !focused && currentScene.space ? Math.PI * .492 : Math.PI;
  $('chkPointcloudWrap').hidden = focused || !currentScene?.pointcloud_preview?.length;
  $('chkClearance').parentElement.hidden = focused || viewMode !== 'after';
  cabinetGroup.visible = !focused;
  cloudGroup.visible = !focused && $('chkPointcloud').checked;
  updateTargetsForMode(true);
  updateOverlayUI();
  setCameraPreset(!focused && viewMode === 'overlay' && currentScene?.cameras?.length ? 'matched' : 'iso');
}

function updateSelection() {
  $('btnContact').setAttribute('aria-pressed', String(focused && showContact));
  const samples = itemMeshMap.get(selectedItemId)?.userData.samples;
  $('surfaceModes').hidden = !focused || !samples;
  for (const btn of document.querySelectorAll('[data-surface]')) {
    const chosen = btn.dataset.surface === surfaceMode;
    btn.classList.toggle('is-active', chosen);
    btn.setAttribute('aria-pressed', String(chosen));
  }
  for (const [id, mesh] of itemMeshMap) {
    mesh.receiveShadow = !focused;
    if (mesh.userData.top) mesh.userData.top.visible = !focused && panel.showCaps();
    if (mesh.userData.contact) mesh.userData.contact.visible = focused && showContact && id === selectedItemId;
    updateHighlight(mesh, selectedItemId === id, $('chkEnvelope').checked, focused ? surfaceMode : 'mesh');
  }
  paintGroup([]);
  for (const btn of $('modelRibbon').children) {
    btn.setAttribute('aria-pressed', String(btn.dataset.item === selectedItemId));
  }
  if (!currentScene) return;
  const picked = currentScene.items.find(i => i.item_id === selectedItemId);
  const surface = picked?.geometry.surface;
  const count = surface?.preview_mm?.length;
  if (focused && picked && showContact && itemMeshMap.get(selectedItemId)?.userData.contact) {
    $('canvasSummary').textContent = '色块：近底面片 · 虚线：支撑边界 · 方点：估算中心投影';
  } else if (focused && picked) {
    $('canvasSummary').textContent = count ? `原始采样子集 ${count.toLocaleString()} / ${surface.sample_count.toLocaleString()} 点 · 拖动旋转` :
      `${sourceLabel(picked)} · 拖动旋转 · 滚轮缩放`;
  } else {
    if (currentScene.space) {
      const {width_mm, depth_mm} = currentScene.space;
      const n = currentScene.items.filter(it => it.inventory_status === 'stored').length;
      const plan = currentScene.plan;
      $('canvasSummary').textContent = stepIndex !== null ? '静态步骤回放 · 橙色为本步物品，不表示搬运轨迹' : picking ? '点击地面校正中心位置 · Esc 取消' :
        `${width_mm / 1000} × ${depth_mm / 1000} m · ${viewMode === 'after' ?
          '建议落位 ' + plan.placements.length + '/' + n + ' 件' : '原位 ' + n + ' 件'} · 拖动旋转，滚轮缩放`;
      return;
    }
    const first = currentScene.cabinet.compartments[0];
    const n = currentScene.items.filter(i => i.inventory_status === 'stored').length;
    const total = currentScene.items.length;
    const h = currentScene.cabinet.compartments.at(-1).shelf_z_top;
    const label = viewMode === 'after' && currentScene.plan ?
      `候选 ${currentScene.plan.placements.length}/${n} 件 · ${currentScene.plan.audit?.status === 'BLOCKED' ? '不可执行' : '仅预览'}` :
      `在库 ${n}/${total} 件`;
    $('canvasSummary').textContent = `${[first.inner_width_x, first.inner_depth_y, h].map(fmt).join(' × ')} mm · ${label}`;
  }
}

function renderModel(it) {
  $('modelInspector').hidden = false;
  const model = modelOf(it, library);
  const g = it.geometry;
  const name = it.attributes.name.value || it.item_id;
  $('modelTitle').textContent = name;
  showRest(currentScene.plan?.audit?.resting?.[it.item_id]);
  showSupport(currentScene, it, viewMode === 'after');
  $('modelSource').textContent = sourceLabel(it);
  $('focusName').textContent = `${name} · ${sourceLabel(it)}`;
  $('modelDims').replaceChildren(...g.dims_mm.map((v, i) => {
    const box = document.createElement('div');
    const label = document.createElement('span');
    label.textContent = ['占宽 X', '占深 Y', '占高 Z'][i] + ' / mm';
    const size = document.createElement('strong');
    size.textContent = fmt(v);
    box.append(label, size);
    return box;
  }));
  const stats = model.sample_count ? `${model.sample_count.toLocaleString()} 点 · 网格间距 ${fmt(model.pitch_mm)} mm · ` : '';
  const detail = model.detail_faces > model.triangles.length ? `${model.detail_faces.toLocaleString()} → ` : '';
  $('modelEvidence').textContent = `${stats}${detail}${model.triangles.length.toLocaleString()} 个三角面。${model.notes[0] || ''}`;
  $('stlLink').href = `/api/scenes/${currentScene.scene_id}/items/${it.item_id}/model.stl`;
  $('glbLink').href = `/api/scenes/${currentScene.scene_id}/items/${it.item_id}/model.glb`;
  const observed = model.observed_span_mm;
  $('captureEvidence').hidden = !observed;
  $('captureEvidence').textContent = observed ?
    `原始点跨度 ${observed.map(fmt).join(' × ')} mm · 上方是含提面厚度的规划包络` : '';
  $('editProfile').closest('label').hidden = $('editProfile').disabled = Boolean(g.surface);
  $('editProfile').value = g.surface ? '' : profileOf(it);
}

function rebuildClearanceBoxes(sceneData) {
  clearGroup(clearanceGroup);
  const showClr = stepIndex === null && !focused && document.getElementById('chkClearance').checked;
  clearanceGroup.visible = showClr;
  if (!showClr || !sceneData.plan) return;

  const pads = sceneData.plan.audit?.work_pads || {};
  for (const pl of sceneData.plan.placements) {
    if (pads[pl.item_id] && viewMode === 'after') {
      const pad = pads[pl.item_id], z = pl.center_mm[2] + pl.dims_mm[2] / 2 + .8;
      const frame = new THREE.BufferGeometry().setFromPoints([...pad, pad[0]].map(([x,y]) => mmToThree(x,y,z)));
      const line = new THREE.Line(frame, new THREE.LineDashedMaterial({
        color:0xf5ffff, dashSize:.031, gapSize:.022, transparent:true, opacity:.87, depthWrite:false,
      }));
      line.computeLineDistances();
      clearanceGroup.add(line);
    }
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

function updateTargetsForMode(instant = false) {
  if (!currentScene) return;
  if (localStation) localKeys = stationMembers(localStation);
  const placementById = new Map((currentScene.plan?.placements || []).map((p) => [p.item_id, p]));
  const replay = stepIndex === null ? null : stepTargets();
  for (const it of currentScene.items) {
    const tgt = computeItemTarget(it, placementById.get(it.item_id));
    if (replay) {
      const step = replay.get(it.item_id);
      tgt.visible = it.inventory_status === 'stored' && step !== null;
      tgt.pos = mmToThree(...(step?.center_mm || it.geometry.center_before_mm));
      tgt.angle = THREE.MathUtils.degToRad(step?.yaw_deg ?? it.geometry.yaw_deg);
    }
    animTargetMap.set(it.item_id, tgt);
    const mesh = itemMeshMap.get(it.item_id);
    if (mesh) {
      mesh.visible = tgt.visible;
      if (instant || reducedMotion || currentScene.space) {
        mesh.position.copy(tgt.pos);
        mesh.rotation.y = tgt.angle;
      }
    }
  }
  rebuildClearanceBoxes(currentScene);
  updateSelection();
}

function setCameraPreset(preset) {
  if (!currentScene) return;
  cameraMode = preset;
  document.querySelectorAll('[data-cam]').forEach(b => b.classList.toggle('is-active', b.dataset.cam === preset));
  const selected = currentScene.items.find(it => it.item_id === selectedItemId);
  camera.clearViewOffset();
  if (preset === 'matched' && currentScene.cameras?.length && !focused) {
    const cam0 = currentScene.cameras[0];
    camera.position.copy(mmToThree(...cam0.cam_pos_cab_mm));
    controls.target.copy(mmToThree(...cam0.cam_target_cab_mm));
    controls.update();
    return;
  }
  const w = canvas.clientWidth, h = canvas.clientHeight;
  if (!w || !h) return;
  let center, size, fitPoints;
  if (focused && selected) {
    center = new THREE.Vector3();
    size = selected.geometry.dims_mm;
  } else if (currentScene.space) {
    const {width_mm: w, depth_mm: d} = currentScene.space;
    const region = new THREE.Box3();
    fitPoints = [];
    const add = v => {region.expandByPoint(v); fitPoints.push(v);};
    if (!localKeys) for (const x of [0, w]) for (const y of [0, d]) add(mmToThree(x, y, 0));
    const history = new Map(currentScene.items.map(it => [it.item_id, it.geometry]));
    const plans = new Map((currentScene.plan?.placements || []).map(p => [p.item_id, p]));
    for (const [id, target] of animTargetMap) {
      if (!target.visible || (localKeys && !localKeys.includes(id))) continue;
      const geo = itemMeshMap.get(id)?.geometry;
      if (!geo) continue;
      if (!geo.boundingBox) geo.computeBoundingBox();
      const {min, max} = geo.boundingBox;
      const up = new THREE.Vector3(0, 1, 0);
      for (const x of [min.x, max.x]) for (const y of [min.y, max.y]) for (const z of [min.z, max.z]) {
        if (localKeys) add(new THREE.Vector3(x, y, z).applyAxisAngle(up, target.angle).add(target.pos));
        else {
          // 前后视图以同一组极点取景，切换状态时地面、坐标和相机不跳动。
          const g = history.get(id), pl = plans.get(id);
          add(new THREE.Vector3(x,y,z).applyAxisAngle(up, THREE.MathUtils.degToRad(g.yaw_deg))
            .add(mmToThree(...g.center_before_mm)));
          if (pl) add(new THREE.Vector3(x,y,z).applyAxisAngle(up, THREE.MathUtils.degToRad(pl.yaw_deg || 0))
            .add(mmToThree(...pl.center_mm)));
        }
      }
    }
    if (!fitPoints.length) {add(mmToThree(0,0,0)); add(mmToThree(w,d,0));}
    center = region.getCenter(new THREE.Vector3());
    size = [w, d, region.max.y * 1000];
  } else {
    const first = currentScene.cabinet.compartments[0];
    const top = currentScene.cabinet.compartments.at(-1).shelf_z_top;
    const wood = currentScene.cabinet.board_thickness_mm;
    center = mmToThree(first.inner_width_x / 2, first.inner_depth_y / 2, top / 2);
    size = [first.inner_width_x + 2 * wood, first.inner_depth_y + 2 * wood, top + 2 * wood];
  }
  const dir = new THREE.Vector3(...(preset === 'front' ? [0, currentScene.space && !focused ? .05 : 0, 1] :
    preset === 'top' ? [0, 1, 0.0001] : focused ?
      (size[2] < Math.min(size[0], size[1]) * 0.6 ? [0.33, 1.24, 1] : [0.46, 0.6, 1]) :
      currentScene.space ? [.18, 1.12, 1] :
      currentScene.cabinet.compartments.length === 1 ? [0.27, 0.72, 1] : [0.245, 0.19, 1])).normalize();
  if (localStation && !focused && preset !== 'top') {
    if (preset === 'front') dir.set(0, .13, 1).normalize();
    dir.applyAxisAngle(new THREE.Vector3(0,1,0), animTargetMap.get(localStation)?.angle || 0);
  }
  const right = new THREE.Vector3().crossVectors(camera.up, dir).normalize();
  const up = new THREE.Vector3().crossVectors(dir, right);
  const shell = canvas.getBoundingClientRect();
  const edge = document.querySelector(focused ? '.focus-label' : '.canvas-toolbar').getBoundingClientRect();
  const topMargin = Math.min(0.30 * h, edge.bottom - shell.top + 16);
  const bottom = document.querySelector('.canvas-bottom-stack').getBoundingClientRect();
  const bottomMargin = Math.min(0.30 * h, shell.bottom - bottom.top + 12);
  const tan = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
  const tanX = tan * Math.max(w * 0.85, w - 68) / h;
  const tanY = tan * (h - topMargin - bottomMargin) / h;
  let distance = 0;
  const p = new THREE.Vector3();
  const fit = (x, y, z) => {
    p.set(x / 1000, z / 1000, -y / 1000);
    const d = p.dot(dir) + Math.max(Math.abs(p.dot(right)) / tanX, Math.abs(p.dot(up)) / tanY);
    distance = Math.max(d, distance);
  };
  if (fitPoints) {
    for (const v of fitPoints) fit((v.x-center.x)*1000, (center.z-v.z)*1000, (v.y-center.y)*1000);
  } else if (focused && selected && !$('chkEnvelope').checked && itemMeshMap.has(selectedItemId)) {
    const geo = itemMeshMap.get(selectedItemId).geometry.getAttribute('position');
    for (let i = 0; i < geo.count; i++) fit(geo.getX(i) * 1000, -geo.getZ(i) * 1000, geo.getY(i) * 1000);
  } else {
    for (const x of [-1, 1]) for (const y of [-1, 1]) for (const z of [-1, 1]) {
      fit(x * size[0] / 2, y * size[1] / 2, z * size[2] / 2);
    }
  }
  let offsetX = 0, offsetY = (bottomMargin - topMargin) / 2;
  if (fitPoints) {
    // 地面高度不对称，按实际投影边界居中，不拿空中的四个角给画面留白。
    const projected = fitPoints.map(pt => {
      const p = pt.clone().sub(center);
      return [p.dot(right), -p.dot(up), p.dot(dir)];
    });
    function limits(at) {
      let l = Infinity, r = -Infinity, t = Infinity, b = -Infinity;
      for (const [x, y, z] of projected) {
        const k = h / (2 * tan * (at - z));
        l = Math.min(l, x*k); r = Math.max(r, x*k);
        t = Math.min(t, y*k); b = Math.max(b, y*k);
      }
      return {l,r,t,b};
    }
    let low = Math.max(...projected.map(p=>p[2])) + .0001, high = distance;
    for (let i = 0; i < 14; i++) {
      const mid = (low + high) / 2, box = limits(mid);
      if (box.r - box.l > w - 36 || box.b - box.t > h - topMargin - bottomMargin) low = mid;
      else high = mid;
    }
    distance = high * (localKeys ? 1.09 : 1.015);
    const box = limits(distance);
    offsetX = (box.r + box.l) / 2;
    offsetY += (box.b + box.t) / 2;
  } else distance *= focused ? 1.045 : 1.01;
  camera.near = Math.max(0.00001, Math.min(0.015, distance / 150));
  camera.far = Math.max(40, distance * 12);
  camera.position.copy(center).addScaledVector(dir, distance);
  camera.setViewOffset(w, h, offsetX, offsetY, w, h);
  controls.target.copy(center);
  controls.update();
}

function updateOverlayUI() {
  const img = document.getElementById('photoOverlay');
  const bar = document.getElementById('overlayBar');
  const hasPhoto = Boolean(currentScene?.cameras?.[0]?.image_path);
  if (!focused && viewMode === 'overlay' && hasPhoto) {
    img.src = currentScene.cameras[0].image_path;
    img.hidden = false;
    bar.hidden = false;
    setCameraPreset('matched');
  } else {
    img.hidden = true;
    bar.hidden = true;
    if (!focused && viewMode === 'overlay' && !hasPhoto) {
      showToast('当前场景没有参考图');
    }
  }
}

// Render Inspector UI
function renderSceneUI(sc) {
  stepIndex = null;
  $('stepPreview').hidden = true;
  currentScene = sc;
  if (sc.space) {
    buildWorkspace(sc);
    if (localKeys && !localKeys.every(k => sc.plan.audit.guide[k])) {
      localKeys = localStation = null;
      clearanceGroup.visible = true;
      $('localFocus').hidden = true;
    }
  }
  $('sceneDownload').href = `/api/scenes/${sc.scene_id}/export.json`;
  $('btnRerunPipeline').hidden = !['scene_4090d_da3large', 'scene_4090d_vggt', 'scene_dorm_35cm_triarm'].includes(sc.scene_id);
  $('modelInspector').hidden = $('itemEditorBlock').hidden = !sc.items.length;
  $('itemCount').textContent = `共 ${sc.items.length} 件`;
  $('modelRibbon').replaceChildren(...sc.items.map((it, i) => {
    const btn = document.createElement('button');
    btn.dataset.item = it.item_id;
    btn.title = it.attributes.name.value || it.item_id;
    btn.setAttribute('aria-label', `选中 ${btn.title}`);
    btn.style.setProperty('--item-color', it.geometry.color_hex);
    btn.setAttribute('aria-pressed', String(it.item_id === selectedItemId));
    btn.textContent = sc.space ? btn.title : String(i + 1).padStart(2, '0');
    btn.onclick = () => { selectItem(it.item_id); document.querySelector('[data-tab="draft"]').click(); };
    return btn;
  }));
  document.getElementById('sceneDesc').textContent = sc.description;

  const pcWrap = document.getElementById('chkPointcloudWrap');
  const pcChk = document.getElementById('chkPointcloud');
  const pcLbl = document.getElementById('chkPointcloudLabel');
  const pcCount = (sc.pointcloud_preview || []).length;
  if (pcCount > 0) {
    pcWrap.hidden = focused;
    pcLbl.textContent = `点云 (${pcCount})`;
  } else {
    pcChk.checked = false;
    cloudGroup.visible = false;
    pcWrap.hidden = true;
  }

  // 1. Plan panel
  const plan = sc.plan;
  document.querySelector('[data-view-mode="overlay"]').disabled = !sc.cameras?.[0]?.image_path;
  document.querySelector('[data-view-mode="after"]').disabled = !plan;
  if (plan) {
    $('strategySelect').value = plan.strategy;
    $('planGap').value = plan.gap_mm;
    $('planLid').value = plan.lid_clearance_mm;
    showGate(plan);
    document.getElementById('planMetrics').innerHTML = `
      <div class="metric-cell">
        <div class="metric-label">高频物品前排比例</div>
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
        <div class="metric-label">包络体积占比（前 / 后）</div>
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
          <td>${esc(ck.name)}</td>
          <td class="status-cell ${ck.passed ? 'status-pass' : 'status-fail'}">${ck.passed ? '通过' : '未通过'}</td>
          <td>${esc(ck.detail)}</td>
        </tr>`
      )
      .join('');
    document.getElementById('planSteps').innerHTML = plan.steps.map((s) => `<li>${esc(s.replace(/^\d+\.\s*/, ''))}</li>`).join('');
  }

  panel.sync(sc, viewMode);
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
        <li class="item-row ${selectedItemId === it.item_id ? 'is-selected' : ''}" tabindex="0" role="button" data-item-id="${esc(it.item_id)}">
          <div class="item-row-main">
            <span class="swatch" style="background:${it.geometry.color_hex}"></span>
            <div>
              <div class="item-name">${esc(nm)}${esc(invText)}</div>
              <div class="item-sub">${w}×${d}×${h} mm | ${esc(it.attributes.movable_or_open_direction.value || '未知开合')}${fixText}${symText}</div>
            </div>
          </div>
          <span class="item-state-text ${revCls}">${revLabel}</span>
        </li>`;
    })
    .join('');

  listEl.querySelectorAll('.item-row').forEach((row) => {
    row.addEventListener('click', () => selectItem(row.dataset.itemId));
    row.onkeydown = e => {
      if (['Enter', ' '].includes(e.key)) { e.preventDefault(); row.click(); }
    };
  });

  if (!sc.items.length) {
    selectedItemId = null;
    listEl.innerHTML = '<li class="muted-copy">添加一件物品，从单件点集或手工测量开始。</li>';
    if (focused) showSingle(false);
  }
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
      <div class="metric-value">${esc(r.model_name.split(' ')[0])} · ${sc.space ? '地面坐标' : sc.cabinet.tilt_corrected_deg + '°'}</div>
    </div>
    <div class="metric-cell">
      <div class="metric-label">滤波保留点 / 原始点</div>
      <div class="metric-value">${r.n_points_raw ? r.n_points_filtered.toLocaleString() + ' / ' + r.n_points_raw.toLocaleString() : '未运行'}</div>
    </div>
    <div class="metric-cell">
      <div class="metric-label">Role D 尺度与各向异性</div>
      <div class="metric-value">${cal.anisotropy_pct == null ? '未观测' : fmt(cal.anisotropy_pct) + '%'} ${cal.method === 'a4_2d' ? '· Z 未独立标定' : cal.anisotropy_alert ? '需复核' : ''}</div>
    </div>
    <div class="metric-cell">
      <div class="metric-label">独立验算平均相对误差</div>
      <div class="metric-value">${cal.mre_pct == null ? '无独立预测，不评分' : cal.mre_pct + '% · ' + cal.independent_checks.length + ' 条柜边'}</div>
    </div>
  `;
  const calBody = document.querySelector('#calibTable tbody');
  calBody.innerHTML = (cal.independent_checks || [])
    .map(
      (ck) => `
      <tr>
        <td>${esc(ck.name)}</td>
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
    .map((it) => `<option value="${esc(it.item_id)}">${esc(it.attributes.name.value || it.item_id)}（${it.inventory_status === 'stored' ? '在库' : it.inventory_status === 'lent' ? '已借出' : '已取出'}）</option>`)
    .join('');
  if (selectedItemId) legSel.value = selectedItemId;
  syncInventory();
}

function syncInventory() {
  const itemId = $('ledgerItemSelect').value;
  const it = currentScene?.items.find(i => i.item_id === itemId);
  const stored = it?.inventory_status === 'stored';
  const anchor = currentScene?.space && stored && (it.role !== 'object' && currentScene.plan?.audit?.fixed?.[itemId]);
  const children = currentScene?.space && stored ? currentScene.items.filter(i =>
    i.inventory_status === 'stored' && i.geometry.comp_id_before === itemId) : [];
  const why = !it ? '没有可登记的物品。' : anchor ? '固定家具和障碍不参加取出、借出。' :
    children.length ? `请先移走上面的 ${children.length} 件物品，再取出支座。` :
      !stored ? '已离开现场，归还前将检查原位是否仍可用。' : '';
  $('inventoryReason').textContent = why;
  $('inventoryReason').hidden = !why;
  $('borrowerInput').disabled = !stored || !!why;
  for (const b of document.querySelectorAll('[data-inv-action]')) {
    b.disabled = b.dataset.invAction === 'return_item' ? !it || stored : !stored || !!why;
  }
}
$('ledgerItemSelect').addEventListener('change', syncInventory);

function populateItemEditor(it) {
  renderModel(it);
  fillRoomEditor(currentScene, it);
  document.getElementById('itemEditorBlock').hidden = false;
  document.getElementById('editorTitle').textContent = `审核物品：${it.attributes.name.value || it.item_id}`;
  const unrel = it.geometry.unreliable_axes?.length ? `遮挡告警轴：${it.geometry.unreliable_axes.join('/')}` : '没有轴向标记，仍需核实';
  document.getElementById('editorMeta').textContent =
    `${it.attributes.model_used} · ${it.attributes.vote_runs} 次模型调用 · ${unrel}`;

  document.getElementById('editName').value = it.attributes.name.value || '';
  document.getElementById('editShape').value = it.attributes.shape.value || '其他';
  document.getElementById('editOpen').value = it.attributes.movable_or_open_direction.value || '无法判断';
  document.getElementById('editOrient').value = it.attributes.orientation_constraint.value || '无法判断';
  document.getElementById('editFreq').value = it.geometry.access_frequency;
  document.getElementById('editWeight').value = it.geometry.weight_class;
  document.getElementById('editW').value = it.geometry.dims_mm[0];
  document.getElementById('editD').value = it.geometry.dims_mm[1];
  document.getElementById('editH').value = it.geometry.dims_mm[2];
  $('editNoStack').checked = it.attributes.no_stack_above.value !== false;
  $('editNoStack').indeterminate = it.attributes.no_stack_above.value == null;
  document.getElementById('editImmobile').checked = it.movable === false;
  mobility();

  const a = it.attributes;
  $('vlmEvidenceList').textContent = [
    '开合依据：' + (a.movable_or_open_direction.evidence || '未核对'),
    '朝向依据：' + (a.orientation_constraint.evidence || '未核对'),
    '稳定姿态：' + (a.stable_poses.value?.join?.(' / ') || '未知'),
    gEvidence(it),
  ].filter(Boolean).join('\n');
}

function gEvidence(item) {
  const g = item.geometry;
  return g.view_point_counts?.length ? '各视角有效点：' + g.view_point_counts.join(' · ') : '';
}

function selectItem(itemId) {
  selectedItemId = itemId;
  $('ledgerItemSelect').value = itemId;
  syncInventory();
  updateSelection();
  document.querySelectorAll('#itemList .item-row').forEach((r) => {
    r.classList.toggle('is-selected', r.dataset.itemId === itemId);
  });
  const it = currentScene?.items.find((x) => x.item_id === itemId);
  if (it) {
    populateItemEditor(it);
    if (focused) showSingle(true);
    document.querySelector('.inspector-body').scrollTop = 0;
  }
}

async function refreshLedger(sceneId) {
  const data = await apiJson(`/api/scenes/${sceneId}/ledger`);
  if (sceneId !== currentScene?.scene_id) return;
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
        <td>${esc(ev.detail)}</td>
        <td class="status-cell ${ev.reverted ? 'status-warn' : 'status-pass'}">${ev.reverted ? '已撤回' : '生效中'}</td>
      </tr>`
    )
    .join('');
}

function showGate(plan) {
  const audit = plan.audit || {};
  const gate = $('planGate');
  gate.dataset.status = audit.status || 'BLOCKED';
  const reasons = {
    UNSTABLE_POSE: '支撑不成立', VERIFY_SUPPORT: '复核支撑',
    FIXED_MOVED: '固定物品被移动', OUT_OF_BOUNDS: '占位越界', UNPLACED: '未放置',
    FINAL_MISMATCH: '搬移未到终态', BUFFER_NOT_EMPTY: '暂存区未清空', BAD_SUPPORT: '支撑不足',
    GAP: '间隙不足', CLEARANCE: '顶部净空不足', COLLISION: '物品相交',
    PICK_BLOCKED: '直取路径受阻', PLACE_BLOCKED: '直放路径受阻', BUFFER_CAPACITY: '暂存位不足',
    VERIFY_AXES: '测量外包络', DRAFT: '核对草稿', VERIFY_ACTION: '核对开合与承重', INITIAL_SUPPORT_UNKNOWN: '核实支撑面',
    CHECK_CABINET: '核对柜体', NO_STORED_ITEMS: '当前无在库物品',
  };
  const items = [...(audit.failures || []), ...(audit.review || []),
    ...(audit.before_issues || []).filter(i => !i.clearable && i.code !== 'AISLE')];
  const byId = id => currentScene.items.find(i => i.item_id === id)?.attributes.name.value || id;
  const label = {BLOCKED: '不可执行', PREVIEW: '仅预览', REVIEW: '核对原位', NEEDS_REVIEW: '需要复核'}[audit.status] || '未复核';
  const summary = document.createElement('strong');
  summary.textContent = `${label} · 已放置 ${plan.placements.length}/${currentScene.items.filter(i => i.inventory_status === 'stored').length} 件`;
  gate.replaceChildren(summary);
  for (const f of items) {
    const row = document.createElement('div');
    const deficit = f.deficit_mm || f.min_height_deficit_mm;
    const name = f.item ? byId(f.item) : (f.items || []).map(byId).join('、');
    row.textContent = f.detail || [name, reasons[f.code] || f.code, restReason[f.reason], f.axis || f.axes?.join('/'),
      deficit ? '差 ' + fmt(deficit) + ' mm' : '', f.blocked_by?.length ? '被 ' + f.blocked_by.map(byId).join('、') + ' 挡住' : ''].filter(Boolean).join(' · ');
    gate.append(row);
  }
}

async function loadScene(sceneId) {
  const token = ++sceneToken;
  const sc = await apiJson(`/api/scenes/${sceneId}`);
  if (token !== sceneToken) return;
  selectedItemId = (!sc.space && sc.items.find(i => i.geometry.profile === 'mug')?.item_id) || sc.items[0]?.item_id || null;
  focused = false;
  viewMode = 'before';
  localKeys = localStation = null;
  clearanceGroup.visible = true;
  $('localFocus').hidden = true;
  picking = false;
  $('threeCanvas').style.cursor = '';
  renderSceneUI(sc);
  if (!sc.space) buildWorkspace(sc);
  document.querySelector(sc.space ? '[data-tab="organize"]' : '[data-tab="draft"]').click();
  buildPointcloud3D(sc.pointcloud_preview);
  buildItems3D(sc);
  showSingle(false);
  document.querySelector('[data-view-mode="before"]').click();
  await refreshLedger(sceneId);
}

async function init() {
  const [listData, models] = await Promise.all([apiJson('/api/scenes'), apiJson('/api/model-library')]);
  library = models;
  const sel = $('sceneSelect');
  sel.replaceChildren(...listData.scenes.map(s => new Option(s.title, s.scene_id)));
  if (Object.keys(listData.unavailable_examples || {}).length) showToast('部分点图示例未能加载，请核对数据包。');
  setupZones(() => currentScene, apiJson, async (sc, create) => {
    if (create) sel.add(new Option(sc.title, sc.scene_id));
    sel.value = sc.scene_id;
    await loadScene(sc.scene_id);
    showToast(create ? '已创建开放空间' : '已更新分区并重新规划');
  });
  setupSheet(() => currentScene, apiJson, async (sc, count) => {
    await loadScene(sc.scene_id);
    document.querySelector('[data-tab="organize"]').click();
    showToast(`新增 ${count} 件，整批可在台账撤回`);
  });
  setupCatalog(() => currentScene, apiJson, async (sc, cabinet) => {
    if (cabinet) {
      sel.add(new Option(sc.title, sc.scene_id));
      sel.value = sc.scene_id;
      await loadScene(sc.scene_id);
    } else {
      selectedItemId = sc.items.at(-1).item_id;
      renderSceneUI(sc);
      buildItems3D(sc);
      showSingle(true);
      await refreshLedger(sc.scene_id);
    }
    document.querySelector('[data-tab="draft"]').click();
    showToast(cabinet ? '已创建手量柜格' : '模型已加入草稿，请核对包络与物理属性');
  }, library);

  const gpuCfg = await apiJson('/api/gpu/config');
  document.getElementById('gpuEndpoint').value = gpuCfg.endpoint_url || '';

  if (listData.scenes.length > 0) {
    const params = new URLSearchParams(location.search);
    const target = listData.scenes.find(s => s.scene_id === params.get('scene')) || listData.scenes[0];
    sel.value = target.scene_id;
    await loadScene(target.scene_id);
    const profileItems = currentScene.items.filter(i => i.geometry.profile === params.get('profile'));
    const item = currentScene.items.find(i => i.item_id === params.get('item')) ||
      (params.has('profile') && profileItems.length === 1 ? profileItems[0] : undefined);
    if (item) {
      selectItem(item.item_id);
      document.querySelector('[data-tab="draft"]').click();
    }
    if (params.get('view') === 'after') document.querySelector('[data-view-mode="after"]').click();
    if (currentScene.space && !item) {
      const tab = params.get('panel');
      if (['steps','support'].includes(tab)) document.querySelector(`[data-filter="${tab}"]`).click();
      const shelf = Number(params.get('station'));
      if (tab === 'support' && Number.isInteger(shelf) && shelf > 0) {
        document.querySelectorAll('.tier-info .text-link')[shelf-1]?.click();
      }
    }
    if (params.get('envelope') === '1') {
      $('chkEnvelope').checked = true;
      updateSelection();
    }
    if (params.get('focus') === '1') showSingle(true);
    if (focused && item && params.get('contact') === '1' && !$('btnContact').hidden) $('btnContact').click();
  }
}

$('btnInspect').onclick = () => showSingle(!focused);
$('backToCabinet').onclick = () => showSingle(false);
$('chkEnvelope').onchange = () => {
  updateSelection();
  if (focused) setCameraPreset(cameraMode);
};
$('btnRotate').onclick = () => toggleRotation(!controls.autoRotate);
$('btnContact').onclick = () => {
  showContact = !showContact;
  toggleRotation(false);
  if (showContact) surfaceMode = 'mesh';
  setCameraPreset(showContact ? 'top' : 'iso');
  updateSelection();
};
controls.addEventListener('start', () => { if (controls.autoRotate) toggleRotation(false); });
for (const btn of document.querySelectorAll('[data-surface]')) {
  btn.onclick = () => { surfaceMode = btn.dataset.surface; updateSelection(); };
}
$('toEditor').onclick = () => $('itemEditorBlock').scrollIntoView({block: 'start'});
window.addEventListener('keydown', e => {
  if (e.key !== 'Escape' || document.querySelector('dialog[open]')) return;
  if (picking) stopPicking();
  else if (focused) showSingle(false);
  else if (stepIndex !== null) stopStep();
  else if (localKeys) focusGroup(null);
});
window.addEventListener('unhandledrejection', e => {
  if (e.reason instanceof Error) showToast(e.reason.message);
});

// Event wiring
document.getElementById('sceneSelect').addEventListener('change', (e) => loadScene(e.target.value));

document.querySelectorAll('[data-view-mode]').forEach((btn) => {
  btn.addEventListener('click', () => {
    viewMode = btn.dataset.viewMode;
    if (!currentScene) return;
    if (picking) stopPicking();
    stopStep();
    if (currentScene.space) {
      panel.sync(currentScene, viewMode);
      const picked = currentScene.items.find(i => i.item_id === selectedItemId);
      if (picked) showSupport(currentScene, picked, viewMode === 'after');
    }
    if (focused) showSingle(false);
    $('chkClearance').parentElement.hidden = viewMode !== 'after';
    if (viewMode !== 'overlay' && cameraMode === 'matched') setCameraPreset('iso');
    document.querySelectorAll('[data-view-mode]').forEach((b) => {
      const act = b === btn;
      b.classList.toggle('is-active', act);
      b.setAttribute('aria-selected', String(act));
    });
    updateTargetsForMode();
    if (currentScene.space) setCameraPreset(cameraMode);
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
    showToast('当前场景无柜体点云。');
  }
});

document.getElementById('chkWireframe').addEventListener('change', () => {
  if (!currentScene) return;
  buildWorkspace(currentScene);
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
    document.querySelector('.inspector-body').scrollTop = 0;
    document.querySelectorAll('.tab-btn').forEach((b) => {
      const act = b === btn;
      b.classList.toggle('is-active', act);
      b.setAttribute('aria-selected', String(act));
    });
    document.querySelectorAll('.tab-panel').forEach((p) => {
      p.classList.toggle('is-active', p.id === `panel-${tab}`);
    });
    stopStep();
    if (tab !== 'organize' && localKeys) focusGroup(null);
    if (picking) stopPicking();
    updateSelection();
  });
});

async function triggerReplan() {
  if (!currentScene) return;
  const strategy = document.getElementById('strategySelect').value;
  if (!$('planGap').reportValidity() || !$('planLid').reportValidity()) return;
  const updated = await apiJson(`/api/scenes/${currentScene.scene_id}/plan`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ strategy, gap_mm: Number($('planGap').value), lid_clearance_mm: Number($('planLid').value) }),
  });
  if (!hasScene(updated)) return;
  renderSceneUI(updated);
  document.querySelector('[data-tab="plan"]').click();
  document.querySelector('[data-view-mode="after"]').click();
  showToast(updated.plan.audit?.status === 'BLOCKED' ? '复核未通过，请查看阻断原因' : '已生成候选排布，仅供复核');
}

document.getElementById('btnReplan').addEventListener('click', triggerReplan);
document.getElementById('strategySelect').addEventListener('change', triggerReplan);

document.getElementById('itemForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  if (!currentScene || !selectedItemId) return;
  const body = {
    ...roomRequest(currentScene, selectedItemId),
    profile: $('editProfile').value || undefined,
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
    no_stack_above: $('editNoStack').indeterminate ? undefined : $('editNoStack').checked,
    movable: !document.getElementById('editImmobile').checked,
    review_status: $('editNoStack').indeterminate ? 'draft' : 'confirmed',
  };
  const updated = await apiJson(`/api/scenes/${currentScene.scene_id}/items/${selectedItemId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  renderSceneUI(updated);
  buildItems3D(updated);
  await refreshLedger(updated.scene_id);
  if (focused) showSingle(true);
  showToast(body.review_status === 'confirmed' ? '已保存复核记录，排布仍为候选' : '保存为草稿，请核对上方禁叠');
});

document.getElementById('btnRerunPipeline').addEventListener('click', async () => {
  if (!currentScene) return;
  showToast('正在刷新示例参考并复算…');
  const updated = await apiJson(`/api/scenes/${currentScene.scene_id}/rerun-pipeline`, { method: 'POST' });
  renderSceneUI(updated);
  buildWorkspace(updated);
  buildPointcloud3D(updated.pointcloud_preview);
  buildItems3D(updated);
  showToast('参考已刷新，保留原物品与库存记录');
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
    : '已清空远程节点地址';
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
    $('borrowerInput').value = '';
    showToast('台账已更新，空间方案已同步重算');
  });
});

document.getElementById('btnUndo').addEventListener('click', async () => {
  if (!currentScene) return;
  try {
    const res = await apiJson(`/api/scenes/${currentScene.scene_id}/ledger/undo?expected_revision=${currentScene.revision}`, { method: 'POST' });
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
            <div class="rule-title">${esc(r.target_label)} · ${ruleTypeText(r)} <span class="status-cell ${srcCls}">[${srcText}]</span></div>
            <div class="rule-sub">原文：「${esc(r.raw_text)}」</div>
            ${r.conflict_note ? `<div class="rule-conflict">冲突提示：${esc(r.conflict_note)}</div>` : ''}
          </div>
          <div class="rule-actions">
            ${confirmed || r.conflict_note || !r.target_item_id ? '' : `<button type="button" class="text-action-btn" data-confirm-rule="${r.rule_id}">确认生效</button>`}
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

// 点击定位仅填写编辑器草稿；仍需保存，防止把浏览相机的拖动当成搬移。
let pressed;
function stopPicking() {
  picking = false;
  $('placeByClick').textContent = '在图上校正位置';
  canvas.style.cursor = '';
  updateSelection();
}
$('placeByClick').onclick = () => {
  if (picking) { stopPicking(); return; }
  document.querySelector('[data-view-mode="before"]').click();
  picking = true;
  canvas.style.cursor = 'crosshair';
  $('placeByClick').textContent = '取消校正';
  setCameraPreset('top');
  updateSelection();
  if (window.innerWidth <= 980) window.scrollTo({top: 0, behavior: 'instant'});
  showToast('在图上点选新中心，承托面取自编辑器');
};
function rayAt(e) {
  const rect = canvas.getBoundingClientRect();
  pointer.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
  pointer.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
  raycaster.setFromCamera(pointer, camera);
  return rect;
}
function hitId() {
  return raycaster.intersectObjects([...itemMeshMap.values()].filter(m => m.visible
    && (!localKeys || localKeys.includes(m.userData.itemId))), false)[0]?.object.userData.itemId;
}
canvas.addEventListener('pointerdown', e => {
  pressed = [e.clientX, e.clientY];
  $('itemHover').hidden = true;
});
canvas.addEventListener('pointerleave', () => { $('itemHover').hidden = true; });
canvas.addEventListener('pointermove', e => {
  const hover = $('itemHover');
  if (e.buttons || e.pointerType === 'touch' || focused || picking || !currentScene) {hover.hidden = true; return;}
  const rect = rayAt(e);
  const key = hitId();
  const it = currentScene.items.find(i => i.item_id === key);
  canvas.style.cursor = it ? 'pointer' : 'grab';
  hover.hidden = !it;
  if (!it) return;
  const a = currentScene.plan?.audit, guide = a?.guide?.[key];
  hover.textContent = [it.attributes.name.value, guide?.group, a?.fixed?.[key] || (guide && '建议：' + guide.to),
    {eligible:'可承托', pending:'承重待核实', forbidden:'上方不可叠'}[a?.support?.[key]?.status]].filter(Boolean).join(' · ');
  hover.style.left = Math.max(5, Math.min(e.clientX - rect.left + 14, rect.width - hover.offsetWidth - 6)) + 'px';
  hover.style.top = Math.max(5, e.clientY - rect.top - hover.offsetHeight - 12) + 'px';
});
canvas.addEventListener('click', e => {
  if (focused || !pressed || Math.hypot(e.clientX - pressed[0], e.clientY - pressed[1]) > 4) return;
  rayAt(e);
  if (picking) {
    const slot = parentSlot($('editParent').value);
    const base = currentScene.items.find(i => i.item_id === slot.key)?.geometry;
    const height = currentScene.plan.audit.support[slot.key]?.shelves?.[slot.level]?.height_mm ?? base?.dims_mm[2];
    const y = base ? (base.center_before_mm[2] - base.dims_mm[2] / 2 + height) / 1000 : 0;
    const plane = new THREE.Plane(new THREE.Vector3(0,1,0), -y);
    const point = raycaster.ray.intersectPlane(plane, new THREE.Vector3());
    if (!point) return;
    const [x, depth] = [Math.round(point.x * 1000), Math.round(-point.z * 1000)];
    if (x < 0 || x > currentScene.space.width_mm || depth < 0 || depth > currentScene.space.depth_mm) {
      showToast('请点在地面工作范围内'); return;
    }
    $('editX').value = x; $('editY').value = depth;
    stopPicking();
    $('editX').scrollIntoView({block: 'center'});
    showToast(`已填入中心 (${x}, ${depth})，保存后生效`);
    return;
  }
  const id = hitId();
  if (id) {
    selectItem(id);
    document.querySelector('.tab-btn[data-tab="draft"]').click();
  }
});

// Resize & smooth animation loop
function resizeRenderer() {
  const shell = canvas.parentElement;
  const w = Math.max(shell.clientWidth, 1);
  const h = Math.max(shell.clientHeight, 300);
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}

new ResizeObserver(() => {
  resizeRenderer();
  if (currentScene) setCameraPreset(cameraMode);
}).observe(canvas.parentElement);
resizeRenderer();

function animate() {
  requestAnimationFrame(animate);
  for (const [id, tgt] of animTargetMap.entries()) {
    const mesh = itemMeshMap.get(id);
    if (!mesh) continue;
    mesh.position.lerp(tgt.pos, 0.14);
    mesh.rotation.y += (tgt.angle - mesh.rotation.y) * 0.16;
  }
  controls.update();
  if (cabinetGroup.visible && currentScene?.cabinet) {
    const cutaway = camera.position.y > currentScene.cabinet.compartments.at(-1).shelf_z_top / 1000;
    for (const part of cabinetGroup.children) if (part.userData.lid) part.visible = !cutaway;
  }
  renderer.render(threeScene, camera);
}

animate();
init().catch((err) => {
  console.error(err);
  showToast(`初始化失败: ${err.message}`);
});
