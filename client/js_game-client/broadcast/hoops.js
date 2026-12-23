// 3D hoops for the broadcast view: base plate, pole and an upright ring per hoop.
// A 2D hoop is a segment along y at fixed x, so the ring's axis points along x.
import * as THREE from './three.js';
import { Config } from '../config.js';

// Rulebook pole heights to the bottom of the ring (3 ft, 4.5 ft, 6 ft).
const SHORT = 0.9144;
const MEDIUM = 1.3716;
const TALL = 1.8288;
const POLE_RADIUS = 0.035;

export function createHoops() {
  const group = new THREE.Group();
  const list = [];
  let signature = null;

  // Black like in the top-down view; the slight gloss keeps the tube looking round.
  const ringMat = new THREE.MeshStandardMaterial({ color: 0x0a0a0a, roughness: 0.4, metalness: 0.1 });
  const baseMat = new THREE.MeshStandardMaterial({ color: 0x141414, roughness: 0.7 });
  const poleGeo = new THREE.CylinderGeometry(POLE_RADIUS, POLE_RADIUS, 1, 12);
  poleGeo.translate(0, 0.5, 0); // origin at the foot, so scale.y is the pole height
  const baseGeo = new THREE.CylinderGeometry(0.22, 0.28, 0.05, 20);
  baseGeo.translate(0, 0.025, 0);
  const ringGeos = new Map(); // keyed by inner radius

  function ringGeometry(innerRadius) {
    const key = innerRadius.toFixed(4);
    let geo = ringGeos.get(key);
    if (!geo) {
      const tube = Math.max(0.055, Config.HOOP_THICKNESS / 2);
      geo = new THREE.TorusGeometry(innerRadius + tube, tube, 12, 48);
      geo.rotateY(Math.PI / 2); // torus lies in XY; turn its axis from z to x
      ringGeos.set(key, geo);
    }
    return geo;
  }

  function addMesh(geo, mat, parent) {
    const mesh = new THREE.Mesh(geo, mat);
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    parent.add(mesh);
    return mesh;
  }

  function poleHeights(hoops) {
    const half = Config.PITCH_LENGTH / 2;
    const heights = new Map();
    const ends = [hoops.filter((h) => h.x < half), hoops.filter((h) => h.x >= half)];
    ends.forEach((end, i) => {
      if (end.length !== 3) {
        for (const h of end) heights.set(h.id, TALL);
        return;
      }
      // Seen from midfield the short hoop is on the left: largest y at the low-x end, smallest at the high-x end.
      const sorted = end.slice().sort((a, b) => a.y - b.y);
      const order = (i === 0) ? [MEDIUM, TALL, SHORT] : [SHORT, TALL, MEDIUM];
      sorted.forEach((h, k) => heights.set(h.id, order[k]));
    });
    return heights;
  }

  function rebuild(hoops) {
    for (const child of group.children.slice()) group.remove(child);
    list.length = 0;
    const heights = poleHeights(hoops);
    for (const h of hoops) {
      const poleH = heights.get(h.id);
      const hoopGroup = new THREE.Group();
      hoopGroup.position.set(h.x, 0, h.y);
      addMesh(baseGeo, baseMat, hoopGroup);
      const pole = addMesh(poleGeo, ringMat, hoopGroup);
      pole.scale.y = poleH;
      const centerHeight = poleH + h.radius;
      const ring = addMesh(ringGeometry(h.radius), ringMat, hoopGroup);
      ring.position.y = centerHeight;
      hoopGroup.traverse((obj) => { obj.updateMatrix(); obj.matrixAutoUpdate = false; });
      group.add(hoopGroup);
      list.push({ id: h.id, x: h.x, y: h.y, radius: h.radius, centerHeight });
    }
  }

  function update(gs) {
    const src = (gs && gs.hoops) || {};
    const ids = Object.keys(src).sort();
    const hoops = [];
    let sig = '';
    for (const id of ids) {
      const hoop = src[id];
      if (!hoop) continue;
      const p = hoop.position || hoop.pos || hoop;
      const x = Number(p.x);
      const y = Number(p.y);
      if (!isFinite(x) || !isFinite(y)) continue;
      const radius = Number((hoop.radius !== undefined) ? hoop.radius : (Config.HOOP_RADIUS / 2));
      hoops.push({ id, x, y, radius });
      sig += id + ':' + x.toFixed(3) + ',' + y.toFixed(3) + ',' + radius.toFixed(3) + ';';
    }
    if (sig === signature) return;
    signature = sig;
    rebuild(hoops);
  }

  return { group, list, update };
}
