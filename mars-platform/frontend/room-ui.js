import { groupColor } from './floor.js';

const $ = id => document.getElementById(id);
const name = it => it.attributes.name.value || it.item_id;
const labels = { eligible: '可承托', pending: '待核实', forbidden: '不可叠', inside: '仅用内层' };
const ability = info => info?.status !== 'eligible' && info?.usable_levels?.length ? 'inside' : info?.status;
const furnitureProfiles = ['desk','workbench','chair','stool','cart','rack','drawers'];
const grams = x => x >= 1000 ? `${+(x / 1000).toFixed(3)} kg` : `${x} g`;
const el = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = String(text);
  return node;
};
const btn = (cls, label, click) => {
  const button = el('button', cls, label);
  button.type = 'button';
  button.onclick = click;
  return button;
};

export function showSupport(sc, item, after) {
  const key = item.item_id, audit = sc.plan?.audit;
  const info = audit?.support?.[key];
  const env = audit?.envelopes?.[key];
  $('topInfo').hidden = !info;
  if (info) {
    const wrap = $('topInfo');
    const rating = ability(info);
    wrap.dataset.support = rating;
    const heading = el('strong', null, [audit.fixed?.[key], labels[rating]].filter(Boolean).join(' · '));
    const used = after ? info.used_g : info.before_g || 0;
    if (['eligible', 'inside'].includes(rating)) heading.textContent += ` · ${grams(used)} / ${grams(info.max_load_g)}`;
    const balance = after && audit.balance?.[key];
    const tail = balance && balance.margin_mm != null ?
      ` · ${balance.complete ? '合计' : '已知'}重心投影离底面边界约 ${+balance.margin_mm.toFixed(1)} mm` : '';
    wrap.replaceChildren(heading, el('span', null, info.reason + tail));
    for (const tier of Object.values(info.shelves || {})) {
      const figures = tier.status === 'eligible' ?
        `${grams(after ? tier.used_g : tier.before_g)} / ${grams(tier.max_load_g)}` : '未启用';
      wrap.append(el('span', 'tier-detail', `${tierLabel(tier)} · ${figures}`));
    }
  }
  $('shapeStats').hidden = !env;
  if (env) {
    const saved = Math.max(0, (1 - env.volume_mm3 / env.box_mm3) * 100);
    $('shapeStats').textContent = ['legacy_dimensions', 'guard'].includes(env.basis) ?
      '仅有外尺寸或未建模的突出物，暂按完整范围避让。' :
      `占位：${env.parts.length} 个多面体 · ${env.facets} 面 · 比外接盒少 ${+saved.toFixed(1)}% 体积`;
  }
}

export function tierLabel(tier) {
  return `${tier.name}${tier.group ? " · "+tier.group+" · " : ""}离地 ${Math.round(tier.height_mm)}、净高 ${Math.floor(tier.headroom_mm + .0001)} mm`;
}

export function reachField(prefix) {
  const profile = prefix === 'new' && $('newMode').value !== 'profile' ? '' : $(prefix+'Profile').value;
  const role = $(prefix+'Role').value;
  const input = $(prefix+'Reach');
  input.closest('label').hidden = input.disabled =
    role === 'obstacle' || !(role === 'furniture' || furnitureProfiles.includes(profile));
}

export function rackMeasures(prefix) {
  if ($(prefix+'BoardFields').disabled) return null;
  const values = ['LowZ','MidZ','Thick'].map(key => $(prefix+key).value);
  if (!values.some(Boolean)) return null;
  const [lower_mm, middle_mm, board_mm] = values.map(Number);
  return {lower_mm, middle_mm, board_mm};
}

export function levelGroups(prefix) {
  if ($(prefix+'Levels').disabled) return {};
  const uses = {};
  for (const level of ['Lower','Middle','Top']) {
    const field = $(prefix+level+'Group');
    if (!field.disabled && field.value.trim()) uses[level.toLowerCase()] = field.value.trim();
  }
  return uses;
}

export function shelfFields(prefix, profile, data, rack, groups={}) {
  const allow = ['rack','workbench','cart'].includes(profile);
  const measured = profile === 'rack';
  const fields = $(prefix+'BoardFields');
  $(prefix+'Levels').hidden = $(prefix+'Levels').disabled = !allow;
  $(prefix+'Middle').closest('label').hidden = $(prefix+'Middle').disabled = !measured;
  for (const level of ['Lower','Middle','Top']) {
    const field = $(prefix+level+'Group');
    field.value = groups[level.toLowerCase()] ?? '';
    field.closest('label').hidden = field.disabled = level === 'Middle' && !measured;
  }
  $(prefix+'Uses').open = !!Object.keys(groups).length;
  if (prefix === 'edit') $('internalOK').hidden = !allow;
  else $('newReserveTop').checked = false;
  fields.disabled = fields.hidden = !measured;
  const message = $(prefix+'Heights');
  const height = $(prefix+'H');
  const inputs = ['LowZ','MidZ','Thick'].map(key => $(prefix+key));
  const values = [rack?.lower_mm, rack?.middle_mm, rack?.board_mm];
  const check = () => {
    const m = rackMeasures(prefix);
    for (const input of inputs) { input.required = !!m; input.setCustomValidity(''); }
    if (!allow) return;
    if (!m) {
      message.textContent = (data && !rack ? Object.values(data).map(tierLabel).join('；')+'。' : '') +
        '使用模板层高，须与实物一致。各层合计不得超过整件总承重。';
      return;
    }
    const low = m.middle_mm - m.lower_mm - m.board_mm;
    const mid = Number(height.value) - m.middle_mm - m.board_mm;
    if (!inputs.every(i => i.value) || !height.value) {
      message.textContent = '请填齐架子总高、下层面高、中层面高和板厚。';
    } else if (low < 1 || mid < 1 || m.lower_mm < m.board_mm || m.board_mm >= Number(height.value)*.2) {
      message.textContent = '请检查板面高和板厚，层板不能重叠或超出总高。';
      inputs[0].setCustomValidity(message.textContent);
    } else {
      message.textContent = `按填值 · 下层净高 ${+low.toFixed(2)} mm，中层净高 ${+mid.toFixed(2)} mm。各层合计受总承重限制。`;
    }
  };
  const changed = () => {
    check();
    $(prefix === 'new' ? 'newVerified' : 'verifyTop').checked = false;
  };
  inputs.forEach((input,i) => { input.value = values[i] ?? ''; input.oninput = changed; });
  height.oninput = changed;
  for (const suffix of ['W', 'D', 'Load', 'Lower', 'Middle']) {
    $(prefix+suffix).oninput = () => { $(prefix === 'new' ? 'newVerified' : 'verifyTop').checked = false; };
  }
  check();
}

export function shelfLimits(prefix) {
  const result = {};
  if ($(prefix+'Levels').disabled) return result;
  for (const level of ['Lower','Middle']) {
    const field = $(prefix+level);
    if (!field.disabled && field.value) result[level.toLowerCase()] = Number(field.value);
  }
  return result;
}

export function parentSlot(value) {
  const [key, level='top'] = value.split(':');
  return {key, level};
}

export function parentChoices(sc, key) {
  const skip = new Set([key]);
  for (let size = -1; size !== skip.size;) {
    size = skip.size;
    for (const it of sc.items) if (skip.has(it.geometry.comp_id_before)) skip.add(it.item_id);
  }
  const targets = sc.items.filter(it => !skip.has(it.item_id) && it.inventory_status === 'stored');
  const support = sc.plan?.audit?.support;
  const rank = it => support?.[it.item_id]?.usable_levels?.length ? 0 : 1;
  return [new Option('地面', 'floor'), ...targets.sort((a, b) => rank(a) - rank(b))
    .flatMap(it => {
      const cap = support?.[it.item_id];
      return [new Option(`${name(it)}${cap?.shelves ? ' · 顶面' : ''} · ${labels[cap?.status] || '待核实'}`, it.item_id),
        ...Object.entries(cap?.shelves || {}).map(([level, tier]) =>
          new Option(`${name(it)} · ${tier.name} · ${labels[tier.status]}`, it.item_id+':'+level))];
    })];
}

function isFurniture() {
  return $('editRole').value === 'furniture' || furnitureProfiles.includes($('editProfile').value);
}

export function mobility() {
  reachField('edit');
  const furniture = isFurniture();
  const structural = ['desk','workbench','rack','drawers'].includes($('editProfile').value) || $('editWeight').dataset.structural === 'yes';
  const light = furniture && !structural && $('editWeight').value === 'light';
  $('editWeight').disabled = structural;
  if (structural) $('editWeight').value = 'heavy';
  const obstacle = $('editRole').value === 'obstacle';
  $('allowFurnitureRow').hidden = !light || obstacle;
  $('allowFurniture').disabled = !light || obstacle;
  if (!light) $('allowFurniture').checked = false;
  $('furnitureNote').hidden = !furniture && !obstacle;
  $('furnitureNote').textContent = obstacle ? '固定障碍在规划中只用于避让。' :
    (light ? '家具默认原位保留。仅勾选上项才允许挪动。' : '重型或未确认轻便的家具不参与搬移，已核实的台面仍可放东西。');
  $('editImmobile').closest('label').hidden = furniture || obstacle;
  if (furniture || obstacle) $('editImmobile').checked = obstacle || !$('allowFurniture').checked;
}

export function fillRoomEditor(sc, it) {
  const g = it.geometry;
  $('editLoad').value = it.max_load_g ?? '';
  $('editMiddle').value = it.shelf_limits_g?.middle ?? '';
  $('editLower').value = it.shelf_limits_g?.lower ?? '';
  $('editH').value = g.dims_mm[2];
  $('editReach').value = g.front_clearance_mm || '';
  shelfFields('edit', sc.space ? g.profile : '', sc.plan?.audit?.support?.[it.item_id]?.shelves, g.rack_mm, it.level_groups);
  $('editMass').value = it.weight_g ?? '';
  $('verifyTop').checked = g.support_verified;
  $('openEdit').disabled = $('openEdit').hidden = !sc.space;
  $('editRole').value = it.role || 'object';
  $('editWeight').dataset.structural = sc.plan?.audit?.structural?.includes(it.item_id) ? 'yes' : 'no';
  $('allowFurniture').checked = !!it.allow_furniture_move;
  if (!sc.space) return;
  $('editGroup').value = it.group || '';
  $('editGroup').placeholder = sc.plan?.audit?.guide?.[it.item_id]?.group || '自动归类';
  $('editParent').replaceChildren(...parentChoices(sc, it.item_id));
  $('editParent').value = g.comp_id_before + (g.support_level && g.support_level !== 'top' ? ':'+g.support_level : '');
  $('editX').value = g.center_before_mm[0];
  $('editY').value = g.center_before_mm[1];
  $('editYaw').value = g.yaw_deg;
  for (const id of ['editParent', 'editX', 'editY', 'editYaw', 'placeByClick']) {
    $(id).disabled = it.inventory_status !== 'stored';
  }
}

export function roomRequest(sc, key) {
  const g = sc.items.find(it => it.item_id === key).geometry;
  const data = { weight_g: $('editMass').value === '' ? null : Number($('editMass').value),
    max_load_g: $('editLoad').value === '' ? null : Number($('editLoad').value),
    support_verified: $('verifyTop').checked && (!$('editNoStack').checked || !$('editLevels').disabled) };
  if (isFurniture()) data.allow_furniture_move = !$('allowFurniture').disabled && $('allowFurniture').checked;
  if (sc.space) {
    data.role = $('editRole').value;
    data.shelf_limits_g = shelfLimits('edit');
    if (!$('editLevels').disabled) data.level_groups = levelGroups('edit');
    data.rack_mm = rackMeasures('edit');
    data.front_clearance_mm = $('editReach').disabled ? 0 : Number($('editReach').value);
    const slot = parentSlot($('editParent').value);
    data.group = $('editGroup').value.trim() || null;
    const xy = [Number($('editX').value), Number($('editY').value)];
    if (!$('editParent').disabled && (xy.some((v, i) => v !== g.center_before_mm[i]) ||
        slot.key !== g.comp_id_before || slot.level !== (g.support_level || 'top') || Number($('editYaw').value) !== g.yaw_deg)) {
      data.center_xy_mm = xy;
      data.support_id = slot.key;
      data.support_level = slot.level;
      data.yaw_deg = Number($('editYaw').value);
    }
  }
  return data;
}

export function roomPanel(actions) {
  let filter = 'groups', scene, after = false, expanded;
  const items = new Map();
  const nav = document.querySelectorAll('[data-filter]');
  function row(it, subtitle, info) {
    const key = it.item_id;
    const line = btn('thing-line', '', () => actions.select(key));
    line.title = '查看' + name(it);
    line.onmouseenter = () => actions.hover([key]);
    line.onmouseleave = () => actions.hover([]);
    const title = el('span', 'thing-text');
    title.append(el('strong', null, name(it)), el('span', null, subtitle));
    const mark = el('i', 'swatch');
    mark.style.background = it.geometry.color_hex;
    line.append(mark, title);
    if (info) line.append(el('span', 'ability ' + ability(info), labels[ability(info)]));
    line.append(el('span', 'go-arrow', '›'));
    return line;
  }

  function showRows() {
    const {plan} = scene;
    const a = plan.audit, dest = $('roomRows');
    dest.replaceChildren();
    const guide = a.guide || {};
    const entries = Object.entries(a.groups || {});
    if (!entries.length) {
      dest.append(el('p', 'muted-copy', '这里还没有物品。从一张桌子或一件散落的小物开始，下一件会沿用同一地面坐标。'),
        btn('secondary-btn', '添加第一件物品', () => $('btnNewObject').click()));
      return;
    }
    if (filter === 'groups') {
      for (const [tag, ids] of entries) {
        const block = el('div', 'use-group');
        const open = tag === expanded;
        const header = btn('group-heading', '', () => {
          expanded = open ? null : tag;
          actions.focus(open ? null : ids, tag);
          showRows();
        });
        header.setAttribute('aria-expanded', String(open));
        const title = el('span', 'group-heading-text');
        const main = el('strong', null, tag);
        main.append(el('small', null, `${ids.length} 件`));
        const subs = new Set(ids.map(id => guide[id].to));
        title.append(main, el('span', null, [...subs].join('、')));
        const icon = el('span', 'group-icon');
        icon.style.setProperty('--group', groupColor(tag));
        const num = [...entries].findIndex(([name]) => name === tag) + 1;
        icon.textContent = String(num).padStart(2, '0');
        header.append(icon, title, el('span', 'go-arrow', open ? '−' : '+'));
        header.onmouseenter = () => actions.hover(ids);
        header.onmouseleave = () => actions.hover([]);
        block.append(header);
        if (open) {
          for (const k of ids) {
            const entry = guide[k];
            const caption = a.retained?.includes(k) ? `${entry.from} · 无需搬动` : `${entry.from} → ${entry.to}`;
            const child = row(items.get(k), a.fixed?.[k] || caption, a.support[k]);
            child.title = entry.why;
            block.append(child);
          }
        }
        dest.append(block);
      }
      dest.append(el('p', 'muted-copy', '展开分组可在图中定位。用途按名称或造型建议，手动分组优先。'));
    } else if (filter === 'support') {
      dest.append(el('p', 'muted-copy', '绿色是已核实的承托面，橙色待复核。分层家具同时检查单层与整架总载荷；未知重量不上架。'));
      for (const status of ['eligible', 'inside', 'pending', 'forbidden']) {
        const group = Object.entries(a.support).filter(([, cap]) => ability(cap) === status);
        if (!group.length) continue;
        dest.append(el('h3', 'capacity-title ' + status, `${labels[status]} · ${group.length}`));
        for (const [k, cap] of group) {
          const used = after ? cap.used_g : cap.before_g;
          const sub = status === 'inside' ? `顶面留空 · ${grams(used)} / ${grams(cap.max_load_g)}` : status !== 'eligible' ? cap.reason :
            `${after ? '方案' : '当前'}载荷 ${grams(used)} / ${grams(cap.max_load_g)}`;
          dest.append(row(items.get(k), sub));
          if (cap.shelves) {
            const block = el('div','tier-info');
            block.append(btn('text-link', '正面查看各层 ›', () => actions.station(k, name(items.get(k)))));
            for (const tier of Object.values(cap.shelves)) {
              const figures = tier.status === 'eligible' ?
                `${grams(after ? tier.used_g : tier.before_g)} / ${grams(tier.max_load_g)}` : '未启用';
              block.append(el('span', null, `${tierLabel(tier)} · ${figures}`));
            }
            dest.append(block);
          }
        }
      }
    } else {
      if (a.retained?.length) {
        dest.append(el('p', 'retained-list', `原位合适，无需搬动：${a.retained.map(k => name(items.get(k))).join('、')}`));
      }
      const temporary = a.movement?.external?.length ? '有暂存位需现场另找' : '暂存点已标在空地';
      dest.append(el('p', 'muted-copy', `点步骤在图中回放。${plan.buffer_peak_count ? temporary + '，同时最多 ' + plan.buffer_peak_count + ' 件。' : ''}${a.scope}`));
      if (!plan.move_steps.length) {
        dest.append(el('p', 'muted-copy', plan.steps[0] || '当前没有需要搬移的物品。'));
      }
      for (const s of plan.move_steps) {
        const step = btn('move-line', '', () => actions.step(s.step_no));
        step.dataset.step = String(s.step_no);
        const copy = el('span', 'thing-text');
        copy.append(el('strong', null, `${s.item_name} · ${s.from_desc} → ${s.to_desc.split(' · ')[0]}`),
          el('span', null, s.to_desc.split(' · ').slice(1).join(' · ') || s.reason));
        step.append(el('span', 'step-no', String(s.step_no)), copy);
        dest.append(step);
      }
      if (plan.move_steps.length) {
        const record = btn('secondary-btn', '已整理完，记录新位置', () => $('layoutDialog').showModal());
        record.disabled = a.status !== 'PREVIEW' || !!a.review_ids.length || !after;
        if (record.disabled) dest.append(el('p', 'muted-copy', '查看整理方案并完成待核对项后，才能更新原位。'));
        dest.append(record);
      }
    }
  }

  function sync(sc, mode) {
    if (sc.scene_id !== scene?.scene_id) { filter = 'groups'; expanded = null; }
    scene = sc;
    after = mode === 'after';
    document.body.classList.toggle('is-open-space', !!sc.space);
    $('organizeTab').hidden = !sc.space;
    $('zonesWrap').hidden = !sc.space;
    document.querySelector('[data-view-mode="overlay"]').hidden = !!sc.space;
    document.querySelector('[data-view-mode="after"]').textContent = sc.space ? '整理后' : '候选排布';
    document.querySelector('[data-view-mode="before"]').textContent = sc.space ? '整理前' : '原位';
    $('backToCabinet').textContent = sc.space ? '← 返回全景' : '← 返回整柜';
    $('strategySelect').options[0].textContent = sc.space ? '综合均衡（按用途与承托分配）' : '综合均衡（重物下沉 + 高频靠前）';
    if (!sc.space) return;
    items.clear();
    for (const it of sc.items) items.set(it.item_id, it);
    const a = sc.plan.audit, stats = a.metrics;
    const groups = Object.keys(a.groups);
    if (!groups.includes(expanded)) expanded = null;
    $('groupNames').replaceChildren(...[...new Set([...groups, ...sc.space.zones.flatMap(z => z.groups),
      ...sc.items.flatMap(it => Object.values(it.level_groups || {})),
      '学习办公', '工具维修', '清洁护理', '饮水餐具', '行李储物'])].map(t => new Option(t, t)));
    const moved = new Set(sc.plan.move_steps.map(s => s.item_id)).size;
    $('roomTitle').textContent = after ? (moved ? `建议整理 ${moved} 件` : '散件整理方案') : '当前空间';
    const active = sc.items.filter(it => it.inventory_status === 'stored');
    const count = role => active.filter(it => it.role === role).length;
    $('roomMeta').textContent = [sc.input_kind === 'demo' ? '合成示例' : '地面记录',
      `${count('furniture')} 件家具`, `${count('object')} 件物品`, count('obstacle') ? `${count('obstacle')} 处障碍` : '',
      `${groups.length} 个分组`].filter(Boolean).join(' · ');
    const anchored = active.filter(it => it.role === 'furniture' && a.fixed?.[it.item_id]);
    $('anchorSummary').hidden = !anchored.length;
    $('anchorSummary').textContent = `原位保留 · ${anchored.map(name).join('、')}`;
    $('anchorSummary').title = '家具位置、朝向不变。斜线区保留给坐姿、抽屉拉出或开门。';
    if (a.fixed_joins?.length) $('anchorSummary').textContent += ` · 保留 ${a.fixed_joins.length} 对贴邻，间距仅约束新落位`;
    if (after && a.retained?.length) $('anchorSummary').textContent += ` · 另有 ${a.retained.length} 件无需搬动`;
    const cells = [['loose_small', '地面散件'], ['in_lane', '占用通道'], ['elevated', '上架或叠放']];
    $('roomStats').replaceChildren(...cells.map(([key, label]) => {
      const cell = el('div');
      const figures = el('div', 'room-numbers');
      figures.append(el('span', after ? '' : 'current', stats.before[key]), el('span', 'flow', '→'),
        el('span', after ? 'current' : 'proposed', stats.after[key]));
      cell.append(el('span', null, label), figures);
      return cell;
    }));
    const issues = [...a.failures, ...a.before_issues.filter(i => !i.clearable && i.code !== 'AISLE')];
    const release = a.before_issues.filter(i => i.code === 'CLEAR_TOP');
    const notice = $('roomNotice');
    notice.classList.toggle('has-error', !!issues.length);
    notice.textContent = issues.length ? `${issues[0].detail} · 共 ${issues.length} 项待处理` :
      a.review_ids.length ? `${a.review_ids.length} 件仍需核对原位、姿态或属性。` :
        release.length ? `先移走原顶面的 ${release.length} 件物品，家具仍留在原位。` :
        sc.input_kind === 'demo' ? '演示重量与承重为设定值。切换视图不会改写原位。' :
          a.suggested_zones.length ? '当前采用自动用途分区，可按实际情况编辑。' : '方案仅供预览，原位不变。';
    $('compareSpace').textContent = after ? '对照整理前' : '预览整理方案';
    $('compareSpace').disabled = !active.length;
    $('planMetrics').replaceChildren(...[...cells, ['grouped', '已归入同组区域']].map(([key, title]) => {
      const cell = el('div', 'metric-cell');
      cell.append(el('div', 'metric-label', title), el('div', 'metric-value', `${stats.before[key]} → ${stats.after[key]} 件`));
      return cell;
    }));
    for (const b of nav) b.setAttribute('aria-pressed', String(b.dataset.filter === filter));
    showRows();
  }

  for (const b of nav) b.onclick = () => {
    actions.stop();
    filter = b.dataset.filter;
    expanded = null;
    for (const n of nav) n.setAttribute('aria-pressed', String(b === n));
    actions.focus(null);
    showRows();
    actions.paint();
  };
  $('compareSpace').onclick = () => {
    document.querySelector(`[data-view-mode="${after ? 'before' : 'after'}"]`).click();
    if (window.innerWidth <= 980) window.scrollTo({top: 0, behavior: 'instant'});
  };
  $('openPlanner').onclick = () => document.querySelector('[data-tab="plan"]').click();
  $('cancelLayout').onclick = () => $('layoutDialog').close();
  $('recordLayout').onclick = async () => {
    $('layoutDialog').close();
    await actions.record();
  };
  $('editParent').onchange = () => {
    const base = items.get(parentSlot($('editParent').value).key);
    if (base) {
      $('editX').value = base.geometry.center_before_mm[0];
      $('editY').value = base.geometry.center_before_mm[1];
    }
  };
  for (const id of ['editRole','editWeight','editProfile','allowFurniture']) $(id).addEventListener('change', mobility);
  $('editProfile').addEventListener('change', () => {
    $('editLower').value = $('editMiddle').value = '';
    $('verifyTop').checked = false;
    shelfFields('edit', scene.space ? $('editProfile').value : '');
  });
  $('editNoStack').onchange = () => { if ($('editLevels').disabled && $('editNoStack').checked) $('verifyTop').checked = false; };
  $('verifyTop').onchange = () => {
    if ($('verifyTop').checked && ($('editLevels').disabled || $('editNoStack').indeterminate)) {
      $('editNoStack').checked = $('editNoStack').indeterminate = false;
    }
  };
  return {sync, showCaps: () => filter === 'support' && $('panel-organize').classList.contains('is-active')};
}
