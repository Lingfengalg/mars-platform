import * as THREE from 'three';

export const profiles = {
  desk: '书桌', rack: '三层开放架', workbench: '工作台', chair: '靠背椅', stool: '圆凳', laptop: '合盖电脑', lamp: '台灯',
  drawers: '抽屉矮柜', archive: '档案盒', spanner: '两用扳手',
  suitcase: '旅行箱', crate: '闭合硬箱', cart: '两层推车',
  mug: '带柄陶瓷杯', sprayer: '按压瓶', dryer: '吹风机', strip: '插排',
  lidded_bin: '翻盖盒', book: '硬面书册', bottle: '收肩瓶', can: '拉环罐',
  pouch: '软包', sphere: '球体', cylinder: '圆柱', case: '圆角盒',
};

export function profileOf(item) {
  return item.geometry.profile || ({ '圆柱': 'cylinder', '球状': 'sphere', '扁平': 'book' }[item.attributes.shape.value] ?? 'case');
}

export function modelOf(item, library) {
  return item.geometry.surface || library[profileOf(item)];
}

// 画规划实际使用的棱柱，不重算矩形，不堵死桌下。
function polygonShell(envelope, dims) {
  const lines = [];
  const pt = ([x, y], h) => [x / 1000, h / 1000, -y / 1000];
  for (const part of envelope?.parts || []) {
    part.xy.forEach((a, index) => {
      const b = part.xy[(index + 1) % part.xy.length];
      lines.push(...pt(a, part.z0), ...pt(b, part.z0), ...pt(a, part.z1), ...pt(b, part.z1),
        ...pt(a, part.z0), ...pt(a, part.z1));
    });
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute(lines, 3));
  const dash = Math.max(...dims) / 36000;
  const boundary = new THREE.LineSegments(geo, new THREE.LineDashedMaterial({
    color: 0x0a475e, dashSize: dash, gapSize: dash * .5, transparent: true,
    opacity: .76, depthWrite: false, depthTest: false,
  }));
  boundary.computeLineDistances();
  boundary.renderOrder = 10;
  boundary.visible = false;
  return boundary;
}

export function topPatch(info, height) {
  if (!info?.polygon_mm?.length) return null;
  const points = info.polygon_mm.map(([x, y]) => new THREE.Vector3(x / 1000, height / 2000 + .0006, -y / 1000));
  const geom = new THREE.BufferGeometry().setFromPoints(points);
  geom.setIndex(points.slice(2).flatMap((_, i) => [0, i + 1, i + 2]));
  const mesh = new THREE.Mesh(geom, new THREE.MeshBasicMaterial({
    color: info.status === 'eligible' ? 0x12ab7e : 0xef9d32, transparent: true, opacity: .55,
    side: THREE.DoubleSide, depthWrite: false,
  }));
  mesh.visible = false;
  return mesh;
}

export function makeObject(item, library, wire, envelope, info) {
  const g = item.geometry;
  const model = modelOf(item, library);
  const [sx, sy, sz] = g.surface ? [1, 1, 1] : g.dims_mm.map(x => x / 100);
  const positions = new Float32Array(model.vertices_mm.length * 3);
  model.vertices_mm.forEach(([x, y, z], i) => positions.set([x * sx / 1000, (g.rack_z_mm?.[i] ?? z * sz) / 1000, -y * sy / 1000], i * 3));
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.BufferAttribute(positions, 3));
  geo.setIndex(model.triangles.flat());
  geo.computeVertexNormals();

  const base = new THREE.Color(g.color_hex);
  const colors = {
    body: base, rim: base.clone().lerp(new THREE.Color(0xffffff), 0.35),
    wood: 0xd6aa77, fabric: base, screen: 0x233745, light: 0xf8f3e6, dark: 0x2c3a46, metal: 0xb8c5ca, switch: 0xff774c, rubber: 0x16202b,
  };
  let offset = 0;
  const mats = model.sections.map(({material, faces}, index) => {
    geo.addGroup(offset, faces * 3, index);
    offset += faces * 3;
    return new THREE.MeshStandardMaterial({
      flatShading: item.role === 'furniture' || ['book', 'crate', 'case', 'laptop', 'strip', 'rack', 'spanner', 'archive'].includes(g.profile),
      color: colors[material], roughness: material === 'metal' ? 0.28 : 0.54,
      metalness: material === 'metal' ? 0.36 : 0.035, wireframe: wire, side: THREE.DoubleSide,
    });
  });
  const mesh = new THREE.Mesh(geo, mats);
  mesh.castShadow = true;
  mesh.receiveShadow = true;
  mesh.userData.itemId = item.item_id;
  const boundary = polygonShell(envelope || model.envelope, g.dims_mm);
  mesh.add(boundary);
  const surfaces = new THREE.Group();
  const top = topPatch(info, g.dims_mm[2]);
  if (top) { top.visible = true; surfaces.add(top); }
  for (const tier of Object.values(info?.shelves || {})) {
    const patch = topPatch(tier, tier.height_mm*2 - g.dims_mm[2]);
    if (patch) { patch.visible = true; surfaces.add(patch); }
  }
  if (surfaces.children.length) {
    surfaces.visible = false;
    mesh.add(surfaces);
    mesh.userData.top = surfaces;
  }
  if (model.preview_mm?.length) {
    const raw = new THREE.BufferGeometry();
    const coords = new Float32Array(model.preview_mm.length * 3);
    model.preview_mm.forEach(([x, y, z], i) => coords.set([x / 1000, z / 1000, -y / 1000], i * 3));
    raw.setAttribute('position', new THREE.BufferAttribute(coords, 3));
    const points = new THREE.Points(raw, new THREE.PointsMaterial({
      color: 0x075068, size: 2.4, sizeAttenuation: false, transparent: true, depthTest: false,
    }));
    points.renderOrder = 8;
    points.visible = false;
    mesh.userData.samples = points;
    mesh.add(points);
  }
  mesh.userData.envelope = boundary;
  return mesh;
}

export function updateHighlight(mesh, selected, showEnvelope, surfaceMode = 'mesh') {
  const samples = mesh.userData.samples;
  if (samples) {
    samples.visible = surfaceMode !== 'mesh';
    samples.material.color.setHex(surfaceMode === 'both' ? 0xffe4a3 : 0x075068);
    samples.material.opacity = surfaceMode === 'both' ? 0.66 : 0.92;
  }
  mesh.userData.envelope.visible = showEnvelope;
  mesh.userData.envelope.material.opacity = selected ? 0.98 : 0.44;
  for (const material of mesh.material) {
    material.visible = !samples || surfaceMode !== 'samples';
    material.emissive.setHex(selected ? 0x06161b : 0);
  }
}

export function sourceLabel(item) {
  switch (item.geometry.surface?.source) {
    case 'synthetic_point_surface': return '合成点集提面';
    case 'asset': return '文件网格';
    case 'silhouette':
      return {dual: '双视图外壳', extrude: '正面拉伸', revolve: '剪影回转'}[item.geometry.surface.outline.method];
    case 'point_surface': return '导入点集提面';
    default: return '参数示意';
  }
}
