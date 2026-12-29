import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { makeObject, updateHighlight } from './models.js';

// 单个复用的预览上下文。没有后台动画循环；只有拖动或替换网格时才渲染。
export function modelPreview(canvas, library) {
  let renderer, camera, scene, controls, model;
  function draw() {
    if (!model || !canvas.clientWidth || !canvas.clientHeight) return;
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (w !== rendererSize.x || h !== rendererSize.y) {
      renderer.setSize(w, h, false);
      rendererSize.set(w, h);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
    }
    renderer.render(scene, camera);
  }
  const rendererSize = new THREE.Vector2();
  function init() {
    renderer = new THREE.WebGLRenderer({canvas, antialias: true, alpha: true});
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    scene = new THREE.Scene();
    camera = new THREE.PerspectiveCamera(36, 1, 0.0001, 200);
    controls = new OrbitControls(camera, canvas);
    controls.enablePan = false;
    controls.addEventListener('change', draw);
    const light = new THREE.DirectionalLight(0xfff7ed, 2.4);
    light.position.set(-2, 3, 2);
    const rim = new THREE.DirectionalLight(0xd9f1ff, 1.1);
    rim.position.set(1, 2, -2);
    scene.add(new THREE.HemisphereLight(0xffffff, 0xe0edfa, 1.7), light, rim);
    new ResizeObserver(draw).observe(canvas);
  }
  function clear() {
    if (!model) return;
    scene.remove(model);
    model.traverse(part => {
      part.geometry?.dispose();
      for (const mat of [].concat(part.material || [])) mat.dispose();
    });
    model = null;
    renderer.clear();
  }
  function show(item) {
    if (!renderer) init();
    clear();
    model = makeObject(item, library, false);
    updateHighlight(model, false, false);
    scene.add(model);
    const radius = new THREE.Box3().setFromObject(model).getBoundingSphere(new THREE.Sphere()).radius;
    const fit = Math.min(1, canvas.clientWidth / canvas.clientHeight);
    camera.position.set(0.53, 0.48, 1).normalize().multiplyScalar(radius * 3.35 / fit);
    controls.target.set(0, 0, 0);
    controls.update();
    draw();
  }
  return {clear, show};
}
