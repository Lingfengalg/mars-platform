import { profiles } from './models.js';

const $ = id => document.getElementById(id);
const examples = [
  'A1,书桌,desk,1300,650,720,1600,1880,-8,地面,24000,15000,学习办公,重型家具',
  'A2,笔记,book,250,175,24,2000,1890,-8,A1,240,,学习办公,物品',
  'A3,台灯,lamp,240,206,410,260,380,25,地面,510,,学习办公,物品',
  'B1,按压瓶,sprayer,95,70,215,2600,230,15,地面,560,,清洁护理,物品',
  'C1,电脑,laptop,350,245,28,1350,1150,32,地面,1800,,学习办公,物品',
];

function previewMap(scene, rows) {
  const canvas = $('sheetMap'), c = canvas.getContext('2d');
  const w = scene.space.width_mm, d = scene.space.depth_mm;
  const scale = Math.min((canvas.width - 28)/w, (canvas.height - 28)/d);
  const ox = (canvas.width - scale*w)/2, oy = (canvas.height + scale*d)/2;
  c.setTransform(1,0,0,1,0,0); c.clearRect(0,0,canvas.width,canvas.height);
  c.setTransform(scale,0,0,-scale,ox,oy);
  c.fillStyle = '#fffef9'; c.fillRect(0,0,w,d);
  c.fillStyle = '#f6eaca';
  for (const z of scene.space.zones) if (z.kind === 'keep_clear') c.fillRect(...z.rect_mm);
  const existing = scene.items.filter(it => it.inventory_status === 'stored').map(it => ({
    center_mm: it.geometry.center_before_mm, yaw_deg: it.geometry.yaw_deg,
    parts: scene.plan.audit.envelopes?.[it.item_id]?.parts.map(p => p.xy) || [], color: '#c6ced0',
  }));
  const items = [...existing, ...rows].sort((a,b) => a.center_mm[2] - b.center_mm[2]);
  for (const obj of items) {
    const [x,y] = obj.center_mm;
    c.save();
    c.translate(x,y); c.rotate(obj.yaw_deg * Math.PI/180);
    c.fillStyle = obj.color; c.strokeStyle = obj.locked ? '#1c454c' : '#fff';
    c.lineWidth = 1.5/scale;
    for (const points of obj.parts) {
      c.beginPath();
      for (const [u,v] of points) c.lineTo(u,v);
      c.closePath(); c.fill(); c.stroke();
    }
    c.restore();
  }
  if (rows.length <= 32) {
    c.setTransform(1,0,0,1,0,0);
    c.font = 'bold 18px sans-serif'; c.lineWidth = 5;
    c.strokeStyle = '#ffffff'; c.fillStyle = '#164346'; c.textAlign = 'center';
    for (const obj of rows) {
      const [x,y] = obj.center_mm;
      const label = obj.ref.slice(0,8);
      c.strokeText(label, ox+x*scale, oy-y*scale+6);
      c.fillText(label, ox+x*scale, oy-y*scale+6);
    }
  }
}

export function setupSheet(getScene, request, onSaved) {
  const dialog = $('sheetDialog'), input = $('sheetText'), preview = $('previewSheet');
  const submit = $('submitSheet'), approved = $('sheetApproved'), error = $('sheetError');
  let source, headers, report, pending = false;
  const filename = $('sheetFile');
  function busy(flag) {
    pending = flag;
    for (const node of [input, preview, approved, $('sheetFileButton'), $('sheetTemplate'), $('closeSheet')]) node.disabled = flag;
    $('sheetExample').disabled = flag || !!input.value.trim();
    submit.disabled = flag || !report || !approved.checked;
    preview.textContent = flag ? '正在处理…' : '预览与检查';
  }
  function invalidate() {
    report = null;
    approved.checked = false;
    $('sheetResult').hidden = true;
    $('sheetRows').replaceChildren();
    error.textContent = '';
    busy(pending);
  }
  function fill(text) { input.value = text; invalidate(); }
  function showReport() {
    const rows = report.rows, fixed = rows.filter(row => row.locked).length;
    $('sheetCounts').textContent = `新增 ${rows.length} 件 · 锁定 ${fixed} 件 · 全场建议 ${report.moves} 步`;
    $('sheetIssues').textContent = report.issues.length ?
      `${report.issues[0]} · 共 ${report.issues.length} 项。可先记录现状，解决问题后再整理。` :
      '彩色为新增物品，灰色为已有物品。核对原位后整批录入，可在台账一次撤回。';
    $('sheetRows').replaceChildren(...rows.map(row => {
      const tr = document.createElement('tr');
      const load = row.support === 'eligible' ? row.max_load_g : row.usable_levels?.length ? row.max_load_g + '（仅内层）' : row.support === 'pending' ? '待核实' : '禁叠';
      for (const v of [`${row.ref} · ${row.name}`, row.group, row.from, row.to, `${row.weight_g ?? '未知'} / ${load}`]) {
        const td = document.createElement('td'); td.textContent = v; tr.append(td);
      }
      for (const [level, weight] of Object.entries(row.shelf_limits_g || {})) {
        tr.lastElementChild.append(document.createElement('br'), `${level === 'lower' ? '下层' : '中层'} ${weight} g`);
      }
      if (row.front_clearance_mm) tr.lastElementChild.append(document.createElement('br'), `正面留空 ${row.front_clearance_mm} mm`);
      if (row.rack_mm) {
        const {lower_mm, middle_mm, board_mm} = row.rack_mm;
        tr.lastElementChild.append(document.createElement('br'), `下 / 中 / 板厚 ${lower_mm} / ${middle_mm} / ${board_mm} mm`);
      }
      const tiers = {lower:'下层', middle:'中层', top:'顶面'};
      for (const [level, tag] of Object.entries(row.level_groups || {})) {
        tr.children[1].append(document.createElement('br'), `${tiers[level]}：${tag}`);
      }
      const xyz = row.center_mm.map(q => +q.toFixed(2)).join(', ');
      tr.title = `${profiles[row.profile]} · ${row.dims_mm.join(' × ')} mm · 中心 (${xyz}) · ${row.yaw_deg}°`;
      return tr;
    }));
    $('sheetResult').hidden = false;
    $('sheetHelp').open = false;
    previewMap(source, rows);
    $('sheetResult').scrollIntoView({block:'nearest'});
  }

  $('openSheet').onclick = async () => {
    source = getScene();
    if (!source.space) return;
    filename.value = '';
    fill('');
    $('sheetHelp').open = false;
    const {width_mm:w, depth_mm:d} = source.space;
    $('sheetContext').textContent = `${source.title} · ${w} × ${d} mm。可直接粘贴表格，支持 UTF-8 CSV 和制表符。`;
    $('sheetExample').hidden = !!source.items.length || w < 2800 || d < 2350;
    dialog.showModal(); dialog.scrollTop = 0;
    busy(true);
    try {
      const meta = await request('/api/space-sheet');
      headers = meta.columns;
      input.placeholder = `最多 ${meta.limit} 件，粘贴含单位的表头与数据\n${headers.join(',')}`;
      const existing = source.items.filter(it => it.inventory_status === 'stored' && source.plan.audit.support[it.item_id]?.usable_levels?.length);
      $('sheetKeys').textContent = [(meta.group_columns || headers).join(','), meta.profiles.map(k => `${profiles[k]}=${k}`).join(' · '),
        ...existing.map(it => `${it.attributes.name.value}：@${it.item_id}`)].join('\n');
    } catch (err) { error.textContent = err.message; }
    finally { busy(false); }
  };
  input.oninput = invalidate;
  approved.onchange = () => busy(pending);
  $('sheetExample').onclick = () => { if (headers && !input.value.trim()) fill([headers.join(','),...examples].join('\n')); };
  $('sheetTemplate').onclick = () => {
    if (!headers) return;
    const blob = new Blob(['\uFEFF', [headers.join(','),...examples].join('\r\n')], {type:'text/csv;charset=utf-8'});
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob); link.download = 'MARS-盘点模板-示例.csv'; link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 2000);
  };
  $('sheetFileButton').onclick = () => { filename.value = ''; filename.click(); };
  filename.onchange = async () => {
    const file = filename.files[0];
    if (!file) return;
    invalidate();
    busy(true);
    try {
      if (file.size > 480000) throw new Error('请使用 480 KB 以内的文本清单。');
      const value = new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer());
      if (value.length > 150000) throw new Error('清单过长，请分批导入。');
      fill(value);
    } catch (err) { error.textContent = err instanceof TypeError ? '请选择 UTF-8 编码的 CSV 或 TSV。' : err.message; }
    finally { busy(false); }
  };
  function send(path, payload) {
    return request(`/api/scenes/${source.scene_id}/${path}?expected_revision=${source.revision}`, {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload),
    });
  }
  preview.onclick = async () => {
    invalidate(); busy(true);
    try {
      if (!input.value.trim()) throw new Error('请先粘贴清单或选择文件。');
      report = await send('batch-preview', {text:input.value});
      showReport();
    } catch (err) { error.textContent = err.message; report = null; }
    finally { busy(false); }
  };
  submit.onclick = async () => {
    if (pending || !approved.checked || !report) return;
    busy(true);
    try {
      const count = report.rows.length;
      const saved = await send('batch', {text:input.value, preview_id:report.preview_id, confirmed:true});
      dialog.close();
      await onSaved(saved, count);
    } catch (err) { error.textContent = err.message; }
    finally { busy(false); }
  };
  $('closeSheet').onclick = () => dialog.close();
  dialog.oncancel = e => { if (pending) e.preventDefault(); };
  dialog.onclose = () => { fill(''); filename.value = ''; $('sheetKeys').textContent = ''; source = null; };
}
