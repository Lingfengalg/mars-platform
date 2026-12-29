import { positionPicker } from './footprint.js';
import { parentChoices, parentSlot, shelfFields, shelfLimits, rackMeasures, reachField, levelGroups } from './room-ui.js';
import { createTracer } from './trace.js';
import { modelPreview } from './preview.js';
import { profiles, modelOf, sourceLabel } from './models.js';

const el = id => document.getElementById(id);
const value = id => el(id).value.trim();
const mm = id => Number(value(id));
const triple = prefix => ['W', 'D', 'H'].map(axis => mm(prefix + axis));

function fields(id, visible) {
  el(id).disabled = el(id).hidden = !visible;
}

function syncMode() {
  reachField('new');
  const scan = value('newMode') === 'scan';
  fields('scanFields', scan);
  const mode = value('newMode');
  fields('manualFields', mode === 'profile');
  fields('outlineFields', mode === 'outline');
  fields('assetFields', mode === 'asset');
  fields('positionFields', !scan);
  fields('sizeFields', !scan && mode !== 'asset');
  const json = /\.json$/i.test(el('cloudFile').files[0]?.name || '');
  el('xyzMeta').hidden = json;
  el('captureId').disabled = el('captureScale').disabled = json;
}

async function scanFile(room) {
  const file = el('cloudFile').files[0];
  if (!file || file.size > 20 * 1024 * 1024) throw new Error('请选择 20 MB 以内的点集文件。');
  const text = await file.text();
  if (/\.json$/i.test(file.name)) {
    try { return JSON.parse(text); } catch { throw new Error('点集 JSON 格式无效。'); }
  }
  const lines = text.trim().split(/\r?\n/).filter(s => s.trim() && !s.trim().startsWith('#'));
  if (lines.length < 120 || lines.length > 150000) throw new Error('单件需 120 至 150000 个 XYZ 点。');
  const points = lines.map((line, i) => {
    const tokens = line.trim().split(/[\s,]+/);
    const xyz = tokens.map(Number);
    if (tokens.length !== 3 || tokens.some(x => !x) || !xyz.every(Number.isFinite)) {
      throw new Error(`第 ${i + 1} 个数据行不是三个有限数。`);
    }
    return xyz;
  });
  return { capture_id: value('captureId'), coordinate_frame: room ? 'floor_xyz' : 'cabinet_l25',
    scale_mm_per_unit: mm('captureScale'), units: 'mm', points };
}


async function meshFile() {
  const file = el('modelFile').files[0];
  if (!file || file.size > 8 * 1024 * 1024 || !/\.(obj|stl)$/i.test(file.name)) {
    throw new Error('请选择 8 MB 内的三角化 STL 或 OBJ。');
  }
  const data = new Uint8Array(await file.arrayBuffer());
  const parts = [];
  for (let i = 0; i < data.length; i += 16384) {
    parts.push(String.fromCharCode(...data.subarray(i, i + 16384)));
  }
  return {
    format: file.name.split('.').pop().toLowerCase(), units: value('assetUnit'),
    up_axis: value('assetUp'), placement: value('assetPlacement'), data_base64: btoa(parts.join('')),
  };
}

export function setupCatalog(getScene, request, onSaved, library) {
  const dialog = el('catalogDialog');
  const form = el('catalogForm');
  const preview = modelPreview(el('previewCanvas'), library);
  const tracer = createTracer(markChanged);
  const generate = el('generatePreview'), save = el('catalogSubmit');
  let cabinet = false, pending = false, change = 0, verifiedBody;
  for (const id of ['newProfile', 'editProfile']) {
    for (const [key, name] of Object.entries(profiles)) el(id).add(new Option(name, key));
  }
  function markChanged() {
    change++;
    verifiedBody = null;
    preview.clear();
    el('previewMeta').textContent = '';
    el('catalogError').textContent = '';
    el('previewHint').hidden = false;
    el('previewHint').textContent = ({
      scan: '选择已对齐的单件点集后提面', asset: '选择模型并确认单位与向上轴',
      outline: '描出轮廓并填写实际尺寸', profile: '选择造型并填写实际尺寸',
    })[value('newMode')];
    save.disabled = !cabinet || pending;
    generate.textContent = '生成预览';
  }
  function busy(active) {
    el('closeCatalog').disabled = generate.disabled = pending = active;
    save.disabled = active || (!cabinet && !verifiedBody);
    save.setAttribute('aria-busy', String(active));
    if (!cabinet) generate.textContent = active ? '正在处理…' : verifiedBody ? '重新生成' : '生成预览';
  }
  function profileTip() {
    const key = value('newProfile');
    shelfFields('new', getScene()?.space ? key : '');
    reachField('new');
    const can = ['drawers', 'archive', 'desk', 'rack', 'workbench', 'stool', 'cart', 'crate', 'case', 'book', 'cylinder'].includes(key);
    el('newTopCheck').hidden = !can;
    if (!can) el('newVerified').checked = false;
    el('profileTip').textContent = ({
      drawers: '按抽屉闭合时含把手的尺寸登记。正面预留实际拉出距离，不假定内部有空位。',
      spanner: '按宽面平放的总长、最大头宽、厚度填写。两端着地，柄部减薄，禁止竖立和叠放。',
      sprayer: '量泵头完全弹起时的高度。取出使用，不预留按压行程，顶部不可叠。',
      dryer: '按吹风机侧躺时的外形量宽、深、高，不以电线支撑。',
      desk: '量整桌的宽、深、高。桌腿和桌板分开占位，不会把桌下封死。',
      workbench: '台面留出工作区。仅在单独核对下层板后才会建议放入下层。',
      rack: '整架原位不动。中、下层分别复核载荷与前方取放空间；内层不再二次叠放。',
      cart: '请核实脚轮已锁止。顶板可放东西，下层和轮组分开占位。',
    })[key] || (can ? '有平顶并不代表能承重。需填写载荷上限，核对承托并确认草稿。' : '请按自然落地姿势量取，包括突出部件。');
  }
  const drawPosition = positionPicker(getScene, markChanged);
  function suggestPosition() {
    const sc = getScene();
    if (!sc?.space || cabinet) return;
    const base = sc.items.find(it => it.item_id === parentSlot(value('newComp')).key);
    const loc = base?.geometry.center_before_mm || [sc.space.width_mm / 2, sc.space.depth_mm / 2];
    el('newLeft').value = loc[0];
    el('newFront').value = loc[1];
    el('newYaw').value = base?.geometry.yaw_deg || 0;
    drawPosition();
  }
  el('newComp').onchange = suggestPosition;
  el('newRole').onchange = () => reachField('new');
  el('newProfile').onchange = () => {
    el('newLower').value = el('newMiddle').value = '';
    el('newVerified').checked = false;
    profileTip();
  };
  function open(creatingCabinet) {
    cabinet = creatingCabinet;
    form.reset();
    const scene = getScene();
    if (!cabinet && !scene) return;
    dialog.classList.toggle('is-model', !cabinet);
    el('modelPreview').hidden = cabinet;
    el('catalogTitle').textContent = cabinet ? '新建单格柜' : '添加物品';
    el('nameLabel').textContent = cabinet ? '柜格名称' : '物品名称';
    save.textContent = cabinet ? '创建柜格' : '添加为待审草稿';
    fields('cabinetFields', cabinet);
    fields('objectFields', !cabinet);
    fields('openFields', !cabinet && !!scene?.space);
    el('newCompLabel').textContent = scene?.space ? '当前承托面' : '所属柜格';
    fields('mapFields', !cabinet && !!scene?.space);
    el('posXLabel').textContent = scene?.space ? '中心 X (mm)' : '左侧距离';
    el('posYLabel').textContent = scene?.space ? '中心 Y (mm)' : '前侧距离';
    el('positionHint').textContent = scene?.space ? '原位 · 地面坐标' : '原位 · 物品底面贴合层板 (mm)';
    el('newComp').replaceChildren(...(scene?.space ? parentChoices(scene) :
      (scene?.cabinet?.compartments ?? []).map(c => new Option(c.label, c.comp_id))));
    el('newMode').value = scene?.space ? 'profile' : 'outline';
    profileTip();
    syncMode();
    suggestPosition();
    tracer.reset();
    markChanged();
    dialog.showModal();
    dialog.scrollTop = 0;
    el('catalogName').focus();
  }
  el('newMode').onchange = () => { syncMode(); markChanged(); drawPosition(); };
  el('cloudFile').onchange = () => { syncMode(); markChanged(); };
  el('modelFile').onchange = markChanged;
  form.oninput = e => {
    if (['newLeft','newFront','newYaw','newW','newD','newH','outlinePlacement'].includes(e.target.id)) drawPosition();
    if (!['brushSize', 'traceThreshold', 'tracePhoto'].includes(e.target.id)) markChanged();
  };
  el('btnNewCabinet').onclick = () => { el('spaceDialog').close(); open(true); };
  el('btnNewObject').onclick = () => open(false);
  el('closeCatalog').onclick = () => dialog.close();
  dialog.onclose = () => {
    change++;
    preview.clear();
    verifiedBody = null;
    tracer.reset();
    form.reset();
  };
  async function draft() {
    const slot = parentSlot(value('newComp'));
    const body = {name: value('catalogName'), comp_id: slot.key, support_level:slot.level, color_hex: value('newColor')};
    if (!body.name) throw new Error('请输入物品名称。');
    const mode = value('newMode');
    const room = !!getScene().space;
    if (room && value('newRole')) body.role = value('newRole');
    if (room && value('newGroup')) body.group = value('newGroup');
    if (value('newMass')) body.weight_g = mm('newMass');
    if (value('newLoad')) body.max_load_g = mm('newLoad');
    if (mode === 'profile' && el('newVerified').checked) body.support_verified = true;
    if (room && !el('newReach').disabled && value('newReach')) body.front_clearance_mm = mm('newReach');
    if (room && mode === 'profile') {
      body.shelf_limits_g = shelfLimits('new');
      body.rack_mm = rackMeasures('new');
      if (!el('newLevels').disabled) body.level_groups = levelGroups('new');
      if (!el('newLevels').disabled && el('newReserveTop').checked) body.reserve_top = true;
    }
    if (mode === 'scan') body.scan = await scanFile(room);
    else {
      if (room) {
        body.center_xy_mm = [mm('newLeft'), mm('newFront')];
        body.yaw_deg = mm('newYaw');
      } else body.left_front_mm = [mm('newLeft'), mm('newFront')];
      if (mode === 'asset') body.asset = await meshFile();
      else {
        body.dims_mm = triple('new');
        if (mode === 'profile') body.profile = value('newProfile');
        else body.outline = tracer.value();
      }
    }
    return body;
  }
  generate.onclick = async () => {
    if (pending || cabinet || !form.reportValidity()) return;
    markChanged();
    const token = change;
    const scene = getScene();
    busy(true);
    try {
      const body = await draft();
      if (token !== change) return;
      const item = await request(`/api/scenes/${scene.scene_id}/model-preview`, {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
      });
      if (token !== change || scene !== getScene()) return;
      const geo = item.geometry, m = modelOf(item, library);
      preview.show(item);
      el('previewHint').hidden = true;
      el('previewMeta').textContent =
        `${sourceLabel(item)} · ${m.triangles.length.toLocaleString()} 面\n${geo.dims_mm.map(x => +x.toFixed(2)).join(' × ')} mm\n${m.notes[0]}`;
      verifiedBody = body;
      if (window.innerWidth < 700) el('modelPreview').scrollIntoView({block: 'nearest'});
    } catch (err) {
      if (token === change) {
        el('catalogError').textContent = err.message;
        el('catalogError').scrollIntoView({block: 'nearest'});
      }
    } finally {
      busy(false);
    }
  };
  form.addEventListener('submit', async e => {
    e.preventDefault();
    if (pending) return;
    if (!cabinet && !verifiedBody) { generate.click(); return; }
    el('catalogError').textContent = '';
    busy(true);
    try {
      const scene = getScene();
      const url = cabinet ? '/api/scenes' : `/api/scenes/${scene.scene_id}/items`;
      const body = cabinet ? {title: value('catalogName'), inner_mm: triple('cab'), board_mm: mm('cabBoard')} : verifiedBody;
      const saved = await request(url, {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(body)});
      dialog.close();
      await onSaved(saved, cabinet);
    } catch (err) {
      if (!dialog.open) throw err;
      el('catalogError').textContent = err.message;
      el('catalogError').scrollIntoView({block: 'nearest'});
    } finally {
      busy(false);
    }
  });
  dialog.oncancel = e => { if (pending) e.preventDefault(); };
}
