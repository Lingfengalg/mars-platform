import * as THREE from 'three';

export const restReason = {
  ANCHORED_OBSTACLE: '固定结构，仅检查占位与避让，不作为支座',
  EDGE_STANDING: '窄边竖放，改为宽面贴板或另行核实支架',
  POSE_CONFLICT: '姿势不符合直立要求',
  ROLLING: '存在滚动风险，需固定座或挡边',
  TIPPING: '估算中心落在支撑区域之外',
  FLOATING_MESH: '模型未贴合层板，请核对高度',
  NO_SUPPORT_PATCH: '仅有点或线接触，请选择稳定的底面',
  OBSERVED_BASE_UNKNOWN: '观测薄壳不代表实际底面，需复核',
  ASSET_MASS_UNKNOWN: '需核对实物底面和内部载荷',
  CENTER_UNKNOWN: '无法估计几何中心',
  SLIM_MARGIN: '估算中心接近支撑边缘',
};

const $ = id => document.getElementById(id);
export function showRest(check) {
  const show = check?.hull_mm?.length > 0;
  $('contactCard').hidden = !show;
  $('btnContact').hidden = !show || !check.centroid_mm || check.hull_mm.length < 3;
  if (!show) return;
  $('contactCard').dataset.status = check.status;
  $('poseName').textContent = {upright: '直立', flat: '宽面平放', side: '侧躺', unknown: '原始姿态'}[check.pose];
  $('poseCheck').textContent = restReason[check.reason] ||
    `均质估算：中心投影距支撑边缘 ${Number(check.margin_mm).toFixed(1)} mm`;
}

// 只着色离底面不超过落板容差的三角形部分；桌腿之间、扳手握柄下和孔洞不涂满。
// 接触凸包标的是均质重心投影的参考边界，不是实物占位，也不等于真实接触面积。
function nearBase(geometry, bottom, tolerance) {
  const attribute = geometry.getAttribute('position');
  const index = geometry.getIndex().array;
  const ceiling = bottom + tolerance;
  const faces = [];
  const vertex = i => [attribute.getX(i), attribute.getY(i), attribute.getZ(i)];
  for (let n = 0; n < index.length; n += 3) {
    if (Math.min(attribute.getY(index[n]), attribute.getY(index[n+1]), attribute.getY(index[n+2])) > ceiling) continue;
    const tri = [vertex(index[n]), vertex(index[n+1]), vertex(index[n+2])];
    const clipped = [];
    for (let i = 0; i < 3; i++) {
      const a = tri[i], b = tri[(i + 1) % 3];
      if (a[1] <= ceiling) clipped.push([a[0], bottom, a[2]]);
      if ((a[1] <= ceiling) !== (b[1] <= ceiling)) {
        const t = (ceiling - a[1]) / (b[1] - a[1]);
        clipped.push([a[0] + (b[0]-a[0])*t, bottom, a[2] + (b[2]-a[2])*t]);
      }
    }
    for (let i = 2; i < clipped.length; i++) faces.push(...clipped[0], ...clipped[i-1], ...clipped[i]);
  }
  const patch = new THREE.BufferGeometry();
  patch.setAttribute('position', new THREE.Float32BufferAttribute(faces, 3));
  return patch;
}

export function contactDiagram(check, geometry) {
  if (!check?.centroid_mm || check.hull_mm.length < 3) return null;
  const group = new THREE.Group();
  const color = check.status === 'UNSTABLE' ? 0xe04622 : 0xe8a326;
  const base = check.bottom_mm / 1000;
  const points = check.hull_mm.map(([x, y]) => new THREE.Vector3(x / 1000, base, -y / 1000));
  const common = {depthTest: false, depthWrite: false, transparent: true};
  const poly = nearBase(geometry, base, (check.tolerance_mm || .2) / 1000);
  const patch = new THREE.Mesh(poly, new THREE.MeshBasicMaterial({...common, color, opacity:.65, side:THREE.DoubleSide}));
  const dash = Math.max(...points.map(p => p.length())) / 24;
  const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints([...points, points[0]]),
    new THREE.LineDashedMaterial({...common, color:0xad6718, dashSize:dash, gapSize:dash*.65}));
  line.computeLineDistances();
  const [x, y] = check.centroid_mm;
  const location = new THREE.Vector3(x / 1000, check.bottom_mm / 1000, -y / 1000);
  const dot = size => new THREE.Points(new THREE.BufferGeometry().setFromPoints([location]),
    new THREE.PointsMaterial({...common, color: size > 9 ? 0xffffff : 0x103649, size, sizeAttenuation: false}));
  group.add(patch, line, dot(13), dot(8));
  group.children.forEach((c, i) => { c.renderOrder = 20 + i; });
  group.visible = false;
  return group;
}
