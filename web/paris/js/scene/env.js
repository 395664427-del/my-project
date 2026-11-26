/**
 * env.js — 黄昏低角度日光 / 天空 / 雾 / 色调（契约 §3.1：日光下的建筑模型，不是夜城）
 */
import * as THREE from 'three';

const SUN_AZIMUTH = 45; // 度，东北向：广场主立面受光，阴影落向西南
const SUN_ELEVATION = 45; // 度，高角度日光，广场不被周边建筑压暗

function sunVector(azDeg, elDeg, dist = 1) {
  const az = (azDeg * Math.PI) / 180;
  const el = (elDeg * Math.PI) / 180;
  return new THREE.Vector3(Math.sin(az) * Math.cos(el) * dist, Math.sin(el) * dist, -Math.cos(az) * Math.cos(el) * dist);
}

const SKY_VERT = /* glsl */`
varying vec3 vDir;
void main() {
  vDir = normalize(position);
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}`;

const SKY_FRAG = /* glsl */`
precision highp float;
varying vec3 vDir;
uniform vec3 uZenith;
uniform vec3 uHorizon;
uniform vec3 uSunDir;
uniform vec3 uSunTint;
uniform float uHaze;
void main() {
  vec3 d = normalize(vDir);
  float h = clamp(d.y * 1.15 + 0.06, -1.0, 1.0);
  vec3 col = mix(uHorizon, uZenith, smoothstep(0.0, 0.62, h));
  float sunAmt = pow(max(dot(d, normalize(uSunDir)), 0.0), 6.0);
  col = mix(col, uSunTint, sunAmt * 0.55);
  float low = pow(1.0 - clamp(h, 0.0, 1.0), 3.0);
  col = mix(col, uHorizon, low * uHaze);
  gl_FragColor = vec4(col, 1.0);
  #include <colorspace_fragment>
}`;

export function createEnvironment(scene, opts = {}) {
  const { quality = 'high', lowSun = true } = opts;
  const group = new THREE.Group();
  group.name = 'environment';

  const sunDir = sunVector(SUN_AZIMUTH, SUN_ELEVATION, 1);
  const sunPos = sunDir.clone().multiplyScalar(760);

  // 天空穹顶
  const skyGeo = new THREE.SphereGeometry(1500, 32, 20);
  const skyMat = new THREE.ShaderMaterial({
    vertexShader: SKY_VERT,
    fragmentShader: SKY_FRAG,
    side: THREE.BackSide,
    depthWrite: false,
    fog: false,
    uniforms: {
      uZenith: { value: new THREE.Color('#A9C6E8') },
      uHorizon: { value: new THREE.Color('#F7EBD6') },
      uSunDir: { value: sunDir.clone() },
      uSunTint: { value: new THREE.Color('#FFD9A3') },
      uHaze: { value: 0.55 },
    },
  });
  const sky = new THREE.Mesh(skyGeo, skyMat);
  sky.frustumCulled = false;
  sky.name = 'sky';
  sky.renderOrder = -10;
  group.add(sky);

  scene.fog = new THREE.Fog(0xEFE7D8, 560, 1750);

  // 主日光（暖色，低角度，唯一投影光源）
  const sun = new THREE.DirectionalLight('#FFD8A8', lowSun ? 3.0 : 2.4);
  sun.position.copy(sunPos);
  sun.target.position.set(-20, 0, 0);
  sun.castShadow = true;
  const smap = quality === 'low' ? 1024 : quality === 'mid' ? 2048 : 3072;
  sun.shadow.mapSize.set(smap, smap);
  const half = 360;
  sun.shadow.camera.left = -half;
  sun.shadow.camera.right = half;
  sun.shadow.camera.top = half;
  sun.shadow.camera.bottom = -half;
  sun.shadow.camera.near = 220;
  sun.shadow.camera.far = 1250;
  sun.shadow.bias = -0.00035;
  sun.shadow.normalBias = 0.55;
  sun.shadow.radius = 3;
  sun.shadow.blurSamples = 12;
  group.add(sun);
  group.add(sun.target);

  // 天光（蓝调） + 地面反弹（暖）
  const hemi = new THREE.HemisphereLight('#E3EEFF', '#F4E3C9', 1.55);
  group.add(hemi);
  const ambient = new THREE.AmbientLight('#FFF6EA', 0.38);
  group.add(ambient);

  // 反向补光：让背光立面的石材不糊成黑块
  const fill = new THREE.DirectionalLight('#FFE9CC', 0.65);
  fill.position.set(420, 280, 420);
  group.add(fill);

  scene.add(group);

  const state = { progress: 0, exposure: 1.36 };

  return {
    group, sun, hemi, ambient, fill, sky, sunDir,
    /** progress 0..1：18:20→19:18，太阳更低更暖 */
    setProgress(p, renderer) {
      state.progress = Math.max(0, Math.min(1, p));
      const t = state.progress;
      const el = 26 - t * 8;
      const az = SUN_AZIMUTH + t * 5;
      const dir = sunVector(az, el, 1);
      sun.position.copy(dir.multiplyScalar(760));
      sun.color.setHSL(0.085 - t * 0.012, 0.62 + t * 0.12, 0.62 - t * 0.05);
      sun.intensity = 3.0 - t * 0.5;
      sun.shadow.camera.near = 220;
      sun.target.position.set(-20, 0, 0);
      hemi.intensity = 1.55 - t * 0.2;
      skyMat.uniforms.uSunDir.value.copy(dir);
      const zc = new THREE.Color('#A9C6E8').lerp(new THREE.Color('#93B2D8'), t * 0.8);
      skyMat.uniforms.uZenith.value.copy(zc);
      skyMat.uniforms.uHorizon.value.set('#F7EBD6').lerp(new THREE.Color('#F8DEBC'), t * 0.9);
      if (renderer) {
        renderer.toneMappingExposure = 1.36 - t * 0.2;
        state.exposure = renderer.toneMappingExposure;
      }
    },
    get progress() { return state.progress; },
    dispose() {
      skyGeo.dispose(); skyMat.dispose();
      scene.remove(group);
    },
  };
}
