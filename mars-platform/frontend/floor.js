import * as THREE from 'three';

const palette = new Map([
  ['学习办公', '#247c79'], ['工具维修', '#476c9e'], ['清洁护理', '#578149'],
  ['饮水餐具', '#31758d'], ['行李储物', '#9f673c'], ['待分类', '#6f7788'],
]);

export function groupColor(tag) {
  if (palette.has(tag)) return palette.get(tag);
  const i = Array.from(tag || ' ').reduce((sum, ch) => sum + ch.codePointAt(0), 0);
  return [...palette.values()][i % palette.size];
}

function floorMap(space, zones, showZones, access) {
  const w = space.width_mm, d = space.depth_mm, span = Math.max(w, d);
  const canvas = document.createElement('canvas');
  const density = 2048 / span;
  canvas.width = Math.ceil(w * density);
  canvas.height = Math.ceil(d * density);
  const c = canvas.getContext('2d');
  c.scale(canvas.width / w, canvas.height / d);
  c.fillStyle = '#f4f3ef';
  c.fillRect(0, 0, w, d);
  const step = span > 12000 ? 1000 : span > 1500 ? 250 : 100;
  const pen = span / 1700;
  c.lineWidth = pen;
  for (let i = 0; i <= span; i += step) {
    c.strokeStyle = i % (step * 4) ? '#e5e5e2' : '#d8dcda';
    c.beginPath();
    c.moveTo(i, 0); c.lineTo(i, d);
    c.moveTo(0, d - i); c.lineTo(w, d - i);
    c.stroke();
  }
  const label = span / 48;
  if (showZones) for (const z of zones) {
    const [x, y, dx, dy] = z.rect_mm, u = d - y - dy;
    const lane = z.kind === 'keep_clear';
    const color = lane ? '#96734c' : groupColor(z.groups[0] || z.name);
    c.save();
    c.fillStyle = color;
    c.globalAlpha = lane ? .10 : .085;
    c.fillRect(x, u, dx, dy);
    c.lineWidth = 2.7 * pen;
    c.strokeStyle = color;
    c.globalAlpha = .58;
    c.setLineDash(lane ? [16 * pen, 10 * pen] : [8 * pen, 6 * pen]);
    c.strokeRect(x, u, dx, dy);
    c.setLineDash([]);
    c.beginPath(); c.rect(x, u, dx, dy); c.clip();
    if (lane) {
      c.globalAlpha = .09;
      for (let i = -dy; i < dx; i += span / 36) {
        c.beginPath(); c.moveTo(x + i, u); c.lineTo(x + i + dy, u + dy); c.stroke();
      }
      c.globalAlpha = .64;
      c.lineWidth = pen * 4;
      const cx = x + dx / 2, cy = u + dy / 2;
      for (const dir of [1, -1]) {
        c.beginPath();
        if (dy > dx) {
          c.moveTo(cx - label * .58, cy + dir * label);
          c.lineTo(cx, cy + dir * label * 1.58);
          c.lineTo(cx + label * .58, cy + dir * label);
        } else {
          c.moveTo(cx + dir * label, cy - label * .58);
          c.lineTo(cx + dir * label * 1.58, cy);
          c.lineTo(cx + dir * label, cy + label * .58);
        }
        c.stroke();
      }
    }
    c.globalAlpha = .94;
    c.textAlign = lane ? 'center' : 'left';
    c.font = `bold ${label}px "Microsoft YaHei", sans-serif`;
    c.fillText(z.name, lane ? x + dx / 2 : x + label * .65, u + dy - label * .62, Math.max(0, dx - label));
    c.restore();
  }
  if (showZones) for (const points of Object.values(access || {})) {
    c.save();
    c.beginPath();
    for (const [x,y] of points) c.lineTo(x, d-y);
    c.closePath();
    c.strokeStyle = '#426e73';
    c.globalAlpha = .36;
    c.setLineDash([8*pen, 5*pen]);
    c.lineWidth = 2.2 * pen;
    c.stroke(); c.clip();
    c.setLineDash([]);
    c.globalAlpha = .17;
    for (let x = -d; x < w; x += span/90) {
      c.beginPath(); c.moveTo(x, 0); c.lineTo(x+d, d); c.stroke();
    }
    c.restore();
  }
  c.lineWidth = 4 * pen;
  c.strokeStyle = '#b0bdbc';
  c.strokeRect(0, 0, w, d);
  const map = new THREE.CanvasTexture(canvas);
  map.colorSpace = THREE.SRGBColorSpace;
  map.anisotropy = 8;
  return map;
}

export function buildFloor(group, sc, light, showZones) {
  const w = sc.space.width_mm / 1000, d = sc.space.depth_mm / 1000;
  const zones = [...sc.space.zones, ...(sc.plan?.audit?.suggested_zones || [])];
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(w, d), new THREE.MeshStandardMaterial({
    map: floorMap(sc.space, zones, showZones, sc.plan?.audit?.floor_pads), roughness: .94, color: 0xeeeeee, side: THREE.DoubleSide,
  }));
  floor.rotation.x = -Math.PI / 2;
  floor.position.set(w / 2, -.00012, -d / 2);
  floor.receiveShadow = true;
  group.add(floor);
  const scale = Math.max(w, d);
  const lip = scale * .009;
  const trim = new THREE.Mesh(new THREE.BoxGeometry(w, lip, d), new THREE.MeshStandardMaterial({color: 0xc4cece}));
  trim.position.set(w / 2, -lip / 2 - .001, -d / 2);
  group.add(trim);
  const range = scale * .78;
  light.position.set(-.12 * w, scale * 1.5, d * .26);
  light.target.position.set(w / 2, 0, -d / 2);
  Object.assign(light.shadow.camera, {left: -range, right: range, top: range, bottom: -range,
    near: .03, far: scale * 4});
  light.shadow.camera.updateProjectionMatrix();
}
