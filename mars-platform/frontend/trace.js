// 只传掩码，不传原图、路径或 EXIF。正视图横向向右，右视图横向向柜内。
const N = 256;
const $ = id => document.getElementById(id);
const blank = () => new Uint8Array(N * N);
const plane = () => ({ bits: blank(), image: null, history: [], tolerance: 54 });

function largestIsland(bits) {
  const labels = new Uint32Array(bits.length);
  const queue = new Int32Array(bits.length);
  let next = 0, largest = 0, best = 0;
  for (let i = 0; i < bits.length; i++) {
    if (!bits[i] || labels[i]) continue;
    labels[i] = ++next;
    queue[0] = i;
    let end = 1;
    for (let j = 0; j < end; j++) {
      const k = queue[j], x = k % N;
      for (const adjacent of [k - N, k + N, x > 0 ? k - 1 : -1, x < N - 1 ? k + 1 : -1]) {
        if (!bits[adjacent] || labels[adjacent]) continue;
        labels[adjacent] = next;
        queue[end++] = adjacent;
      }
    }
    if (end > largest) { largest = end; best = next; }
  }
  return bits.map((v, i) => v && labels[i] === best ? 1 : 0);
}

function extract(image, tolerance) {
  const { pixels, x, y, w, h } = image;
  const rgb = [[], [], []];
  for (const u of [x, x + w - 5]) for (const v of [y, y + h - 5]) {
    for (let i = 0; i < 5; i++) for (let j = 0; j < 5; j++) {
      const k = ((v + j) * N + u + i) * 4;
      if (pixels[k + 3] < 128) continue;
      rgb.forEach((list, c) => list.push(pixels[k + c]));
    }
  }
  const bg = rgb.map(list => list.sort((a, b) => a - b)[Math.floor(list.length / 2)]);
  const mask = blank();
  for (let i = 0; i < mask.length; i++) {
    const k = i * 4;
    if (pixels[k + 3] < 128) continue;
    const delta2 = (pixels[k] - bg[0]) ** 2 + (pixels[k + 1] - bg[1]) ** 2 + (pixels[k + 2] - bg[2]) ** 2;
    mask[i] = rgb[0].length < 20 || delta2 > tolerance * tolerance ? 1 : 0;
  }
  return largestIsland(mask);
}

function pack(bits) {
  if (!bits.some(Boolean)) throw new Error('请先为每个要求的视角画出物品轮廓。');
  const bytes = new Uint8Array(N * N / 8);
  bits.forEach((on, i) => { if (on) bytes[i >> 3] |= 1 << (7 - i % 8); });
  return btoa(String.fromCharCode(...bytes));
}

export function createTracer(dirty) {
  const canvas = $('maskCanvas');
  const ctx = canvas.getContext('2d');
  const paint = document.createElement('canvas');
  paint.width = paint.height = N;
  const pen = paint.getContext('2d', {willReadFrequently: true});
  let views, side, gesture, brush, photoToken = 0;
  const view = () => views[side];
  const method = () => $('outlineMethod').value;
  const remember = () => {
    const v = view();
    v.history.push({bits: v.bits.slice(), image: v.image, tolerance: v.tolerance});
    if (v.history.length > 14) v.history.shift();
  };
  function render() {
    const v = view(), buf = ctx.createImageData(N, N);
    if (v.image) buf.data.set(v.image.pixels);
    for (let i = 0; i < v.bits.length; i++) {
      if (!v.bits[i]) continue;
      const k = i * 4;
      const edge = !v.bits[i - 1] || !v.bits[i + 1] || !v.bits[i - N] || !v.bits[i + N];
      const alpha = v.image && !edge ? 0.58 : 1;
      [edge ? 10 : 32, edge ? 82 : 138, edge ? 104 : 154].forEach((c, j) => {
        buf.data[k + j] = buf.data[k + j] * (1 - alpha) + c * alpha;
      });
      buf.data[k + 3] = 255;
    }
    ctx.putImageData(buf, 0, 0);
    if (gesture && brush === 'outline') {
      ctx.strokeStyle = '#e67938';
      ctx.lineWidth = 2;
      ctx.beginPath();
      for (const [x, y] of gesture.path) ctx.lineTo(x, y);
      ctx.stroke();
    }
    $('traceGuide').hidden = Boolean(gesture || v.image || v.bits.some(Boolean));
    $('traceGuide').textContent = '拖动画出完整外轮廓，或在下方选择' + (side === 'front' ? '正面' : '右侧') + '照片';
    $('maskUndo').disabled = !v.history.length;
    $('thresholdWrap').hidden = !v.image;
    $('traceThreshold').value = v.tolerance;
    $('brushSettings').hidden = brush === 'outline';
    $('maskHelp').textContent = (side === 'side' ? '从右侧拍，画面左侧为柜门，右侧为柜内。' :
      method() === 'dual' ? '正面、右侧各画一次，同一高度对齐。' :
      method() === 'revolve' ? '请画出完整的左右对称瓶身，不含把手。' : '正面轮廓按深度拉伸，可擦出通孔。') +
      ' 青色为保留区域。只提交二值剪影，不上传底图。';
    for (const el of document.querySelectorAll('[data-plane]')) {
      el.hidden = el.dataset.plane === 'side' && method() !== 'dual';
      el.classList.toggle('is-active', el.dataset.plane === side);
      el.setAttribute('aria-pressed', String(el.dataset.plane === side));
    }
    for (const el of document.querySelectorAll('[data-brush]')) {
      el.classList.toggle('is-active', el.dataset.brush === brush);
      el.setAttribute('aria-pressed', String(el.dataset.brush === brush));
    }
  }
  function reset() {
    dimensions();
    views = {front: plane(), side: plane()};
    side = 'front';
    brush = 'outline';
    gesture = null;
    photoToken++;
    $('tracePhoto').value = '';
    render();
  }
  function dimensions() {
    const flat = $('newMode').value === 'outline' && $('outlinePlacement').value === 'broad_face_down';
    $('sizeLegend').textContent = flat ? '按正面图量取 (mm) · 放平后以厚度为高度' : '手量外包络 · 包含把手、喷头等突出件 (mm)';
    $('newWLabel').textContent = flat ? '图中宽度' : '宽 X';
    $('newDLabel').textContent = flat ? '实际厚度' : '深 Y';
    $('newHLabel').textContent = flat ? '图中长度' : '高 Z';
  }
  $('outlinePlacement').onchange = () => { dimensions(); dirty(); };
  $('newMode').addEventListener('change', dimensions);
  $('outlineMethod').onchange = () => {
    $('outlinePlacement').value = method() === 'revolve' ? 'as_drawn' : 'broad_face_down';
    dimensions();
    side = 'front'; photoToken++; $('tracePhoto').value = '';
    render(); dirty();
  };
  for (const el of document.querySelectorAll('[data-plane]')) {
    el.onclick = () => { photoToken++; side = el.dataset.plane; $('tracePhoto').value = ''; render(); };
  }
  for (const el of document.querySelectorAll('[data-brush]')) {
    el.onclick = () => { brush = el.dataset.brush; render(); };
  }
  const point = e => {
    const bounds = canvas.getBoundingClientRect();
    return [Math.max(0, Math.min(255, (e.clientX - bounds.left) * N / bounds.width)),
            Math.max(0, Math.min(255, (e.clientY - bounds.top) * N / bounds.height))];
  };
  function stroke() {
    pen.clearRect(0, 0, N, N);
    pen.lineWidth = Number($('brushSize').value);
    pen.lineCap = pen.lineJoin = 'round';
    pen.beginPath();
    const points = gesture.path;
    if (brush === 'outline') {
      for (const [x, y] of points) pen.lineTo(x, y);
      pen.closePath();
      pen.fill();
    } else {
      const [x, y] = points.at(-1);
      pen.moveTo(...(points.at(-2) || [x + 0.01, y]));
      pen.lineTo(x, y);
      pen.stroke();
    }
    const pixels = pen.getImageData(0, 0, N, N).data;
    const bits = view().bits;
    for (let i = 0; i < bits.length; i++) {
      if (pixels[i * 4 + 3] > 127) bits[i] = brush === 'erase' ? 0 : 1;
    }
  }
  canvas.onpointerdown = e => {
    if (gesture || e.button !== 0) return;
    photoToken++;
    remember();
    canvas.setPointerCapture(e.pointerId);
    gesture = {id: e.pointerId, path: [point(e)]};
    if (brush !== 'outline') stroke();
    render(); dirty();
  };
  canvas.onpointermove = e => {
    if (e.pointerId !== gesture?.id) return;
    gesture.path.push(point(e));
    if (brush !== 'outline') stroke();
    render();
  };
  canvas.onpointerup = e => {
    if (e.pointerId !== gesture?.id) return;
    if (brush === 'outline' && gesture.path.length > 2) stroke();
    gesture = null;
    render(); dirty();
  };
  canvas.onpointercancel = () => { gesture = null; render(); };
  $('maskUndo').onclick = () => {
    photoToken++;
    const v = view();
    if (v.history.length) Object.assign(v, v.history.pop());
    render(); dirty();
  };
  $('maskClear').onclick = () => {
    photoToken++; remember();
    view().bits = blank(); view().image = null;
    $('tracePhoto').value = ''; render(); dirty();
  };
  $('tracePhoto').onchange = async () => {
    const file = $('tracePhoto').files[0];
    if (!file) return;
    const token = ++photoToken;
    dirty();
    try {
      if (file.size > 18 * 1024 * 1024 || !/^image\/(png|jpeg|webp)$/.test(file.type)) {
        throw new Error('请选择 18 MB 内的 JPG、PNG 或 WebP 照片。');
      }
      const img = await createImageBitmap(file);
      if (token !== photoToken) { img.close(); return; }
      const scale = (N - 16) / Math.max(img.width, img.height);
      const w = Math.round(scale * img.width), h = Math.round(scale * img.height);
      if (Math.min(w, h) < 16) { img.close(); throw new Error('图片比例过窄，请裁切后重试。'); }
      const x = Math.floor((N - w) / 2), y = Math.floor((N - h) / 2);
      pen.clearRect(0, 0, N, N);
      pen.drawImage(img, x, y, w, h);
      img.close();
      remember();
      const v = view();
      v.image = {x, y, w, h, pixels: pen.getImageData(0, 0, N, N).data};
      v.bits = extract(v.image, v.tolerance);
      render(); dirty();
    } catch (error) {
      if (token === photoToken) $('catalogError').textContent = error.message || '图片读取失败';
    }
  };
  $('traceThreshold').onpointerdown = remember;
  $('traceThreshold').oninput = () => {
    const v = view();
    v.tolerance = Number($('traceThreshold').value);
    if (v.image) v.bits = extract(v.image, v.tolerance);
    render(); dirty();
  };
  $('exampleMask').onclick = () => {
    $('outlineMethod').value = 'revolve'; $('outlinePlacement').value = 'as_drawn';
    dimensions(); side = 'front'; photoToken++;
    remember();
    const v = view();
    v.image = null;
    $('tracePhoto').value = '';
    v.bits = blank().map((_, i) => {
      const x = i % N - 127.5, t = (233 - Math.floor(i / N)) / 215;
      const radius = 24 + 50 * Math.exp(-(((t - 0.31) / 0.29) ** 2)) + (t > 0.96 ? 6 : 0);
      return t >= 0 && t <= 1 && Math.abs(x) < radius ? 1 : 0;
    });
    if (!$('catalogName').value) $('catalogName').value = '束颈花瓶（剪影示例）';
    $('newW').value = $('newD').value = 105;
    $('newH').value = 160;
    render(); dirty();
  };
  return {
    reset,
    value: () => ({method: method(), placement: $('outlinePlacement').value, front: pack(views.front.bits),
                  ...(method() === 'dual' ? {side: pack(views.side.bits)} : {})}),
  };
}
