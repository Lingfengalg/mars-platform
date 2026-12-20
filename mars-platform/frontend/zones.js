import { groupColor } from './floor.js';

const $ = id => document.getElementById(id);
export function setupZones(getScene, request, onSaved) {
  const modal = $('spaceDialog'), form = $('spaceForm'), rows = $('zoneRows');
  let create, counter = 0, pending = false;
  const zoneValue = row => {
    const [kind, name, groups, ...rect] = row.querySelectorAll('select,input');
    return {zone_id: row.dataset.id, name: name.value.trim(), kind: kind.value,
      groups: kind.value === 'keep_clear' ? [] : groups.value.split(/[,，、]/).map(s => s.trim()).filter(Boolean),
      rect_mm: rect.map(field => Number(field.value))};
  };
  const spec = () => ({width_mm: Number($('spaceWidth').value), depth_mm: Number($('spaceDepth').value),
    zones: [...rows.children].map(zoneValue)});
  function paint() {
    const {width_mm: w, depth_mm: d, zones} = spec();
    const drawing = $('zoneMap'), ctx = drawing.getContext('2d');
    ctx.clearRect(0, 0, drawing.width, drawing.height);
    if (!(w > 0 && d > 0)) return;
    const scale = Math.min(934 / w, 320 / d);
    ctx.save();
    ctx.translate((drawing.width - w * scale) / 2, (drawing.height - d * scale) / 2);
    ctx.lineWidth = 2;
    ctx.strokeStyle = '#7e9099';
    ctx.strokeRect(0, 0, w * scale, d * scale);
    ctx.fillStyle = 'white'; ctx.fillRect(0, 0, w * scale, d * scale);
    ctx.font = 'bold 22px "Microsoft YaHei",sans-serif';
    ctx.textAlign = 'center';
    for (const z of zones) {
      let [x, y, a, b] = z.rect_mm;
      const color = x < 0 || y < 0 || x + a > w + 1e-5 || y + b > d + 1e-5 ? '#b42318' :
        z.kind === 'keep_clear' ? '#a16a32' : groupColor(z.groups[0] || z.name);
      y = d - y - b;
      ctx.fillStyle = color + '20';
      ctx.fillRect(x * scale, y * scale, a * scale, b * scale);
      ctx.strokeStyle = color;
      ctx.strokeRect(x * scale, y * scale, a * scale, b * scale);
      ctx.fillStyle = color;
      ctx.fillText(z.name, (x + a / 2) * scale, (y + b / 2) * scale + 6, Math.max(0, a * scale - 10));
    }
    ctx.restore();
  }
  function add(z) {
    const row = document.createElement('fieldset');
    row.className = 'zone-row';
    row.dataset.id = z.zone_id;
    row.innerHTML = `<div class="zone-head">
      <label>类型<select class="text-input"><option value="landing">用途区</option><option value="keep_clear">留空区</option></select></label>
      <label>名称<input class="text-input" maxlength="36" required></label>
      <label>用途 · 逗号分隔<input class="text-input" list="groupNames" placeholder="不限"></label>
      <button type="button" class="text-link" aria-label="移除此区域">移除</button></div>
      <div class="rect-fields">${['左侧 X','前侧 Y','宽','深'].map((t,i)=>`<label>${t}<input type="number" class="text-input" min="${i < 2 ? 0 : .01}" step="any" max="50000" required></label>`).join('')}</div>`;
    const [kind, name, tags, ...box] = row.querySelectorAll('select,input');
    kind.value = z.kind; name.value = z.name; tags.value = z.groups.join('，');
    kind.onchange = () => { tags.disabled = kind.value === 'keep_clear'; paint(); };
    tags.disabled = kind.value === 'keep_clear';
    box.forEach((b, i) => {b.value = z.rect_mm[i];});
    row.querySelector('button').onclick = () => {row.remove(); paint();};
    rows.append(row);
    return row;
  }

  function open(creating) {
    create = creating;
    const sc = getScene();
    const space = creating ? {width_mm: 4300, depth_mm: 3300, zones: []} : sc.space;
    form.reset(); rows.replaceChildren();
    $('spaceHeading').textContent = creating ? '新建开放空间' : '地面范围与分区';
    $('spaceName').disabled = $('spaceNameField').hidden = !creating;
    $('btnNewCabinet').hidden = !creating;
    $('autoZones').hidden = creating;
    $('zoneError').textContent = '';
    $('saveSpace').textContent = creating ? '创建空间' : '保存分区并重排';
    $('spaceWidth').value = space.width_mm; $('spaceDepth').value = space.depth_mm;
    for (const z of space.zones) add(z);
    modal.showModal();
    modal.scrollTop = 0;
    paint();
  }
  $('newSpace').onclick = () => open(true);
  $('editSpace').onclick = () => open(false);
  $('closeSpace').onclick = () => modal.close();
  $('addZone').onclick = () => {
    const {width_mm, depth_mm} = spec();
    const row = add({zone_id: `z_${Date.now()}_${++counter}`, name: '', groups: [], kind:'landing',
      rect_mm: [0, 0, Math.floor(width_mm / 2), Math.floor(depth_mm / 2)]});
    paint();
    row.querySelector('input').focus();
    row.scrollIntoView({block:'nearest'});
  };
  $('autoZones').onclick = () => {
    for (const row of [...rows.children]) if (zoneValue(row).kind === 'landing') row.remove();
    paint();
  };
  form.oninput = paint;
  form.onsubmit = async e => {
    e.preventDefault();
    if (pending) return;
    $('saveSpace').disabled = $('closeSpace').disabled = pending = true;
    const sc = getScene(), space = spec();
    try {
      const saved = await request(create ? '/api/spaces' : `/api/scenes/${sc.scene_id}/space`, {
        method:create ? 'POST' : 'PUT', headers:{'Content-Type':'application/json'},
        body: JSON.stringify(create ? {title:$('spaceName').value.trim(), space} : space),
      });
      modal.close();
      await onSaved(saved, create);
    } catch (err) {
      if (!modal.open) throw err;
      $('zoneError').textContent = err.message;
      $('zoneError').scrollIntoView({block:'nearest'});
    } finally { $('saveSpace').disabled = $('closeSpace').disabled = pending = false; }
  };
  modal.oncancel = e => { if (pending) e.preventDefault(); };
}
