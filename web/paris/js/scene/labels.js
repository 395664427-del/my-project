/**
 * labels.js — 世界锚定的文字牌（Sprite / CanvasTexture）
 * 设计：白底圆角牌 + 细边 + 左侧色条，浅色体系（契约 §3.1），不用霓虹/深色底。
 */
import * as THREE from 'three';

const DPR = 2;

function roundRect(ctx, x, y, w, h, r) {
  const rr = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + rr, y);
  ctx.arcTo(x + w, y, x + w, y + h, rr);
  ctx.arcTo(x + w, y + h, x, y + h, rr);
  ctx.arcTo(x, y + h, x, y, rr);
  ctx.arcTo(x, y, x + w, y, rr);
  ctx.closePath();
}

/**
 * @param {string} title 主文字
 * @param {object} opts  {sub, color, textColor, fontSize, height, paddingX, dot, plate, weight}
 * @returns {THREE.CanvasTexture}
 */
export function makeLabelTexture(title, opts = {}) {
  const {
    sub = '', color = '#0A59F7', textColor = '#0E1420', subColor = '#5A6472',
    fontSize = 40, height = 96, paddingX = 26, dot = true, plate = true,
    weight = 650, minWidth = 0,
  } = opts;
  const font = `${weight} ${fontSize}px -apple-system, "PingFang SC", "Helvetica Neue", Arial, sans-serif`;
  const subFont = `500 ${Math.round(fontSize * 0.62)}px -apple-system, "PingFang SC", "Helvetica Neue", Arial, sans-serif`;
  const measure = document.createElement('canvas').getContext('2d');
  measure.font = font;
  const textW = Math.ceil(measure.measureText(title).width);
  measure.font = subFont;
  const subW = sub ? Math.ceil(measure.measureText(sub).width) : 0;
  const padL = dot ? 46 : paddingX;
  const w = Math.max(minWidth, Math.ceil(Math.max(textW, subW) + padL + paddingX));
  const canvas = document.createElement('canvas');
  canvas.width = w * DPR;
  canvas.height = height * DPR;
  const ctx = canvas.getContext('2d');
  ctx.scale(DPR, DPR);
  if (plate) {
    ctx.save();
    ctx.shadowColor = 'rgba(16, 24, 40, .18)';
    ctx.shadowBlur = 12;
    ctx.shadowOffsetY = 3;
    roundRect(ctx, 1, 1, w - 2, height - 2, height * 0.28);
    ctx.fillStyle = 'rgba(255,255,255,.955)';
    ctx.fill();
    ctx.restore();
    roundRect(ctx, 1.5, 1.5, w - 3, height - 3, height * 0.28);
    ctx.strokeStyle = 'rgba(14,20,32,.10)';
    ctx.lineWidth = 1.4;
    ctx.stroke();
  }
  if (dot) {
    ctx.beginPath();
    ctx.fillStyle = color;
    ctx.arc(23, height / 2, 6.5, 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.textBaseline = sub ? 'alphabetic' : 'middle';
  ctx.font = font;
  ctx.fillStyle = textColor;
  if (sub) {
    ctx.fillText(title, padL, height * 0.53);
    ctx.font = subFont;
    ctx.fillStyle = subColor;
    ctx.fillText(sub, padL, height * 0.83);
  } else {
    ctx.fillText(title, padL, height / 2 + 1);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.minFilter = THREE.LinearFilter;
  tex.generateMipmaps = false;
  tex.userData = { aspect: w / height };
  return tex;
}

/** 世界高度 = worldHeight 米；宽度按贴图比例 */
export function makeLabelSprite(title, opts = {}) {
  const tex = makeLabelTexture(title, opts);
  const worldHeight = opts.worldHeight || 5.2;
  const mat = new THREE.SpriteMaterial({
    map: tex, transparent: true, depthWrite: false, depthTest: true,
    sizeAttenuation: true, toneMapped: false,
  });
  const sprite = new THREE.Sprite(mat);
  sprite.scale.set(worldHeight * tex.userData.aspect, worldHeight, 1);
  sprite.renderOrder = 40;
  sprite.userData.isLabel = true;
  return sprite;
}

export function disposeLabel(sprite) {
  if (!sprite) return;
  if (sprite.material) {
    if (sprite.material.map) sprite.material.map.dispose();
    sprite.material.dispose();
  }
}

/** 轻量 DOM 投影标签（相机标签用；UI 也可自己画，这里给 dev-scene 用） */
export function projectToScreen(vec3, camera, width, height, out = {}) {
  const v = vec3.clone().project(camera);
  out.x = (v.x * 0.5 + 0.5) * width;
  out.y = (-v.y * 0.5 + 0.5) * height;
  out.z = v.z;
  out.visible = v.z < 1 && v.z > -1 && out.x > -200 && out.x < width + 200 && out.y > -160 && out.y < height + 160;
  return out;
}
