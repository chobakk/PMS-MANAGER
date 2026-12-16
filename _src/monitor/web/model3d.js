'use strict';
/* 3D Model: block model of the Navisworks project (equipment, structures, foundations, pipes of the plot-plan units),
   drawn with WebGL. Every box belongs to a tag, so search / list / click select a tag with no manual marking.
   The same view in "Top (plan)" mode is an automatic 2D plan made from the model. */

const M3 = { data: null, gl: null, prog: null, pick: null, sel: -1, hov: -1, show: [1, 1, 1, 1], unit: '', cam: { tx: 0, ty: 0, tz: 0, yaw: 0.7, pitch: 0.75, dist: 400, ortho: false }, ready: false,
  UN: [], det: {}, detFail: {}, detOn: false, detOrder: [], colr: false, stat: null, FAST: 400000 };
const m3Unit = t => t.u || t.p || ((t.t.match(/-(\d{2})-\d{3}-/) || [])[1] || '');

async function m3dLoad() {
  if (M3.data) return M3.data;
  const get = u => fetch(u).then(r => { if (!r.ok) throw new Error('There is no 3D model in the database (deleted, or not uploaded yet) - upload one in PMS MANAGER Importer > Navisworks > Full 3D detail.'); return r; });
  const [meta, buf] = await Promise.all([get('/model3d.json').then(r => r.json()), get('/model3d.bin').then(r => r.arrayBuffer())]);
  const n = meta.n, q = meta.q, f2 = meta.fmt === 2, raw = new Int16Array(buf, 0, n * 6), tag = f2 ? new Uint32Array(buf, n * 12, n) : new Uint16Array(buf, n * 12, n), kind = new Uint8Array(buf, n * (f2 ? 16 : 14), n), box = new Float32Array(n * 6);
  M3.UN = meta.units || ['52', '53', '66', '68', '86', '91', '92'];
  for (let i = 0; i < n * 6; i++) box[i] = raw[i] * q;
  M3.org = meta.origin;
  const unitOf = meta.tags.map(m3Unit);
  const inst = new Float32Array(n * 8), tb = meta.tags.map(() => [1e9, 1e9, 1e9, -1e9, -1e9, -1e9]);
  for (let i = 0; i < n; i++) {
    const o = i * 6, b = box;
    inst.set([(b[o] + b[o + 3]) / 2, (b[o + 1] + b[o + 4]) / 2, (b[o + 2] + b[o + 5]) / 2, Math.max(b[o + 3] - b[o], 0.08), Math.max(b[o + 4] - b[o + 1], 0.08), Math.max(b[o + 5] - b[o + 2], 0.08), tag[i], kind[i] + 4 * (M3.UN.indexOf(unitOf[tag[i]]) + 1)], i * 8);
    const t = tb[tag[i]]; if (kind[i] !== 3 || t[0] > 1e8) { for (let k = 0; k < 3; k++) { t[k] = Math.min(t[k], b[o + k]); t[k + 3] = Math.max(t[k + 3], b[o + 3 + k]); } }
  }
  const byKey = new Map(); meta.tags.forEach((t, i) => { if (!byKey.has(t.k)) byKey.set(t.k, []); byKey.get(t.k).push(i); });
  const ub = {}, cs = {};                                               // per unit extent: robust (3%..97% of the equipment centres)
  meta.tags.forEach((t, i) => { if (!t.u || tb[i][0] > 1e8) return; (cs[t.u] || (cs[t.u] = [])).push([(tb[i][0] + tb[i][3]) / 2, (tb[i][1] + tb[i][4]) / 2, (tb[i][2] + tb[i][5]) / 2]); });
  for (const [u, L] of Object.entries(cs)) { const q = k => { const a = L.map(c => c[k]).sort((x, y) => x - y); return [a[Math.floor(a.length * 0.03)], a[Math.min(a.length - 1, Math.floor(a.length * 0.97))]]; }; const X = q(0), Y = q(1), Z = q(2); ub[u] = [X[0] - 8, Y[0] - 8, Z[0], X[1] + 8, Y[1] + 8, Z[1]]; }
  const key = new Uint8Array(n), cnt = new Uint32Array(64);        // bucket sort by size, O(n)
  for (let i = 0; i < n; i++) { const o = i * 8, s = Math.max(inst[o + 3], inst[o + 4], inst[o + 5]); key[i] = 63 - Math.max(0, Math.min(63, Math.round(Math.log2(s * 8) * 4))); cnt[key[i]]++; }
  for (let b = 0, t = 0; b < 64; b++) { const c = cnt[b]; cnt[b] = t; t += c; }
  const srt = new Float32Array(n * 8); for (let i = 0; i < n; i++) srt.set(inst.subarray(i * 8, i * 8 + 8), cnt[key[i]]++ * 8);
  return M3.data = { meta, n, inst: srt, tb, byKey, ub };
}

/* the tags that have a shape in the model (for the Map column of the PMS tables); empty when the model cannot be read */
const m3dKeys = () => m3dLoad().then(d => new Set(d.meta.tags.filter((t, i) => d.tb[i][0] < 1e8).map(t => t.k))).catch(e => { console.error(e); return null; });
async function gotoModel(tag) {
  await mapTags();
  const k = mkey(tag);
  MAPS.sel = MAPS.tags.find(x => x.k === k) || { k, tag, units: new Set(), acts: [] };
  M3.unit = ''; M3.focus = false;
  location.hash = '#m3d';
}

/* ---- tiny matrix helpers (column-major) ---- */
const m4 = {
  persp(f, a, n, fr) { const t = 1 / Math.tan(f / 2); return [t / a, 0, 0, 0, 0, t, 0, 0, 0, 0, (fr + n) / (n - fr), -1, 0, 0, 2 * fr * n / (n - fr), 0]; },
  ortho(w, h, n, f) { return [1 / w, 0, 0, 0, 0, 1 / h, 0, 0, 0, 0, -2 / (f - n), 0, 0, 0, -(f + n) / (f - n), 1]; },
  look(e, c, u) {
    let z = [e[0] - c[0], e[1] - c[1], e[2] - c[2]]; const zl = Math.hypot(...z); z = z.map(v => v / zl);
    let x = [u[1] * z[2] - u[2] * z[1], u[2] * z[0] - u[0] * z[2], u[0] * z[1] - u[1] * z[0]]; const xl = Math.hypot(...x); x = x.map(v => v / xl);
    const y = [z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0]];
    return [x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0, -(x[0] * e[0] + x[1] * e[1] + x[2] * e[2]), -(y[0] * e[0] + y[1] * e[1] + y[2] * e[2]), -(z[0] * e[0] + z[1] * e[1] + z[2] * e[2]), 1];
  },
  mul(a, b) { const o = new Array(16); for (let i = 0; i < 4; i++) for (let j = 0; j < 4; j++) o[j * 4 + i] = a[i] * b[j * 4] + a[4 + i] * b[j * 4 + 1] + a[8 + i] * b[j * 4 + 2] + a[12 + i] * b[j * 4 + 3]; return o; }
};

const GL_COL = `
vec3 baseCol(float k){ return k < 0.5 ? vec3(0.17, 0.70, 0.64) : k < 1.5 ? vec3(0.66, 0.68, 0.72) : k < 2.5 ? vec3(0.84, 0.58, 0.32) : vec3(0.36, 0.46, 0.64); }
uniform sampler2D uStat; uniform int uProg;
vec3 tagCol(float k, float tag, float sel, float hov){
  vec3 col = baseCol(k);
  if (uProg == 1) { int t = int(tag + 0.5); float s = texelFetch(uStat, ivec2(t & 1023, t >> 10), 0).r * 255.0;
    col = s < 0.5 ? vec3(0.80, 0.81, 0.83) : s < 1.5 ? vec3(0.97, 0.78, 0.10) : s < 2.5 ? vec3(0.16, 0.45, 0.88) : vec3(0.16, 0.66, 0.30); }
  if (sel >= 0.0) { if (abs(tag - sel) < 0.5) col = vec3(0.91, 0.08, 0.17); else col = mix(col, vec3(0.88), 0.62); }
  if (hov >= 0.0 && abs(tag - hov) < 0.5 && !(sel >= 0.0 && abs(tag - sel) < 0.5)) col = vec3(1.0, 0.78, 0.1);
  return col;
}
vec3 idCol(float tag){ int id = int(tag) + 1; return vec3(float(id & 255), float((id >> 8) & 255), float((id >> 16) & 255)) / 255.0; }`;
const VS = `#version 300 es
in vec3 aPos; in vec3 aNrm; in vec3 aC; in vec3 aS; in vec2 aTK;
uniform mat4 uVP; uniform float uSel; uniform float uHov; uniform vec4 uShow; uniform int uPick; uniform float uHide[130];
out vec3 vN; out vec3 vCol; out float vA;
${GL_COL}
void main(){
  float k = mod(aTK.y, 4.0); int us = int(floor(aTK.y / 4.0));
  float sh = k < 0.5 ? uShow.x : k < 1.5 ? uShow.y : k < 2.5 ? uShow.z : uShow.w;
  if (uHide[min(us, 129)] > 0.5) sh = 0.0;
  gl_Position = sh > 0.5 ? uVP * vec4(aC + aPos * aS, 1.0) : vec4(2.0, 2.0, 2.0, 1.0);
  vN = aNrm; vA = (k + 1.0) / 10.0;
  vCol = uPick == 1 ? idCol(aTK.x) : tagCol(k, aTK.x, uSel, uHov);
}`;
const FS = `#version 300 es
precision highp float; precision highp int; in vec3 vN; in vec3 vCol; in float vA; uniform int uPick; out vec4 o;
void main(){
  if (uPick == 1) { o = vec4(vCol, vA); return; }
  float l = 0.55 + 0.45 * max(dot(normalize(vN), normalize(vec3(0.4, -0.5, 0.8))), 0.0);
  o = vec4(vCol * l, 1.0);
}`;
// real triangle meshes (one file per unit): flat shading from screen-space derivatives
const VS2 = `#version 300 es
in vec3 aP; in vec2 aTK;
uniform vec3 uO; uniform float uQ; uniform mat4 uVP; uniform float uSel; uniform float uHov; uniform vec4 uShow; uniform int uPick;
out vec3 vW; out vec3 vCol; out float vA;
${GL_COL}
void main(){
  float k = aTK.y; float sh = k < 0.5 ? uShow.x : k < 1.5 ? uShow.y : k < 2.5 ? uShow.z : uShow.w;
  vec3 p = aP * uQ + uO;
  gl_Position = sh > 0.5 ? uVP * vec4(p, 1.0) : vec4(2.0, 2.0, 2.0, 1.0);
  vW = p; vA = (k + 1.0) / 10.0;
  vCol = uPick == 1 ? idCol(aTK.x) : tagCol(k, aTK.x, uSel, uHov);
}`;
const FS2 = `#version 300 es
precision highp float; precision highp int; in vec3 vW; in vec3 vCol; in float vA; uniform int uPick; out vec4 o;
void main(){
  if (uPick == 1) { o = vec4(vCol, vA); return; }
  vec3 n = normalize(cross(dFdx(vW), dFdy(vW)));
  float l = 0.50 + 0.30 * abs(dot(n, normalize(vec3(0.4, -0.5, 0.8)))) + 0.20 * abs(dot(n, normalize(vec3(-0.6, 0.3, 0.4))));
  o = vec4(vCol * l, 1.0);
}`;

function m3dInit(cv) {
  const gl = cv.getContext('webgl2', { antialias: true, preserveDrawingBuffer: false }); if (!gl) throw new Error('WebGL2 is not available');
  const sh = (t, s) => { const x = gl.createShader(t); gl.shaderSource(x, s); gl.compileShader(x); if (!gl.getShaderParameter(x, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(x)); return x; };
  const mk = (vs, fs) => { const q = gl.createProgram(); gl.attachShader(q, sh(gl.VERTEX_SHADER, vs)); gl.attachShader(q, sh(gl.FRAGMENT_SHADER, fs)); gl.linkProgram(q); if (!gl.getProgramParameter(q, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(q)); return q; };
  const p = mk(VS, FS); M3.prog2 = mk(VS2, FS2); M3.det = {};
  // unit cube (36 vertices with normals)
  const F = [[[1, 0, 0], [1, -1, -1], [1, 1, -1], [1, 1, 1], [1, -1, 1]], [[-1, 0, 0], [-1, -1, 1], [-1, 1, 1], [-1, 1, -1], [-1, -1, -1]], [[0, 1, 0], [-1, 1, -1], [-1, 1, 1], [1, 1, 1], [1, 1, -1]], [[0, -1, 0], [-1, -1, 1], [-1, -1, -1], [1, -1, -1], [1, -1, 1]], [[0, 0, 1], [-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1]], [[0, 0, -1], [-1, 1, -1], [1, 1, -1], [1, -1, -1], [-1, -1, -1]]];
  const v = []; for (const f of F) { const n = f[0], q = f.slice(1); for (const i of [0, 1, 2, 0, 2, 3]) v.push(q[i][0] / 2, q[i][1] / 2, q[i][2] / 2, n[0], n[1], n[2]); }
  const vao = gl.createVertexArray(); gl.bindVertexArray(vao);
  const vb = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, vb); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(v), gl.STATIC_DRAW);
  const loc = n => gl.getAttribLocation(p, n);
  gl.enableVertexAttribArray(loc('aPos')); gl.vertexAttribPointer(loc('aPos'), 3, gl.FLOAT, false, 24, 0);
  gl.enableVertexAttribArray(loc('aNrm')); gl.vertexAttribPointer(loc('aNrm'), 3, gl.FLOAT, false, 24, 12);
  const ib = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, ib); gl.bufferData(gl.ARRAY_BUFFER, M3.data.inst, gl.STATIC_DRAW);
  for (const [nm, size, off] of [['aC', 3, 0], ['aS', 3, 12], ['aTK', 2, 24]]) { gl.enableVertexAttribArray(loc(nm)); gl.vertexAttribPointer(loc(nm), size, gl.FLOAT, false, 32, off); gl.vertexAttribDivisor(loc(nm), 1); }
  M3.stTex = gl.createTexture();
  M3.fbo = null; M3.gl = gl; M3.prog = p; M3.vao = vao; M3.cv = cv; M3.u = n => gl.getUniformLocation(M3.cur || p, n);
}
function m3dStatUpload() {     // M3.stat -> texture (1024 tags per row)
  const gl = M3.gl, h = Math.max(1, Math.ceil(M3.data.meta.tags.length / 1024)), a = new Uint8Array(1024 * h); if (M3.stat) a.set(M3.stat);
  gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, M3.stTex); gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.R8, 1024, h, 0, gl.RED, gl.UNSIGNED_BYTE, a);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
}
async function m3dProgress() {  // per model tag, from the PMS of the report date: weighted actual like the tag panel
  const s = snapFor(asOf()), nodes = await overallPMS(s.sid), by = new Map();
  for (const n of nodes) { if (!n.tg || n.hasKids) continue; const k = mkey(n.tg), w = n.gw > 0 ? n.gw : 1e-9, a = by.get(k) || [0, 0]; a[0] += w; a[1] += w * (n.eAc || 0); by.set(k, a); }
  const st = new Uint8Array(M3.data.meta.tags.length), c = [0, 0, 0, 0], seen = new Set();
  M3.data.meta.tags.forEach((t, i) => { const a = by.get(t.k); if (!a) return; const A = a[1] / a[0]; st[i] = A >= 0.9995 ? 3 : A > 0 ? 2 : 1; if (!seen.has(t.k)) { seen.add(t.k); c[st[i]]++; } });
  M3.stat = st; return { d: s.d, c };
}
function m3dMatrix() {
  const c = M3.cam, cv = M3.cv, a = cv.width / Math.max(cv.height, 1), cp = Math.cos(c.pitch);
  const eye = [c.tx + c.dist * cp * Math.sin(c.yaw), c.ty + c.dist * cp * Math.cos(c.yaw), c.tz + c.dist * Math.sin(c.pitch)];
  const view = m4.look(eye, [c.tx, c.ty, c.tz], [0, 0, 1]);
  const proj = c.ortho ? m4.ortho(c.dist * 0.5 * a, c.dist * 0.5, 1, c.dist * 6 + 3000) : m4.persp(0.8, a, Math.max(c.dist * 0.01, 0.3), c.dist * 20 + 4000);
  return m4.mul(proj, view);
}
function m3dDraw(pick) {
  const gl = M3.gl, cv = M3.cv; if (!gl) return;
  gl.bindFramebuffer(gl.FRAMEBUFFER, pick ? M3.fbo : null); gl.viewport(0, 0, cv.width, cv.height);
  if (pick) gl.clearColor(0, 0, 0, 0); else gl.clearColor(0.93, 0.95, 0.97, 1);
  gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT); gl.enable(gl.DEPTH_TEST);
  const vp = new Float32Array(m3dMatrix()), hide = new Float32Array(130);
  gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, M3.stTex);
  const mv = (M3.anim || M3.dragging) && !pick;              // moving: biggest boxes only, detail meshes swap back to boxes until the camera stops
  M3.UN.forEach((u, i) => { if (M3.det[u] && M3.detOn && !mv) hide[i + 1] = 1; });
  // boxes (everything that has no detailed mesh loaded)
  gl.enable(gl.CULL_FACE); M3.cur = M3.prog; gl.useProgram(M3.prog); gl.bindVertexArray(M3.vao);
  gl.uniformMatrix4fv(M3.u('uVP'), false, vp); gl.uniform1f(M3.u('uSel'), M3.sel); gl.uniform1f(M3.u('uHov'), M3.hov); gl.uniform4fv(M3.u('uShow'), M3.show); gl.uniform1i(M3.u('uPick'), pick ? 1 : 0); gl.uniform1fv(M3.u('uHide[0]'), hide); gl.uniform1i(M3.u('uProg'), M3.colr && M3.stat ? 1 : 0);
  gl.drawArraysInstanced(gl.TRIANGLES, 0, 36, mv ? Math.min(M3.data.n, M3.FAST) : M3.data.n);
  // detailed meshes
  if (M3.detOn && !mv) {
    gl.disable(gl.CULL_FACE); M3.cur = M3.prog2; gl.useProgram(M3.prog2);
    gl.uniformMatrix4fv(M3.u('uVP'), false, vp); gl.uniform1f(M3.u('uSel'), M3.sel); gl.uniform1f(M3.u('uHov'), M3.hov); gl.uniform4fv(M3.u('uShow'), M3.show); gl.uniform1i(M3.u('uPick'), pick ? 1 : 0); gl.uniform1i(M3.u('uProg'), M3.colr && M3.stat ? 1 : 0);
    for (const u of M3.UN) { const d = M3.det[u]; if (!d) continue; gl.uniform3fv(M3.u('uO'), d.sh); gl.uniform1f(M3.u('uQ'), d.q); gl.bindVertexArray(d.vao); gl.drawElements(gl.TRIANGLES, d.n, gl.UNSIGNED_INT, 0); }
    gl.enable(gl.CULL_FACE);
  }
  if (pick) gl.bindFramebuffer(gl.FRAMEBUFFER, null); else m3dOverlay();
}
/* ---- detailed meshes: one file per unit, fetched on demand ---- */
function m3dStatus(t) { const e = $('#m3Stat'); if (e) e.textContent = t || ''; }
async function m3dEnsureUnit(u) {
  if (!M3.detOn || !M3.UN.includes(u) || M3.det[u] || M3.detFail[u] || M3.detBusy === u) return;
  M3.detBusy = u; m3dStatus(`loading the full-detail model of unit ${u} …`);
  try {
    const r = await fetch('/m3ddata/' + u + '.bin'); if (!r.ok) { M3.detFail[u] = await r.text(); m3dStatus(`full-detail data for unit ${u} not found`); $('#m3Stat') && ($('#m3Stat').title = M3.detFail[u]); return; }
    const buf = await r.arrayBuffer(), dv = new DataView(buf), hl = dv.getUint32(4, true), hdr = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 8, hl))), p4 = x => (x + 3) & ~3;
    let off = p4(8 + hl); const n = hdr.nPrim;
    const tag = hdr.tag32 ? new Uint32Array(buf, off, n) : new Uint16Array(buf, off, n); off += p4(n * (hdr.tag32 ? 4 : 2)); const kind = new Uint8Array(buf, off, n); off += p4(n);
    const vs = new Uint32Array(buf, off, n); off += n * 4; const vc = new Uint32Array(buf, off, n); off += n * 4; const is = new Uint32Array(buf, off, n); off += n * 4; const ic = new Uint32Array(buf, off, n); off += n * 4;
    const V = hdr.nVert, I = hdr.nIdx, verts = new Uint16Array(buf, off, V * 3); off += p4(V * 6);
    const idx = hdr.idx32 ? new Uint32Array(buf, off, I) : new Uint16Array(buf, off, I);
    const o = hdr.origin, q = hdr.q, sh = [o[0] - M3.org[0], o[1] - M3.org[1], o[2] - M3.org[2]];
    const tk = new Float32Array(V * 2), ind = hdr.idx32 ? idx : new Uint32Array(I);     // shortcut: positions stay uint16 (q-scaled in the shader)
    for (let i = 0; i < n; i++) { for (let j = vs[i], e = vs[i] + vc[i]; j < e; j++) { tk[j * 2] = tag[i]; tk[j * 2 + 1] = kind[i]; } for (let j = is[i], e = is[i] + ic[i]; j < e; j++) ind[j] = idx[j] + vs[i]; }
    const gl = M3.gl, vao = gl.createVertexArray(); gl.bindVertexArray(vao);
    const l1 = gl.getAttribLocation(M3.prog2, 'aP'), l2 = gl.getAttribLocation(M3.prog2, 'aTK');
    const b1 = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b1); gl.bufferData(gl.ARRAY_BUFFER, verts, gl.STATIC_DRAW); gl.enableVertexAttribArray(l1); gl.vertexAttribPointer(l1, 3, gl.UNSIGNED_SHORT, false, 0, 0);
    const b2 = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b2); gl.bufferData(gl.ARRAY_BUFFER, tk, gl.STATIC_DRAW); gl.enableVertexAttribArray(l2); gl.vertexAttribPointer(l2, 2, gl.FLOAT, false, 0, 0);
    const b3 = gl.createBuffer(); gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, b3); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, ind, gl.STATIC_DRAW);
    gl.bindVertexArray(null);
    if (gl.getError() === gl.OUT_OF_MEMORY) {         // too big for this PC's graphics memory: keep the boxes
      gl.deleteVertexArray(vao); [b1, b2, b3].forEach(b => gl.deleteBuffer(b)); M3.detFail[u] = 'graphics memory';
      return m3dStatus(`unit ${u} is too big for this PC's graphics memory (${(I / 3 / 1e6).toFixed(0)} M triangles) — showing boxes`);
    }
    // one unit in memory at a time: a big unit is 10-25 M triangles
    M3.detOrder = M3.detOrder.filter(x => x !== u); M3.detOrder.push(u);
    while (M3.detOrder.length > 1) { const old = M3.detOrder.shift(), d = M3.det[old]; if (d) { gl.deleteVertexArray(d.vao); d.bufs.forEach(b => gl.deleteBuffer(b)); delete M3.det[old]; } }
    M3.det[u] = { vao, n: I, tris: I / 3, bufs: [b1, b2, b3], sh, q };
    m3dStatus(`full detail: unit ${u} · ${(I / 3 / 1e6).toFixed(2)} M triangles`); m3dDraw(false);
  } catch (e) { m3dStatus((e && e.message || e)); } finally { M3.detBusy = null; }
}
function m3dLabels() {            // equipment / structure tags worth a name on the plan, biggest first
  if (M3.lab) return M3.lab; const d = M3.data, out = [], known = new Set(MAPS.tags.map(x => x.k));     // only the tags of the database (instruments etc. stay unnamed)
  d.meta.tags.forEach((t, i) => { if (!t.u || t.k.startsWith('PIPE:') || d.tb[i][0] > 1e8 || !known.has(t.k)) return; const b = d.tb[i]; out.push({ i, x: (b[0] + b[3]) / 2, y: (b[1] + b[4]) / 2, z: b[5], t: t.t, a: (b[3] - b[0]) * (b[4] - b[1]) }); });
  return M3.lab = out.sort((p, q) => q.a - p.a);
}
function m3dOverlay() {
  const ov = $('#m3ov'), cv = M3.cv; if (!ov || !cv) return;
  if (ov.width !== cv.width || ov.height !== cv.height) { ov.width = cv.width; ov.height = cv.height; }
  const g = ov.getContext('2d'); g.clearRect(0, 0, ov.width, ov.height); const c = M3.cam; if (!c.ortho) return;
  const W = cv.width, H = cv.height, dpr = W / Math.max(cv.clientWidth, 1), ppm = H / c.dist, org = M3.org, mat = m3dMatrix();
  const P = (x, y, z) => { const wc = mat[3] * x + mat[7] * y + mat[11] * z + mat[15]; return [((mat[0] * x + mat[4] * y + mat[8] * z + mat[12]) / wc * 0.5 + 0.5) * W, (1 - ((mat[1] * x + mat[5] * y + mat[9] * z + mat[13]) / wc * 0.5 + 0.5)) * H]; };
  const f = 11 * dpr; g.font = `${f}px "Segoe UI", sans-serif`; g.textBaseline = 'middle';
  if (Math.abs(c.yaw) < 0.02) {                                   // plant-coordinate grid
    const steps = [2, 5, 10, 20, 50, 100, 200, 500], st = steps.find(x => x * ppm >= 120 * dpr) || 500, hw = c.dist * W / H / 2, hh = c.dist / 2;
    g.strokeStyle = 'rgba(80,100,130,.28)'; g.fillStyle = 'rgba(60,80,110,.9)'; g.lineWidth = 1; g.beginPath();
    for (let E = Math.ceil((c.tx + org[0] - hw) / st) * st; E <= c.tx + org[0] + hw; E += st) { const x = P(E - org[0], c.ty, 0)[0]; g.moveTo(x, 0); g.lineTo(x, H); }
    for (let N = Math.ceil((c.ty + org[1] - hh) / st) * st; N <= c.ty + org[1] + hh; N += st) { const y = P(c.tx, N - org[1], 0)[1]; g.moveTo(0, y); g.lineTo(W, y); }
    g.stroke(); g.textAlign = 'left';
    for (let E = Math.ceil((c.tx + org[0] - hw) / st) * st; E <= c.tx + org[0] + hw; E += st) g.fillText('E ' + E, P(E - org[0], c.ty, 0)[0] + 3, H - 8 * dpr);
    for (let N = Math.ceil((c.ty + org[1] - hh) / st) * st; N <= c.ty + org[1] + hh; N += st) g.fillText('N ' + N, 4, P(c.tx, N - org[1], 0)[1] - 7 * dpr);
  }
  // tag names (greedy, no overlaps) — only when zoomed in enough to be readable
  if (ppm / dpr >= 1.3) {
    const taken = []; g.textAlign = 'center';
    for (const L of m3dLabels()) {
      if (L.i === M3.sel) continue; const [x, y] = P(L.x, L.y, L.z); if (x < 0 || y < 0 || x > W || y > H) continue;
      const w = g.measureText(L.t).width + 6 * dpr, r = [x - w / 2, y - f * 0.7, x + w / 2, y + f * 0.7];
      if (taken.some(q => r[0] < q[2] && r[2] > q[0] && r[1] < q[3] && r[3] > q[1])) continue; taken.push(r);
      g.fillStyle = 'rgba(255,255,255,.82)'; g.fillRect(r[0], r[1], r[2] - r[0], r[3] - r[1]); g.fillStyle = L.i === M3.hov ? '#b87400' : '#14455f'; g.fillText(L.t, x, y);
    }
  }
  for (const [idx, col, lw] of [[M3.hov, '#e6a100', 2], [M3.sel, '#e8142b', 3]]) {   // outline of the hovered / selected tag
    if (idx < 0 || !M3.data.tb[idx] || M3.data.tb[idx][0] > 1e8) continue; const b = M3.data.tb[idx], a = P(b[0], b[1], b[5]), z = P(b[3], b[4], b[5]);
    const pad = 4 * dpr; g.strokeStyle = col; g.lineWidth = lw * dpr; g.strokeRect(Math.min(a[0], z[0]) - pad, Math.min(a[1], z[1]) - pad, Math.abs(z[0] - a[0]) + 2 * pad, Math.abs(z[1] - a[1]) + 2 * pad);
    const tn = M3.data.meta.tags[idx].t, w = g.measureText(tn).width + 10 * dpr; g.textAlign = 'left'; g.fillStyle = col; g.fillRect(Math.min(a[0], z[0]) - pad, Math.min(a[1], z[1]) - pad - f * 1.5, w, f * 1.4); g.fillStyle = '#fff'; g.fillText(tn, Math.min(a[0], z[0]) - pad + 5 * dpr, Math.min(a[1], z[1]) - pad - f * 0.8);
  }
  const nice = [1, 2, 5, 10, 20, 50, 100, 200, 500].find(x => x * ppm >= 110 * dpr) || 500, bw = nice * ppm, bx = 14 * dpr, by = H - 34 * dpr;   // scale bar + north
  g.fillStyle = '#14455f'; g.fillRect(bx, by, bw, 4 * dpr); g.fillRect(bx, by - 4 * dpr, 2 * dpr, 12 * dpr); g.fillRect(bx + bw - 2 * dpr, by - 4 * dpr, 2 * dpr, 12 * dpr); g.textAlign = 'left'; g.fillText(nice + ' m', bx, by - 12 * dpr);
  g.textAlign = 'center'; g.font = `bold ${13 * dpr}px "Segoe UI"`; g.fillText('▲ N', W - 26 * dpr, 20 * dpr);
}
function m3dResize() {
  const cv = M3.cv, gl = M3.gl, host = cv.parentElement, dpr = Math.min(devicePixelRatio || 1, 2);
  const w = Math.max(2, Math.round(host.clientWidth * dpr)), h = Math.max(2, Math.round(host.clientHeight * dpr));
  if (cv.width === w && cv.height === h) return; cv.width = w; cv.height = h;
  if (M3.fbo) { gl.deleteFramebuffer(M3.fbo); gl.deleteTexture(M3.fbt); gl.deleteRenderbuffer(M3.fbd); }
  M3.fbo = gl.createFramebuffer(); M3.fbt = gl.createTexture(); M3.fbd = gl.createRenderbuffer();
  gl.bindTexture(gl.TEXTURE_2D, M3.fbt); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
  gl.bindRenderbuffer(gl.RENDERBUFFER, M3.fbd); gl.renderbufferStorage(gl.RENDERBUFFER, gl.DEPTH_COMPONENT16, w, h);
  gl.bindFramebuffer(gl.FRAMEBUFFER, M3.fbo); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, M3.fbt, 0); gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.RENDERBUFFER, M3.fbd);
  M3.pickKey = null; gl.bindFramebuffer(gl.FRAMEBUFFER, null); m3dRedraw();
}
let _m3raf = 0; function m3dRedraw() { if (_m3raf) return; _m3raf = requestAnimationFrame(() => { _m3raf = 0; if ($('#m3cv')) m3dDraw(false); }); }
function m3dPickAt(ev) {        // -> tag index under the mouse, or -1
  if (!M3.gl) return -1;
  const cv = M3.cv, r = cv.getBoundingClientRect(), gl = M3.gl, x = Math.round((ev.clientX - r.left) * cv.width / r.width), y = cv.height - 1 - Math.round((ev.clientY - r.top) * cv.height / r.height);
  const pk = m3dMatrix().join() + '|' + M3.show + '|' + M3.detOn + Object.keys(M3.det) + '|' + cv.width + 'x' + cv.height;
  if (pk !== M3.pickKey) { m3dDraw(true); M3.pickKey = pk; }
  gl.bindFramebuffer(gl.FRAMEBUFFER, M3.fbo); const px = new Uint8Array(4); gl.readPixels(x, y, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px); gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  const id = px[0] + px[1] * 256 + px[2] * 65536 - 1; M3.pickKind = Math.round(px[3] * 10 / 255) - 1; return id >= 0 && id < M3.data.meta.tags.length ? id : -1;
}
/* smooth movement: the camera eases towards a goal (M3.to) */
function m3dStop() { cancelAnimationFrame(M3.anim); M3.anim = 0; M3.to = null; }
function m3dGlide(to, tau) {
  M3.to = Object.assign({}, M3.to, to); M3.tau = tau;
  if (M3.anim) return;
  let t0 = performance.now();
  const f = now => {
    if (!M3.to || !$('#m3cv')) return m3dStop();
    const c = M3.cam, k = 1 - Math.exp(-Math.max(0, now - t0) / M3.tau); t0 = now; let left = 0;
    for (const q in M3.to) { const d = M3.to[q] - c[q]; c[q] += d * k; left = Math.max(left, Math.abs(d) / (q === 'yaw' || q === 'pitch' ? 1 : c.dist)); }
    if (left < .001) { Object.assign(c, M3.to); m3dStop(); } else M3.anim = requestAnimationFrame(f);
    m3dDraw(false);
  };
  M3.anim = requestAnimationFrame(f);
}
const m3dGoal = () => Object.assign({}, M3.cam, M3.to);
const m3dZoomDist = d => Math.max(3, Math.min(6000, d));
function m3dMove(dx, dy, pan, tau) {          // a mouse movement in pixels: pan the target or turn the camera
  const c = m3dGoal(), turn = () => { const to = { yaw: c.yaw - dx * 0.006 }; if (!c.ortho) to.pitch = Math.max(0.04, Math.min(1.5, c.pitch + dy * 0.006)); m3dGlide(to, tau); };
  if (!pan || (M3.focus && M3.mode !== '2d')) return turn();
  const s = c.dist * (c.ortho ? 1 : 0.84) / M3.cv.clientHeight, cy = Math.cos(c.yaw), sy = Math.sin(c.yaw), sp = Math.sin(c.pitch);
  m3dGlide({ tx: c.tx + (-dx * cy + dy * sy * sp) * s, ty: c.ty + (dx * sy + dy * cy * sp) * s }, tau);
}
function m3dZoom(f, ox, oy) {                 // ox / oy: mouse offset from the centre, so the point under it stays put
  const c = m3dGoal(), dist = m3dZoomDist(c.dist * f), k = 1 - dist / c.dist;
  if (!M3.focus && k) m3dMove(-(ox || 0) * k, -(oy || 0) * k, true, 80);
  m3dGlide({ dist }, 80);
}
function m3dFly(box, top) {
  const tx = (box[0] + box[3]) / 2, ty = (box[1] + box[4]) / 2, tz = (box[2] + box[5]) / 2, ext = Math.max(box[3] - box[0], box[4] - box[1], (box[5] - box[2]) * 1.4, 4);
  m3dStop(); m3dGlide(Object.assign({ tx, ty, tz, dist: Math.max(ext * 2.6, 14) }, top ? { pitch: 1.5 } : {}), 120); m3dDraw(false);
}
function m3dPivot(box) {      // the camera now orbits around this tag (centre only - no zoom change)
  m3dStop(); m3dGlide({ tx: (box[0] + box[3]) / 2, ty: (box[1] + box[4]) / 2, tz: (box[2] + box[5]) / 2 }, 70);
}
function m3dFocusUI() {       // the floating Focus button over the 3D view
  const b = $('#m3Focus'); if (!b) return; const has = M3.sel >= 0 && M3.data; b.classList.toggle('hidden', !has); if (!has) return;
  $('#m3FocTxt').textContent = M3.data.meta.tags[M3.sel].t; const f = $('#m3FocBtn'); f.classList.toggle('on', !!M3.focus);
  f.textContent = M3.focus ? 'Focused — drag to orbit around it' : 'Focus on this tag'; $('#m3FocOff').classList.toggle('hidden', !M3.focus);
  const vp = $('#m3cv'); if (vp) vp.parentElement.style.cursor = M3.focus ? 'move' : 'grab';
}
function m3dFocus(on) {       // on: fly to the selected tag and orbit around it (pan is locked); off: free camera again
  if (on && M3.sel < 0) return; M3.focus = !!on;
  if (on) { const b = M3.data.tb[M3.sel]; if (b && b[0] < 1e8) m3dFly(b, M3.cam.ortho); }
  m3dFocusUI(); m3dDraw(false);
}
function m3dSetView(mode) {
  m3dStop(); const c = M3.cam; c.ortho = mode === 'top'; if (mode === 'top') { c.pitch = 1.5; c.yaw = 0; } else if (c.pitch > 1.2) c.pitch = 0.75;
  $$('#m3View button').forEach(b => b.classList.toggle('on', b.dataset.v === mode)); m3dDraw(false);
}

function m3dSelectTag(t, fly) {
  const d = M3.data, idx = d.byKey.get(t.k) || [];
  M3.sel = idx.find(i => d.tb[i][0] < 1e8) ?? -1; MAPS.sel = t; { const u = [...t.units].find(x => M3.UN.includes(x)); if (u) m3dEnsureUnit(u); }
  if (fly && M3.sel >= 0) m3dFly(d.tb[M3.sel], M3.cam.ortho); else m3dDraw(false);
  const units = [...t.units], pp = MAPS.pos && MAPS.pos[t.k], bx = M3.sel >= 0 ? d.tb[M3.sel] : null;
  $('#m3Info').innerHTML = `<div class="mi-h"><b>${esc(t.tag)}</b>${units.map(x => `<span class="pill b">Unit ${esc(x)}</span>`).join(' ')}</div>
    ${bx ? `<div class="mi-s mut">3D model: E ${((bx[0] + bx[3]) / 2 + M3.org[0]).toFixed(1)} · N ${((bx[1] + bx[4]) / 2 + M3.org[1]).toFixed(1)} · elev ${(bx[2] + M3.org[2]).toFixed(1)}–${(bx[5] + M3.org[2]).toFixed(1)} m · ${(bx[3] - bx[0]).toFixed(1)} × ${(bx[4] - bx[1]).toFixed(1)} × ${(bx[5] - bx[2]).toFixed(1)} m</div>` : '<div class="mi-s warn">This tag is not in the 3D model.</div>'}
    <div class="mi-s"><button class="btn sm" id="m3Go">⌖ Zoom to it</button> <button class="btn sm" id="m3Plan">${M3.mode === '2d' ? 'Open the PDF plot plan' : 'Show on the 2D plan'}</button></div>
    <div class="mi-a" id="miDet"><div class="mut small">${t.acts.length ? 'loading progress …' : 'No activities in the database for this tag.'}</div></div>`;
  $('#m3Go').onclick = () => bx && m3dFly(bx, M3.cam.ortho); $('#m3Plan').onclick = () => { location.hash = M3.mode === '2d' ? '#map' : '#p2d'; };
  if (t.acts.length) mapDetail(t);
  m3dPics(t.k, t.tag);
  m3dList();
}
function m3dSelectModelTag(t, kind, fly) {   // a tag that exists only in the 3D model (no database activities)
  M3.sel = t; const tg = M3.data.meta.tags[t], bb = M3.data.tb[t]; MAPS.sel = null;
  if (fly && bb && bb[0] < 1e8) m3dFly(bb, M3.cam.ortho); else m3dDraw(false);
  $('#m3Info').innerHTML = `<div class="mi-h"><b>${esc(tg.t)}</b>${tg.u ? `<span class="pill b">Unit ${esc(tg.u)}</span>` : ''}<span class="pill">${['Equipment', 'Foundation', 'Structure', 'Pipe'][kind] || ''}</span></div>${bb && bb[0] < 1e8 ? `<div class="mi-s mut">3D model: E ${((bb[0] + bb[3]) / 2 + M3.org[0]).toFixed(1)} · N ${((bb[1] + bb[4]) / 2 + M3.org[1]).toFixed(1)} · ${(bb[3] - bb[0]).toFixed(1)} × ${(bb[4] - bb[1]).toFixed(1)} × ${(bb[5] - bb[2]).toFixed(1)} m</div>` : ''}<div class="mi-s mut">This object is in the 3D model but has no activities under this tag in the database.</div>`;
  m3dPics(tg.k, tg.t);
  m3dList();
}
/* site pictures of the tag (Importer > Tools > Tag pictures): a strip, newest first; a picture opens a viewer that steps through them by date (time machine) */
async function m3dPics(k, name) {
  let l; try { l = rows(await api('tagpics', { k })); } catch (e) { return; }
  const el = $('#m3Info'); if (!el || !l.length || (M3.sel >= 0 ? M3.data.meta.tags[M3.sel].k : MAPS.sel && MAPS.sel.k) !== k) return;
  el.querySelector('.mi-pics')?.remove();
  el.insertAdjacentHTML('beforeend', `<div class="mi-s mi-pics"><b>Site pictures</b> <span class="mut">(${l.length}, newest ${esc(l[0].d)})</span><div style="display:flex;gap:6px;overflow-x:auto;padding:6px 0">${l.map((p, i) =>
    `<figure data-i="${i}" style="margin:0;flex:none;cursor:pointer;text-align:center" title="${esc(p.n || '')}"><img src="data:image/jpeg;base64,${p.th}" style="height:72px;border-radius:6px;display:block" alt=""><figcaption class="mut small">${esc(p.d)}</figcaption></figure>`).join('')}</div></div>`);
  const asc = [...l].reverse();                        // oldest -> newest: ‹ goes back in time, › forward
  const show = async i => {
    const p = asc[i], d = (await api('tagpic', { id: p.id })).rows[0][0];
    modal(`<div class="dlg" style="max-width:96vw;text-align:center"><h2>${esc(name)} · ${esc(p.d)}</h2>
      <img src="data:image/jpeg;base64,${d}" style="max-width:min(90vw,1400px);max-height:72vh" alt="">
      <div class="mut">${esc(p.n || '')} · added by ${esc(p.who)} · ${i + 1} of ${asc.length}</div>
      <div style="margin-top:8px"><button class="btn" data-go="${i - 1}" ${i ? '' : 'disabled'}>‹ Earlier</button>
      <input type="range" min="0" max="${asc.length - 1}" value="${i}" style="width:40%;vertical-align:middle" id="m3pR">
      <button class="btn" data-go="${i + 1}" ${i < asc.length - 1 ? '' : 'disabled'}>Later ›</button> <button class="btn" data-go="x">Close</button></div></div>`,
      e => { const g = e.target.closest('[data-go]'); if (!g) return; if (g.dataset.go === 'x') closeModal(); else show(+g.dataset.go); });
    $('#m3pR').onchange = e => show(+e.target.value);
  };
  el.querySelectorAll('.mi-pics figure').forEach(im => im.onclick = () => show(asc.length - 1 - im.dataset.i));
}
function m3dItems() {        // the list rows, sorted once: database tags first, then model-only tags (only tags with a shape)
  const d = M3.data, items = [], seen = new Set(), has3d = i => d.tb[i][0] < 1e8, C = new Intl.Collator('en', { numeric: true }).compare;
  for (const e of MAPS.tags) { if (!(d.byKey.get(e.k) || []).some(has3d)) continue; seen.add(e.k); const us = [...e.units]; items.push({ e, name: e.tag, us, u: us[0] || 'none', n: e.acts.length }); }
  d.meta.tags.forEach((t, i) => { if (seen.has(t.k) || !has3d(i)) return; seen.add(t.k); items.push({ i, name: t.t, us: t.u ? [t.u] : [], u: t.u || 'none', n: 0 }); });
  return items.sort((x, y) => (x.u === 'none') - (y.u === 'none') || C(x.u, y.u) || C(x.name, y.name));
}
function m3dList() {
  const L = $('#m3List'); if (!L) return; const f = ($('#m3Q').value || '').trim(), all = $('#m3All').checked, d = M3.data; let h = '', g = null, n = 0;
  const items = M3.items || (M3.items = m3dItems());



  for (const it of items) {
    if (!all && M3.unit && !it.us.includes(M3.unit)) continue;
    if (f && !(mkey(it.name).includes(mkey(f)) || smartMatch(it.name + ' ' + it.us.join(' '), f))) continue;
    if (++n > 400) continue;                      // shortcut: only the first 400 rows are drawn (93 k tags made every click take seconds)
    if (it.u !== g) { g = it.u; h += `<div class="ml-g">${it.u === 'none' ? 'No unit' : 'Unit ' + esc(it.u)}</div>`; }
    const on = it.e ? MAPS.sel === it.e : (M3.sel === it.i && !MAPS.sel);
    h += `<div class="ml-r${on ? ' on' : ''}" ${it.e ? `data-k="${esc(it.e.k)}"` : `data-i="${it.i}"`}><b>${esc(it.name)}</b><span class="mut">${it.n || ''}</span></div>`;
  }
  m3dFocusUI(); $('#m3Cnt').textContent = n + ' tags'; L.innerHTML = (h && n > 400 ? h + `<div class="mut small" style="padding:10px">… ${n - 400} more — type to narrow the list or pick a unit.</div>` : h) || '<div class="mut small" style="padding:10px">No tag matches.</div>';
}

async function m3dPage(v, mode) {
  M3.mode = mode;
  $('#pgSub').textContent = mode === '2d' ? 'A 2D plan generated from the Navisworks model — tags, coordinates and database detail, no marking needed' : 'The Navisworks project as a block model — click any object to see its tag and database detail';
  v.innerHTML = `<div class="mp">
    <div class="mp-side">
      <div class="mp-srch"><input id="m3Q" autocomplete="off" placeholder="Search a tag …" spellcheck="false"></div>
      <div class="mp-lh"><b id="m3Cnt"></b><label class="mp-chk"><input type="checkbox" id="m3All"> all units</label></div>
      <div id="m3List" class="mp-list"></div>
    </div>
    <div class="mp-main">
      <div class="mp-bar"><select id="m3Units" title="Unit"><option value="">All units</option></select>
        ${mode === '2d' ? '' : '<div class="seg" id="m3View"><button data-v="persp" class="on">3D</button><button data-v="top">Top (plan)</button></div><button class="btn sm" id="m3Hand" title="Hand: drag moves the model instead of turning it">Hand</button>'}<button class="btn sm" id="m3Fit" title="Show everything (0, or double-click empty space)">Show all</button>
        <span class="mp-ink"><label class="mp-chk" title="Real shapes of the unit (loaded when you open a unit or a tag)"><input type="checkbox" id="m3Det" ${M3.detOn ? 'checked' : ''}> Full detail</label><span id="m3Stat" class="mut small"></span><label class="mp-chk" title="Colour every object by its PMS actual on the report date"><input type="checkbox" id="m3Prog" ${M3.colr ? 'checked' : ''}> <b>Progress</b></label><span id="m3Leg" class="m3leg${M3.colr ? '' : ' hidden'}"><i style="background:#29a84d"></i>Done 100%<i style="background:#2973e0"></i>In progress<i style="background:#f7c71a"></i>Not started<i style="background:#cdd0d4"></i>No PMS</span><label class="mp-chk"><input type="checkbox" class="m3l" data-i="0" checked> Equipment</label><label class="mp-chk"><input type="checkbox" class="m3l" data-i="2" checked> Structures</label><label class="mp-chk"><input type="checkbox" class="m3l" data-i="1" checked> Foundations</label><label class="mp-chk"><input type="checkbox" class="m3l" data-i="3" checked> Pipes</label></span></div>
      <div class="mp-vp" style="cursor:grab"><canvas id="m3cv" style="width:100%;height:100%;display:block"></canvas><canvas id="m3ov" style="position:absolute;left:0;top:0;width:100%;height:100%;pointer-events:none"></canvas><div id="m3Focus" class="m3focus hidden"><button id="m3FocBtn" class="btn" title="Fly to the selected tag and orbit around it (Esc releases)"></button><button id="m3FocOff" class="btn sm hidden" title="Free camera again (Esc)">Release</button><b id="m3FocTxt"></b></div><div id="m3Tip" class="m3tip hidden"></div><div id="m3Busy" class="mp-busy">loading the 3D model …</div></div>
    </div>
    <div class="mp-right"><div id="m3Info" class="mp-info"><div class="mut small" style="padding:10px">${mode === '2d' ? 'Drag to move · wheel to zoom · double-click an object to fly to it, empty space to show all · arrow keys move, + / − zoom, 0 shows all · click an object or pick a tag in the list. Tag names appear as you zoom in; the grid shows plant coordinates (E / N, metres).' : 'Drag to rotate · right-drag, middle-drag or Shift-drag to move · wheel zooms to the mouse · click an object to turn around it, double-click it to fly to it, double-click empty space to show all · arrow keys move (Shift: turn), + / − zoom, 0 shows all. <b>Top (plan)</b> gives an automatic 2D plan from the model.'}</div></div></div></div>`;
  try {
    await mapTags(); await m3dLoad();
    { const us = $('#m3Units'); if (us) { us.innerHTML = '<option value="">All units</option>' + M3.UN.map(u => `<option value="${esc(u)}">${/^\d+$/.test(u) ? 'Unit ' : ''}${esc(u)}</option>`).join(''); us.value = M3.unit; } }
    const cv = $('#m3cv'); m3dInit(cv); m3dStatUpload(); m3dResize();
    const all = Object.values(M3.data.ub).reduce((a, b) => [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.min(a[2], b[2]), Math.max(a[3], b[3]), Math.max(a[4], b[4]), Math.max(a[5], b[5])]);
    M3.all = all; m3dStop(); const c0 = M3.cam; if (mode === '2d') { c0.ortho = true; c0.pitch = 1.5; c0.yaw = 0; } else { c0.ortho = false; if (c0.pitch > 1.2) c0.pitch = 0.75; }
    m3dFly(all, mode === '2d');
    $('#m3Busy').classList.add('hidden');
  } catch (e) { $('#m3Busy').innerHTML = 'The 3D view could not start<br><small>' + esc(e && e.message || e) + '</small>'; return; }
  const cv = $('#m3cv'); let drag = null;
  new ResizeObserver(() => m3dResize()).observe(cv.parentElement);
  cv.addEventListener('webglcontextlost', e => {     // the graphics driver gave up (usually a too-big unit): say so, never a blank view
    e.preventDefault(); const u = M3.detOrder[M3.detOrder.length - 1]; if (u) M3.detFail[u] = 'graphics memory';
    M3.det = {}; M3.detOrder = []; M3.gl = null;
    const b = $('#m3Busy'); if (b) { b.innerHTML = `The graphics card ran out of memory${u ? ' on the full detail of unit ' + esc(u) : ''} — restarting the view …`; b.classList.remove('hidden'); }
  });
  cv.addEventListener('webglcontextrestored', () => {
    if (!$('#m3cv')) return; cv.width = 1; m3dInit(cv); m3dStatUpload(); m3dResize(); $('#m3Busy').classList.add('hidden');
    m3dStatus('full detail of that unit is off on this PC: not enough graphics memory'); m3dDraw(false);
  });
  cv.onmousedown = e => { m3dStop(); drag = { x: e.clientX, y: e.clientY, pan: e.button !== 0 || e.shiftKey || M3.mode === '2d' || M3.hand, moved: false }; M3.dragging = 1; e.preventDefault(); };
  window.onmousemove = e => {
    if (!$('#m3cv')) return;
    if (drag) {
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y; if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true; drag.x = e.clientX; drag.y = e.clientY;
      const now = performance.now(), dt = Math.max(8, now - (drag.t || now - 16)); drag.t = now; drag.vx = .7 * dx / dt + .3 * (drag.vx || 0); drag.vy = .7 * dy / dt + .3 * (drag.vy || 0);
      $('#m3Tip').classList.add('hidden'); m3dMove(dx, dy, drag.pan, 35);
    } else if (e.target === cv && !M3.anim) {
      clearTimeout(M3.hovT); const pos = { clientX: e.clientX, clientY: e.clientY };
      M3.hovT = setTimeout(() => { if (!$('#m3cv') || drag || M3.anim) return; m3dHover(pos); }, 90);
    }
  };
  const m3dHover = e => {
      const t = m3dPickAt(e), tip = $('#m3Tip');
      if (t !== M3.hov) { M3.hov = t; m3dDraw(false); }
      if (t >= 0) { const r = cv.parentElement.getBoundingClientRect(); const tg = M3.data.meta.tags[t]; tip.textContent = tg.t + (tg.u ? ' · Unit ' + tg.u : '') + ' · ' + (['Equipment', 'Foundation', 'Structure', 'Pipe'][M3.pickKind] || ''); tip.style.left = (e.clientX - r.left + 14) + 'px'; tip.style.top = (e.clientY - r.top + 14) + 'px'; tip.classList.remove('hidden'); } else tip.classList.add('hidden');
  };
  window.onmouseup = e => {
    if (!drag) return; const d = drag; drag = null; M3.dragging = 0; m3dRedraw();
    if (d.moved && performance.now() - d.t < 80) m3dMove(d.vx * 100, d.vy * 100, d.pan, 100);      // a flick keeps gliding
    if (!d.moved && e.target === cv) {
      const t = m3dPickAt(e); if (t < 0) return; const key = M3.data.meta.tags[t].k, ent = MAPS.tags.find(x => x.k === key);
      if (ent) m3dSelectTag(ent, false); else m3dSelectModelTag(t, M3.pickKind, false);
      { const bb = M3.sel >= 0 && M3.data.tb[M3.sel]; if (bb && bb[0] < 1e8) { if (M3.focus) m3dFly(bb, M3.cam.ortho); else m3dPivot(bb); } }
    
    }
  };
  cv.oncontextmenu = e => e.preventDefault();
  cv.onwheel = e => { e.preventDefault(); const r = cv.getBoundingClientRect(); m3dZoom(Math.exp(e.deltaY * 0.0012), e.clientX - r.left - r.width / 2, e.clientY - r.top - r.height / 2); };
  const m3dAll = () => m3dFly(M3.unit ? M3.data.ub[M3.unit] || M3.all : M3.all, M3.cam.ortho);
  cv.ondblclick = e => {
    const t = m3dPickAt(e), bb = t >= 0 && M3.sel >= 0 && M3.data.tb[M3.sel];
    if (bb && bb[0] < 1e8) return m3dFly(bb, M3.cam.ortho);
    M3.focus = false; M3.sel = -1; MAPS.sel = null; m3dList(); $('#m3Info').innerHTML = ''; m3dAll();
  };
  $('#m3Fit').onclick = m3dAll;
  $('#m3Units').onchange = e => { M3.unit = e.target.value; if (M3.unit) m3dEnsureUnit(M3.unit); m3dFly(M3.unit ? M3.data.ub[M3.unit] || M3.all : M3.all, M3.cam.ortho); m3dList(); };
  if ($('#m3View')) $('#m3View').onclick = e => { const b = e.target.closest('button'); if (b) m3dSetView(b.dataset.v); };
  if ($('#m3Hand')) { const b = $('#m3Hand'), set = () => { b.classList.toggle('on', !!M3.hand); cv.parentElement.style.cursor = M3.hand ? 'grab' : ''; }; b.onclick = () => { M3.hand = !M3.hand; if (M3.hand && M3.focus) m3dFocus(false); set(); }; set(); }
  $('#m3Det').onchange = e => {      // ticked: load the open unit, else the unit of the selected tag
    M3.detOn = e.target.checked; const tg = M3.data.meta.tags[M3.sel], u = M3.unit || (MAPS.sel && [...MAPS.sel.units].find(x => M3.UN.includes(x))) || (tg && tg.u);
    m3dStatus(''); if (M3.detOn) { if (u) m3dEnsureUnit(u); else m3dStatus('pick a unit or a tag'); } m3dDraw(false); };
  $('#m3Prog').onchange = async e => {
    M3.colr = e.target.checked; $('#m3Leg').classList.toggle('hidden', !M3.colr);
    if (M3.colr) { m3dStatus('reading the PMS …'); try { const r = await m3dProgress(); if (!$('#m3cv')) return; m3dStatUpload(); m3dStatus(`PMS ${jstr(r.d)}: ${r.c[3]} done · ${r.c[2]} in progress · ${r.c[1]} not started`); } catch (x) { m3dStatus((x && x.message || x)); } }
    else m3dStatus(''); m3dDraw(false);
  };
  if (M3.colr) $('#m3Prog').onchange({ target: $('#m3Prog') });
  $$('.m3l').forEach(c => c.onchange = () => { M3.show[+c.dataset.i] = c.checked ? 1 : 0; m3dDraw(false); });
  $('#m3FocBtn').onclick = () => m3dFocus(!M3.focus); $('#m3FocOff').onclick = () => m3dFocus(false);
  window.onkeydown = e => {       // arrows move, Shift + arrows turn, + / - zoom, 0 shows everything, Esc releases the focus
    if (!$('#m3cv') || e.ctrlKey || e.metaKey || e.altKey || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) return;
    const mv = { ArrowLeft: [1, 0], ArrowRight: [-1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }[e.key];
    if (e.key === 'Escape') { if (M3.focus) m3dFocus(false); return; }
    if (mv) { const s = e.shiftKey ? 45 : 90; m3dMove(mv[0] * s, mv[1] * s, !e.shiftKey, 100); }
    else if (e.key === '+' || e.key === '=') m3dZoom(1 / 1.35); else if (e.key === '-') m3dZoom(1.35); else if (e.key === '0') m3dAll(); else return;
    e.preventDefault();
  };
  $('#m3Q').oninput = m3dList; $('#m3All').onchange = m3dList;
  $('#m3List').onclick = e => { const r = e.target.closest('.ml-r'); if (!r) return; if (r.dataset.i) return m3dSelectModelTag(+r.dataset.i, -1, true); const t = MAPS.tags.find(x => x.k === r.dataset.k); if (t) m3dSelectTag(t, true); };
  m3dList(); if (MAPS.sel && M3.data.byKey.has(MAPS.sel.k)) m3dSelectTag(MAPS.sel, true);
}
page('m3d', '3D Model', '◇', 'Map', v => m3dPage(v, '3d'));
page('p2d', '2D Plan (from model)', '◇', 'Map', v => m3dPage(v, '2d'));
