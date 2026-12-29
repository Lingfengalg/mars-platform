// 录入时的地面俯视图：只选择当前所在中心，不移动任何既有记录。
const $ = id => document.getElementById(id);
const number = id => Number($(id).value);
const angle = a => a * Math.PI / 180;

export function positionPicker(getScene, onChanged) {
  const canvas = $('positionMap');
  const c = canvas.getContext('2d');
  const width = canvas.width, height = canvas.height;
  let project;

  function render() {
    const sc = getScene();
    const floor = sc?.space;
    if (!floor || $('positionFields').disabled || $('objectFields').disabled) return;
    const w = floor.width_mm, d = floor.depth_mm;
    const scale = Math.min((width - 32) / w, (height - 32) / d);
    const x0 = (width - w * scale) / 2, y0 = (height + d * scale) / 2;
    project = {x0, y0, scale, w, d};
    c.setTransform(1, 0, 0, 1, 0, 0);
    c.clearRect(0, 0, width, height);
    c.setTransform(scale, 0, 0, -scale, x0, y0);
    c.lineWidth = 2 / scale;
    c.strokeStyle = '#879fa7';
    c.fillStyle = '#f9f9f5';
    c.fillRect(0, 0, w, d);
    c.strokeRect(0, 0, w, d);
    c.save();
    c.beginPath(); c.rect(0, 0, w, d); c.clip();
    c.fillStyle = 'rgba(187,136,62,.18)';
    for (const z of floor.zones) if (z.kind === 'keep_clear') c.fillRect(...z.rect_mm);
    const items = sc.items.filter(it => it.inventory_status === 'stored')
      .sort((a,b) => a.geometry.center_before_mm[2] - b.geometry.center_before_mm[2]);
    for (const it of items) {
      const g = it.geometry;
      const [x, y] = g.center_before_mm;
      const active = it.item_id === $('newComp').value.split(':')[0];
      c.save();
      c.translate(x, y); c.rotate(angle(g.yaw_deg));
      c.fillStyle = active ? 'rgba(21,133,122,.32)' : it.role === 'furniture' ? '#c9d3d4' : g.color_hex + 'ad';
      c.strokeStyle = active ? '#087369' : '#768d96';
      c.lineWidth = (active ? 4 : 1.7) / scale;
      for (const part of sc.plan.audit.envelopes?.[it.item_id]?.parts || []) {
        c.beginPath();
        for (const [u,v] of part.xy) c.lineTo(u,v);
        c.closePath(); c.fill(); c.stroke();
      }
      c.restore();
    }
    c.restore();

    const x = number('newLeft'), y = number('newFront');
    c.translate(x, y); c.rotate(angle(number('newYaw')));
    const side = $('newMode').value === 'outline' && $('outlinePlacement').value === 'broad_face_down';
    const dx = number(side ? 'newH' : 'newW'), dy = number(side ? 'newW' : 'newD');
    c.strokeStyle = '#b83b1e';
    c.lineWidth = 4 / scale;
    if (dx && dy && $('newMode').value !== 'asset') {
      c.fillStyle = 'rgba(243,109,65,.20)';
      c.fillRect(-dx/2, -dy/2, dx, dy);
      c.setLineDash([9 / scale, 5 / scale]);
      c.strokeRect(-dx/2, -dy/2, dx, dy);
      c.setLineDash([]);
    }
    c.scale(1 / scale, 1 / scale);
    c.lineWidth = 3;
    c.beginPath();
    c.moveTo(-15, 0); c.lineTo(15, 0); c.moveTo(0, 15); c.lineTo(0, -18);
    c.lineTo(-5, -10); c.moveTo(0, -18); c.lineTo(5, -10); c.stroke();
  }

  canvas.addEventListener('click', e => {
    if (!project || !getScene()?.space) return;
    const {x0, y0, scale, w, d} = project;
    const r = canvas.getBoundingClientRect();
    const x = ((e.clientX - r.left) / r.width * width - x0) / scale;
    const y = (y0 - (e.clientY - r.top) / r.height * height) / scale;
    if (x < 0 || y < 0 || x > w || y > d) return;
    $('newLeft').value = Math.round(x);
    $('newFront').value = Math.round(y);
    onChanged();
    render();
  });
  return render;
}
