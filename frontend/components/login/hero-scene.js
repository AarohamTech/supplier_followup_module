// Login hero: a dotted Earth that morphs into the Zanvar Group and Hariom logos
// (Earth → Zanvar → Earth → Hariom …), each turning slowly while it shows, over a soft
// aurora. Three.js, decorative only — it never touches the sign-in form or any data.
//
// Usage (client only):  const hero = await startLoginHero({ canvas, stage, accentEl, tone, signal });
//                        hero?.setTone("blue" | "red");  hero?.dispose();
import * as THREE from "three";

export async function startLoginHero({ canvas, stage, accentEl, tone = "red", signal }) {
  if (signal?.aborted) return null;
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const cleanups = [];
  let toneTarget = tone === "blue" ? 0 : 1;   // 0 = Enterprise blue, 1 = Hariom Tech red
  /* ───────── Palettes: Harmony red and Enterprise blue, blended by uMix (0 = blue, 1 = red) ───────── */
  const PAL = `
    const vec3 cCrimson = vec3(0.56, 0.035, 0.11);
    const vec3 cRed     = vec3(0.88, 0.11, 0.18);
    const vec3 cOrange  = vec3(0.98, 0.42, 0.14);
    const vec3 cWhite   = vec3(1.0, 0.93, 0.86);
    const vec3 bDeep    = vec3(0.03, 0.09, 0.34);
    const vec3 bBlue    = vec3(0.10, 0.36, 0.96);
    const vec3 bCyan    = vec3(0.36, 0.74, 1.0);
    const vec3 bWhite   = vec3(0.86, 0.94, 1.0);
    vec3 tone(float h, float lift, float m){
      vec3 b = mix(bDeep, bBlue, smoothstep(0.1, 0.55, h)); b = mix(b, bCyan, smoothstep(0.5, 0.95, h + lift));
      vec3 r = mix(cCrimson, cRed, smoothstep(0.15, 0.6, h)); r = mix(r, cOrange, smoothstep(0.55, 0.95, h + lift));
      return mix(b, r, m);
    }
    vec3 hiTone(float m){ return mix(bWhite, cWhite, m); }
  `;

  /* ───────── GLSL: 3D simplex noise (Ashima / Stefan Gustavson, MIT) ───────── */
  const NOISE = `
    vec3 mod289(vec3 x){return x-floor(x*(1.0/289.0))*289.0;}
    vec4 mod289(vec4 x){return x-floor(x*(1.0/289.0))*289.0;}
    vec4 permute(vec4 x){return mod289(((x*34.0)+1.0)*x);}
    vec4 taylorInvSqrt(vec4 r){return 1.79284291400159-0.85373472095314*r;}
    float snoise(vec3 v){
      const vec2 C=vec2(1.0/6.0,1.0/3.0); const vec4 D=vec4(0.0,0.5,1.0,2.0);
      vec3 i=floor(v+dot(v,C.yyy)); vec3 x0=v-i+dot(i,C.xxx);
      vec3 g=step(x0.yzx,x0.xyz); vec3 l=1.0-g; vec3 i1=min(g.xyz,l.zxy); vec3 i2=max(g.xyz,l.zxy);
      vec3 x1=x0-i1+C.xxx; vec3 x2=x0-i2+C.yyy; vec3 x3=x0-D.yyy;
      i=mod289(i);
      vec4 p=permute(permute(permute(i.z+vec4(0.0,i1.z,i2.z,1.0))+i.y+vec4(0.0,i1.y,i2.y,1.0))+i.x+vec4(0.0,i1.x,i2.x,1.0));
      float n_=0.142857142857; vec3 ns=n_*D.wyz-D.xzx;
      vec4 j=p-49.0*floor(p*ns.z*ns.z);
      vec4 x_=floor(j*ns.z); vec4 y_=floor(j-7.0*x_);
      vec4 x=x_*ns.x+ns.yyyy; vec4 y=y_*ns.x+ns.yyyy; vec4 h=1.0-abs(x)-abs(y);
      vec4 b0=vec4(x.xy,y.xy); vec4 b1=vec4(x.zw,y.zw);
      vec4 s0=floor(b0)*2.0+1.0; vec4 s1=floor(b1)*2.0+1.0; vec4 sh=-step(h,vec4(0.0));
      vec4 a0=b0.xzyw+s0.xzyw*sh.xxyy; vec4 a1=b1.xzyw+s1.xzyw*sh.zzww;
      vec3 p0=vec3(a0.xy,h.x); vec3 p1=vec3(a0.zw,h.y); vec3 p2=vec3(a1.xy,h.z); vec3 p3=vec3(a1.zw,h.w);
      vec4 norm=taylorInvSqrt(vec4(dot(p0,p0),dot(p1,p1),dot(p2,p2),dot(p3,p3)));
      p0*=norm.x;p1*=norm.y;p2*=norm.z;p3*=norm.w;
      vec4 m=max(0.6-vec4(dot(x0,x0),dot(x1,x1),dot(x2,x2),dot(x3,x3)),0.0); m=m*m;
      return 42.0*dot(m*m,vec4(dot(p0,x0),dot(p1,x1),dot(p2,x2),dot(p3,x3)));
    }
    vec3 snoise3(vec3 p){ return vec3(snoise(p), snoise(p+vec3(31.4,17.1,-9.2)), snoise(p+vec3(-21.7,8.3,44.5))); }
  `;

  const SOFT_POINT_FRAG = `
    varying vec3 vCol; varying float vA;
    void main(){
      vec2 c = gl_PointCoord - 0.5; float d = dot(c, c);
      if (d > 0.25) discard;
      gl_FragColor = vec4(vCol, exp(-d * 16.0) * vA);
    }
  `;


  /* ───────── Device-adaptive quality ───────── */
  const cores = navigator.hardwareConcurrency || 4, mem = navigator.deviceMemory || 4;
  let tier = cores >= 8 && mem >= 8 ? 2 : cores >= 4 ? 1 : 0;
  if (matchMedia("(pointer: coarse)").matches) tier = Math.min(tier, 1);
  const pick = (lo, mid, hi) => [lo, mid, hi][tier];
  const maxDPR = pick(1.25, 1.6, 2);
  let qScale = 1;

  // throws if WebGL is unavailable; the caller keeps the static CSS backdrop in that case
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: tier < 2, alpha: false, powerPreference: "high-performance" });
  renderer.setClearColor(0x06080d, 1);
  const camera = new THREE.PerspectiveCamera(35, 1, 0.1, 100);
  camera.position.set(0, 0, 8);
  const target = new THREE.Vector3(0, 0.25, 0);
  const scene = new THREE.Scene();

  /* Uniforms shared by every material (same objects, so one write updates all) */
  const G = { uTime: { value: 0 }, uPR: { value: 1 }, uMix: { value: toneTarget } };

  /* ───────── Mouse parallax (smoothed) ───────── */
  const mouse = { x: 0, y: 0, sx: 0, sy: 0 };
  const onMove = (e) => {
    const r = stage.getBoundingClientRect();
    mouse.x = ((e.clientX - r.left) / r.width) * 2 - 1;
    mouse.y = -(((e.clientY - r.top) / r.height) * 2 - 1);
  };
  const onLeave = () => { mouse.x = 0; mouse.y = 0; };
  stage.addEventListener("pointermove", onMove);
  stage.addEventListener("pointerleave", onLeave);
  cleanups.push(() => { stage.removeEventListener("pointermove", onMove); stage.removeEventListener("pointerleave", onLeave); });

  const disposeAll = () => {
    cleanups.forEach((f) => f());
    scene.traverse((o) => { o.geometry?.dispose(); o.material?.dispose(); });
    renderer.dispose();
  };

  /* ════════════════ Earth land mask (coarse continents, rasterised once) ════════════════ */
  const LAND = [
    [-168,66,-162,70,-150,71,-140,70,-125,70,-110,73,-95,72,-85,70,-80,73,-62,67,-64,60,-56,53,-60,47,-66,45,-70,42,-74,40,-76,35,-81,31,-80,25,-82,27,-84,30,-90,29,-97,27,-97,21,-91,19,-87,21,-88,16,-84,15,-83,10,-78,9,-80,7,-86,11,-92,15,-96,16,-105,20,-109,25,-113,30,-117,33,-121,35,-124,40,-124,47,-128,51,-133,56,-140,60,-147,61,-153,59,-158,57,-162,59,-165,62],
    [-120,74,-80,74,-70,80,-90,82,-120,78],
    [-55,60,-43,60,-38,66,-22,70,-20,76,-18,80,-30,83,-50,82,-62,81,-70,78,-58,75,-54,70],
    [-24,64,-14,64,-14,66,-22,66],
    [-80,8,-77,9,-72,12,-63,11,-58,7,-52,5,-50,0,-44,-2,-35,-5,-35,-9,-39,-15,-40,-22,-45,-24,-48,-26,-49,-29,-53,-34,-57,-36,-58,-38,-62,-39,-65,-42,-65,-46,-68,-50,-69,-52,-66,-55,-71,-54,-75,-50,-74,-44,-73,-37,-71,-30,-70,-18,-75,-15,-78,-10,-81,-6,-80,-1,-78,2,-77,4],
    [-9,37,-9,43,-2,44,-4,48,2,51,8,54,8,57,5,59,5,62,12,66,18,70,28,71,40,68,55,70,70,73,80,73,100,78,115,74,140,72,160,70,180,68,180,64,170,60,163,57,156,51,155,59,143,59,137,54,140,48,135,43,130,42,129,35,126,35,126,38,122,40,119,37,122,31,120,26,116,23,110,21,106,19,108,15,109,11,105,9,103,10,100,13,100,8,103,1,100,3,98,8,98,16,94,17,92,22,88,22,85,20,80,15,80,10,77,8,73,16,72,21,67,24,62,25,57,26,56,27,52,28,48,30,50,26,52,24,56,26,58,23,59,22,55,17,52,16,44,12,43,14,39,21,35,28,34,31,35,36,30,36,27,37,26,40,23,40,22,37,20,40,19,42,13,45,12,44,16,41,18,40,15,38,12,38,10,44,7,44,3,43,3,42,0,39,-1,37,-5,36],
    [-17,21,-13,28,-9,33,-5,36,3,37,10,37,11,33,20,31,25,32,32,31,34,28,38,20,43,12,51,12,50,8,44,0,40,-5,40,-11,36,-20,35,-25,32,-29,27,-34,20,-35,18,-32,15,-27,12,-18,13,-10,9,-1,10,4,5,5,-5,5,-8,4,-13,8,-17,14],
    [44,-16,50,-15,50,-25,45,-25],
    [114,-22,122,-18,130,-12,137,-12,142,-11,146,-19,153,-26,151,-34,146,-39,140,-38,135,-35,131,-31,124,-34,115,-34,113,-26],
    [130,31,135,34,140,36,142,40,141,45,144,44,141,41,140,35,133,33],
    [-5,50,1,51,0,53,-3,56,-5,58,-6,56,-3,54,-5,52],
    [109,1,117,7,119,1,116,-4,110,-3],
    [95,5,98,4,104,-2,106,-6,102,-5,97,1],
    [105,-6,114,-7,114,-8,106,-7.5],
    [131,-1,141,-3,150,-10,141,-9,135,-4],
    [172,-35,178,-38,174,-41,167,-46,171,-44],
    [80,10,82,8,81,6,80,7],
    [120,18,122,18,126,7,122,7,120,12],
    [-180,-90,-180,-72,-120,-73,-60,-64,-40,-78,0,-70,60,-67,120,-66,180,-70,180,-90],
  ];
  const WATER = [
    [-95,58,-88,56,-80,52,-78,58,-82,63,-88,64,-94,61],   // Hudson Bay
    [28,42,41,41,41,43,36,45,30,46],                       // Black Sea
    [47,45,52,47,54,41,53,37,49,38,47,42],                 // Caspian
  ];
  function landMask() {
    const W = 720, H = 360, c = document.createElement("canvas"); c.width = W; c.height = H;
    const x = c.getContext("2d", { willReadFrequently: true });
    const draw = (poly) => { x.beginPath(); for (let i = 0; i < poly.length; i += 2) { const px = (poly[i] + 180) / 360 * W, py = (90 - poly[i + 1]) / 180 * H; i ? x.lineTo(px, py) : x.moveTo(px, py); } x.closePath(); x.fill(); };
    x.fillStyle = "#fff"; LAND.forEach(draw);
    x.globalCompositeOperation = "destination-out"; WATER.forEach(draw);
    const d = x.getImageData(0, 0, W, H).data;
    return (lon, lat) => {
      const px = Math.min(W - 1, Math.max(0, Math.floor((lon + 180) / 360 * W)));
      const py = Math.min(H - 1, Math.max(0, Math.floor((90 - lat) / 180 * H)));
      return d[(py * W + px) * 4 + 3] > 127;
    };
  }

  /* ───────── Choreography: Earth (hold) → morph → Harmony mark (hold) → morph → … ─────────
     The globe spins only while it is visible; its angle resets while the mark is on screen
     (invisible), so every Earth → mark morph starts from the same orientation and the
     particles can be paired for a clean, non-crossing sweep. */
  const LOGO_SPIN_RATE = Math.PI / 16;   // rad/s — one full turn every 32 s
  const HOLD_E = 3.0, HOLD_L = 4.0, TRANS = 2.0, CYCLE = HOLD_E + TRANS + HOLD_L + TRANS, OFFSET = 2.0;
  const COIN = ["zanvar", "hariom"];   // the spinning coin: Zanvar Group on the front, Hariom on the back
  const SPIN0 = 2.52, SPIN_RATE = 0.09;   // opens with South Asia rotating into view
  const EARTH_START = HOLD_E + TRANS + HOLD_L;
  const loopT = (t) => ((t + OFFSET) % CYCLE + CYCLE) % CYCLE;
  function spinAt(t) { const l = loopT(t); return SPIN0 + SPIN_RATE * (l >= EARTH_START ? l - EARTH_START : l + TRANS); }
  const SPIN_PAIR = SPIN0 + SPIN_RATE * (TRANS + HOLD_E + TRANS * 0.5);

  /* ════════════════ Brand marks → particle fields ════════════════
     Each mark is rasterised (from its PNG or drawn on a canvas) and sampled into one
     point per particle. Every point carries a class: 0 = brand colour, 1 = highlight (silver / white). */
  async function imageData(src) {
    const img = new Image(); img.src = src; await img.decode();
    const W = img.naturalWidth, H = img.naturalHeight, c = document.createElement("canvas"); c.width = W; c.height = H;
    const x = c.getContext("2d", { willReadFrequently: true }); x.drawImage(img, 0, 0);
    return { d: x.getImageData(0, 0, W, H).data, W, H };
  }
  function canvasData(W, H, draw) {
    const c = document.createElement("canvas"); c.width = W; c.height = H;
    const x = c.getContext("2d", { willReadFrequently: true }); draw(x);
    return { d: x.getImageData(0, 0, W, H).data, W, H };
  }
  // pass(i) → pixel belongs to the mark; cls(i) → 0 | 1. half = half of the larger side, in world units.
  // Returns N points spread across the artwork (one per particle), like the original formation.
  function gridDots({ W, H }, pass, cls, half, N) {
    let x0 = W, x1 = 0, y0 = H, y1 = 0, count = 0;
    for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) if (pass(y * W + x)) { count++; if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
    if (count < 100) return null;
    const s = half / (Math.max(x1 - x0, y1 - y0) / 2), cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
    const px = new Int32Array(count); let n = 0;
    for (let i = 0; i < W * H; i++) if (pass(i)) px[n++] = i;
    const out = new Float32Array(N * 3);
    for (let k = 0; k < N; k++) {
      const i = px[Math.floor(Math.random() * n)], x = i % W + Math.random() - 0.5, y = ((i / W) | 0) + Math.random() - 0.5;
      out[k * 3] = (x - cx) * s; out[k * 3 + 1] = -(y - cy) * s; out[k * 3 + 2] = cls(i);
    }
    return out;
  }

  async function loadMarks(N) {
    const marks = {};
    const orange = (d, i) => d[i * 4 + 3] > 110 && d[i * 4] - d[i * 4 + 2] > 70 && d[i * 4] > 150;

    // Hariom — orange artwork, with the outer rounded border removed (flood-filled from its top edge)
    try {
      const im = await imageData("/brand/hariom-mark.png"), { d, W, H } = im, ring = new Uint8Array(W * H);
      let start = -1;
      for (let y = 0; y < H && start < 0; y++) if (orange(d, y * W + (W >> 1))) start = y * W + (W >> 1);
      if (start >= 0) {
        const st = [start]; ring[start] = 1;
        while (st.length) {
          const i = st.pop(), x = i % W, y = (i / W) | 0;
          for (const j of [x > 0 ? i - 1 : -1, x < W - 1 ? i + 1 : -1, y > 0 ? i - W : -1, y < H - 1 ? i + W : -1])
            if (j >= 0 && !ring[j] && orange(d, j)) { ring[j] = 1; st.push(j); }
        }
      }
      marks.hariom = gridDots(im, (i) => orange(d, i) && !ring[i], () => 0, 1.39, N);
    } catch (e) {}

    // Zanvar — silver Z (highlight) on a lighter red square, with ZANVAR GROUP beneath
    try {
      const im = await imageData("/zanvar-logo.png"), { d, W, H } = im;
      const red = (i) => d[i * 4 + 3] > 110 && d[i * 4] > 170 && d[i * 4 + 1] < 70 && d[i * 4 + 2] < 80;
      let rx0 = W, rx1 = 0, ry0 = H, ry1 = 0;
      for (let i = 0; i < W * H; i++) if (red(i)) { const x = i % W, y = (i / W) | 0; if (x < rx0) rx0 = x; if (x > rx1) rx1 = x; if (y < ry0) ry0 = y; if (y > ry1) ry1 = y; }
      const inSq = (x, y) => x >= rx0 && x <= rx1 && y >= ry0 && y <= ry1;
      const textTop = ry1 + Math.round(H * 0.025), textBot = ry1 + Math.round(H * 0.13);
      const dark = (i) => d[i * 4 + 3] > 110 && d[i * 4] < 110 && d[i * 4 + 1] < 110 && d[i * 4 + 2] < 110;
      const isZ = (i) => { const x = i % W, y = (i / W) | 0; return inSq(x, y) && x > rx0 + 3 && x < rx1 - 3 && y > ry0 + 3 && y < ry1 - 3 && !red(i) && d[i * 4 + 3] > 110; };
      const isText = (i) => { const x = i % W, y = (i / W) | 0; return y >= textTop && y <= textBot && x >= rx0 - 8 && x <= rx1 + 8 && dark(i); };
      const isSq = (i) => { const x = i % W, y = (i / W) | 0; return red(i) && ((x * 7 + y * 13) % 9 < 6); };   // lighter red field
      marks.zanvar = gridDots(im, (i) => isZ(i) || isText(i) || isSq(i), (i) => (isZ(i) || isText(i) ? 1 : 0), 1.39, N);
    } catch (e) {}

    // Harmony — rounded square + six struts (fallback only, if neither logo image can be read)
    const hm = canvasData(512, 512, (x) => {
      x.strokeStyle = "#fff"; x.lineCap = "round"; x.lineJoin = "round";
      x.lineWidth = 32; x.beginPath(); x.roundRect(64, 64, 384, 384, 92); x.stroke();
      x.lineWidth = 26; x.stroke(new Path2D("M135 134 L135 394 M378 134 L378 394 M135 394 L256 108 M378 394 L256 108 M135 134 L378 394 M378 134 L135 394"));
    });
    marks.harmony = gridDots(hm, (i) => hm.d[i * 4 + 3] > 120, () => 0, 1.39, N);
    return marks;
  }

  /* Rotation used for the Earth in the shader, mirrored in JS (rotY → rotZ → rotX). */
  function earthView(x, y, z, spin) {
    const ca = Math.cos(spin), sa = Math.sin(spin), cz = Math.cos(-0.38), sz = Math.sin(-0.38), cx = Math.cos(0.30), sx = Math.sin(0.30);
    [x, z] = [ca * x + sa * z, -sa * x + ca * z];
    [x, y] = [cz * x - sz * y, sz * x + cz * y];
    [y, z] = [cx * y - sx * z, sx * y + cx * z];
    return [x, y, z];
  }

  /* ════════════════ Formation: dotted Earth ⇄ logo (Hariom or Harmony) ════════════════
     Every particle has one Earth home and one home in each logo. The morph sweeps across
     the mark diagonally; each particle eases (quintic) along a soft arc toward the viewer. */
  const N_PARTICLES = pick(18000, 32000, 52000);
  function buildFormation(marks) {
    const N = N_PARTICLES, R0 = 1.5;
    const aE = new Float32Array(N * 3), aR = new Float32Array(N * 4), aK = new Float32Array(N);
    const rnd = Math.random, TAU = Math.PI * 2, gauss = () => (rnd() + rnd() + rnd() - 1.5) / 1.5;

    // Earth: land dots on a Fibonacci lattice (crisp, evenly spaced)
    const isLand = landMask(), M = Math.round(pick(9000, 14000, 20000) / 0.29), GA = Math.PI * (3 - Math.sqrt(5)), dots = [];
    for (let i = 0; i < M; i++) {
      const y = 1 - 2 * (i + 0.5) / M, r = Math.sqrt(1 - y * y), ph = i * GA, x = Math.cos(ph) * r, z = Math.sin(ph) * r;
      if (isLand(Math.atan2(-z, x) * 180 / Math.PI, Math.asin(y) * 180 / Math.PI)) dots.push(x, y, z);
    }
    const D = dots.length / 3, nLand = Math.floor(N * 0.6), nOcean = Math.floor(N * 0.2);
    for (let i = 0; i < N; i++) {
      if (i < nLand) {
        const j = (i % D) * 3, r = R0 * (1 + gauss() * 0.004), jt = 0.005;
        aE.set([(dots[j] + gauss() * jt) * r, (dots[j + 1] + gauss() * jt) * r, (dots[j + 2] + gauss() * jt) * r], i * 3); aK[i] = 0;
      } else if (i < nLand + nOcean) {
        const u = rnd() * 2 - 1, th = rnd() * TAU, s = Math.sqrt(1 - u * u), r = R0 * 0.995;
        aE.set([Math.cos(th) * s * r, u * r, Math.sin(th) * s * r], i * 3); aK[i] = 1;
      } else if (rnd() < 0.72) {
        const u = rnd() * 2 - 1, th = rnd() * TAU, s = Math.sqrt(1 - u * u), r = R0 * (1.03 + rnd() * rnd() * 0.13);
        aE.set([Math.cos(th) * s * r, u * r, Math.sin(th) * s * r], i * 3); aK[i] = 2;
      } else {
        const th = rnd() * TAU, r = R0 * 1.34 + gauss() * 0.012;
        aE.set([Math.cos(th) * r, gauss() * 0.01, Math.sin(th) * r], i * 3); aK[i] = 3;
      }
      aR.set([rnd(), rnd(), rnd(), rnd()], i * 4);
    }

    // Earth as it looks mid-morph (used to pair particles with logo points)
    const EX = new Float32Array(N), EY = new Float32Array(N);
    for (let i = 0; i < N; i++) { const v = earthView(aE[i * 3], aE[i * 3 + 1], aE[i * 3 + 2], SPIN_PAIR); EX[i] = v[0]; EY[i] = v[1]; }
    const idx = () => Array.from({ length: N }, (_, i) => i);
    const eo = idx().sort((a, b) => EY[a] - EY[b]), BANDS = 64, bs = Math.ceil(N / BANDS);
    for (let b = 0; b < N; b += bs) { const e = eo.slice(b, b + bs).sort((p, q) => EX[p] - EX[q]); for (let k = 0; k < e.length; k++) eo[b + k] = e[k]; }

    // Per-mark layouts: one artwork point per particle,
    // then are paired with Earth particles by rank (height bands, then x) so nothing crosses.
    const layouts = {};
    // the coin's logos; if neither PNG could be read (e.g. the page opened straight from disk,
    // where browsers block reading image pixels) fall back to the drawn mark rather than crash
    const WANT = COIN.some((k) => marks[k]) ? COIN : ["harmony"];
    for (const [key, dots] of Object.entries(marks)) {
      if (!dots || !WANT.includes(key)) continue;
      const nd = dots.length / 3, P = new Float32Array(N * 4);
      for (let i = 0; i < N; i++) { const j = (i % nd) * 3; P.set([dots[j], dots[j + 1], (rnd() * 2 - 1) * 0.07, dots[j + 2]], i * 4); }
      const lo = idx().sort((a, b) => P[a * 4 + 1] - P[b * 4 + 1]);
      for (let b = 0; b < N; b += bs) { const l = lo.slice(b, b + bs).sort((p, q) => P[p * 4] - P[q * 4]); for (let k = 0; k < l.length; k++) lo[b + k] = l[k]; }
      const L = new Float32Array(N * 4), Dl = new Float32Array(N);
      for (let r = 0; r < N; r++) {
        const sI = eo[r], t = lo[r] * 4, lx = P[t], ly = P[t + 1];
        L.set([lx, ly, P[t + 2], P[t + 3]], sI * 4);
        Dl[sI] = 0.72 * Math.min(1, Math.max(0, ((lx + 1.9) / 3.8) * 0.6 + ((1.9 - ly) / 3.8) * 0.4)) + 0.28 * aR[sI * 4 + 1]; // diagonal sweep
      }
      layouts[key] = { L, D: Dl };
    }
    // Coin: a front face and a back face. Back-face layouts are stored turned half a revolution
    // (x and z mirrored) so they read correctly once the coin has spun 180°. Whichever face is
    // turned away gets the next logo loaded, so the logo changes every half turn.
    const keys = WANT.filter((k) => layouts[k]);
    for (const k of keys) {
      const LB = new Float32Array(layouts[k].L);
      for (let i = 0; i < N; i++) { LB[i * 4] = -LB[i * 4]; LB[i * 4 + 2] = -LB[i * 4 + 2]; }
      layouts[k].LB = LB;
    }
    const first = layouts[keys[0]], second = layouts[keys[1] || keys[0]];
    const attrL = new THREE.BufferAttribute(new Float32Array(first.L), 4), attrD = new THREE.BufferAttribute(new Float32Array(first.D), 1);
    const attrLB = new THREE.BufferAttribute(new Float32Array(second.LB), 4);
    for (const a of [attrL, attrLB, attrD]) a.setUsage(THREE.DynamicDrawUsage);

    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(aE, 3));
    g.setAttribute("aE", new THREE.BufferAttribute(aE, 3));
    g.setAttribute("aL", attrL);
    g.setAttribute("aLB", attrLB);
    g.setAttribute("aD", attrD);
    g.setAttribute("aR", new THREE.BufferAttribute(aR, 4));
    g.setAttribute("aK", new THREE.BufferAttribute(aK, 1));
    const mat = new THREE.ShaderMaterial({
      uniforms: { ...G, uShape: { value: 1 }, uSpin: { value: 0 }, uAuto: { value: 1 }, uLogoRot: { value: 0 }, uGlint: { value: 0 }, uWarmF: { value: 0 }, uWarmB: { value: 1 }, uSize: { value: pick(3.0, 2.5, 2.15) } },
      vertexShader: `
        attribute vec3 aE; attribute vec4 aL, aLB, aR; attribute float aK, aD;
        uniform float uTime, uPR, uMix, uShape, uSpin, uAuto, uLogoRot, uGlint, uWarmF, uWarmB, uSize;
        varying vec3 vCol; varying float vA;
        ${NOISE} ${PAL}
        mat3 rotY(float a){ float c = cos(a), s = sin(a); return mat3(c, 0.0, -s, 0.0, 1.0, 0.0, s, 0.0, c); }
        mat3 rotX(float a){ float c = cos(a), s = sin(a); return mat3(1.0, 0.0, 0.0, 0.0, c, s, 0.0, -s, c); }
        mat3 rotZ(float a){ float c = cos(a), s = sin(a); return mat3(c, s, 0.0, -s, c, 0.0, 0.0, 0.0, 1.0); }
        void main(){
          bool ring = aK > 2.5;
          vec3 e = rotX(0.30) * rotZ(-0.38) * (ring ? rotY(uTime * 0.05) * aE : rotY(uSpin) * aE);
          // logo home (Hariom or Harmony); sparkles drift in depth in front of / behind the mark
          // coin: front face (Zanvar) while it faces us, back face (Hariom) past each quarter turn
          float flip = smoothstep(0.2, -0.2, cos(uLogoRot));
          vec4 Ls = mix(aL, aLB, flip);
          vec3 Lr = Ls.xyz;
          float dly = aD, hiCls = Ls.w;
          float isSpark = step(0.972, aR.z);
          float drift = sin(uTime * (0.25 + aR.x * 0.3) + aR.y * 40.0);
          Lr += isSpark * vec3((aR.y - 0.5) * 0.16, (aR.w - 0.5) * 0.16 + drift * 0.03, (aR.x - 0.5) * 1.1 + drift * 0.08);
          vec3 L = rotY(uLogoRot) * Lr;
          const float S = 0.5;
          float k = clamp((uShape - dly * S) / (1.0 - S), 0.0, 1.0);
          k = k * k * k * (k * (k * 6.0 - 15.0) + 10.0);               // quintic ease
          float arc = sin(3.14159 * k);
          vec3 mid = (e + L) * 0.5;
          vec3 p = mix(e, L, k);
          p += (normalize(mid + vec3(1e-4)) * 0.16 + vec3(0.0, 0.0, 0.35)) * arc;   // swell toward the viewer
          p += snoise3(mid * 0.45 + vec3(0.0, 0.0, uTime * 0.05)) * 0.22 * arc;      // slow fluid swirl
          p += snoise3(p * 1.6 + uTime * 0.1) * 0.01;                               // faint breathing
          vec4 mv = modelViewMatrix * vec4(p, 1.0);
          gl_Position = projectionMatrix * mv;

          float land = 1.0 - step(0.5, aK), ocean = step(0.5, aK) * (1.0 - step(1.5, aK));
          float atm = step(1.5, aK) * (1.0 - step(2.5, aK)), orb = step(2.5, aK);
          float face = smoothstep(-0.6, 0.35, e.z / 1.5);
          float eA = land * (0.5 + 0.45 * aR.w) * mix(0.1, 1.0, face) + ocean * 0.1 * mix(0.15, 1.0, face) + atm * 0.085 + orb * 0.2 * mix(0.25, 1.0, face);
          float eS = land * 0.95 + ocean * 0.65 + atm * 0.75 + orb * 0.7;
          float facing = abs(cos(uLogoRot));
          float lA = (0.42 + 0.5 * aR.w) * mix(1.0, 0.62 + 0.38 * facing, uGlint);
          float glint = 0.0;   // no flash: the logo rests square-on at both ends of its half turn
          float tw = 0.5 + 0.5 * sin(uTime * 1.3 + aR.y * 50.0);
          float spark = isSpark * mix(step(0.988, aR.z) * tw, 0.35 + 0.65 * tw, k);   // in the logo, sparkles twinkle with depth
          gl_PointSize = uSize * (0.55 + aR.y) * mix(eS, 1.0, k) * (1.0 + spark * 1.3) * uPR * (7.0 / -mv.z);

          float h = 0.5 + 0.5 * snoise(p * 0.55 + uTime * 0.04);
          float m = mix(uMix, smoothstep(0.15, 0.85, k), uAuto);
          vec3 col = tone(h + land * 0.12 * (1.0 - k), p.y * 0.14 + atm * 0.4, m);
          vec3 warm = mix(vec3(0.82, 0.24, 0.06), vec3(1.0, 0.55, 0.2), smoothstep(0.2, 0.85, h + p.y * 0.1));   // Hariom orange
          col = mix(col, warm, mix(uWarmF, uWarmB, flip) * m * k);   // the Hariom face takes its orange in Hariom Tech colours
          col = mix(col, hiTone(m) * 0.92, hiCls * k * 0.85);   // silver / white parts of a mark
          col = mix(col, hiTone(m), arc * 0.2 * aR.w + spark * 0.75 + glint * k * 0.35 * aR.w);
          vCol = col;
          vA = mix(eA, lA, k) * smoothstep(13.0, 5.5, -mv.z) * (1.0 + arc * 0.25);
        }`,
      fragmentShader: SOFT_POINT_FRAG,
      transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
    });
    const pts = new THREE.Points(g, mat); pts.frustumCulled = false;
    const group = new THREE.Group(); group.add(pts); group.position.y = 0.9; group.scale.setScalar(0.72);
    group.add(buildRoutes(R0, mat.uniforms));
    // put logo keys on the two faces; only the face turned away is ever changed
    const faces = { F: keys[0], B: keys[1] || keys[0] };
    const setFaces = (fk, bk) => {
      if (layouts[fk] && fk !== faces.F) {
        faces.F = fk; attrL.array.set(layouts[fk].L); attrD.array.set(layouts[fk].D);
        attrL.needsUpdate = true; attrD.needsUpdate = true;
      }
      if (layouts[bk] && bk !== faces.B) { faces.B = bk; attrLB.array.set(layouts[bk].LB); attrLB.needsUpdate = true; }
      mat.uniforms.uWarmF.value = faces.F === "hariom" ? 1 : 0;
      mat.uniforms.uWarmB.value = faces.B === "hariom" ? 1 : 0;
    };
    setFaces(faces.F, faces.B);
    return { group, mat, setFaces, keys };
  }

  /* ════════════════ Supply-chain routes on the globe ════════════════
     Great-circle arcs between ports and manufacturing hubs, lifted off the surface,
     with shipments (light pulses) travelling along them. They ride the globe's spin
     and fade out as the logo forms. */
  function buildRoutes(R0, U) {
    const HUB = {
      pune: [73.9, 18.5], mumbai: [72.9, 19.1], delhi: [77.2, 28.6], chennai: [80.3, 13.1], kolkata: [88.4, 22.6],
      dubai: [55.3, 25.3], singapore: [103.8, 1.35], shanghai: [121.5, 31.2], shenzhen: [114.1, 22.5], tokyo: [139.7, 35.7],
      busan: [129.0, 35.1], rotterdam: [4.5, 51.9], hamburg: [10.0, 53.5], london: [-0.1, 51.5], istanbul: [29.0, 41.0],
      newyork: [-74.0, 40.7], losangeles: [-118.2, 34.0], houston: [-95.4, 29.8], mexico: [-99.1, 19.4], saopaulo: [-46.6, -23.5],
      johannesburg: [28.0, -26.2], nairobi: [36.8, -1.3], sydney: [151.2, -33.9], jakarta: [106.8, -6.2],
    };
    const ROUTES = [
      ["pune", "mumbai"], ["pune", "delhi"], ["pune", "chennai"], ["pune", "kolkata"], ["pune", "dubai"], ["pune", "singapore"],
      ["mumbai", "rotterdam"], ["mumbai", "johannesburg"], ["delhi", "shanghai"], ["chennai", "singapore"], ["kolkata", "shenzhen"],
      ["singapore", "shanghai"], ["singapore", "sydney"], ["singapore", "jakarta"], ["shanghai", "tokyo"], ["shanghai", "busan"],
      ["shanghai", "losangeles"], ["shenzhen", "losangeles"], ["tokyo", "losangeles"], ["dubai", "rotterdam"], ["dubai", "istanbul"],
      ["dubai", "nairobi"], ["istanbul", "hamburg"], ["rotterdam", "newyork"], ["hamburg", "newyork"], ["london", "newyork"],
      ["newyork", "houston"], ["houston", "mexico"], ["losangeles", "mexico"], ["newyork", "saopaulo"], ["johannesburg", "saopaulo"],
      ["rotterdam", "london"], ["sydney", "losangeles"],
    ];
    const v3 = ([lon, lat]) => { const a = lon * Math.PI / 180, b = lat * Math.PI / 180; return [Math.cos(b) * Math.cos(a), Math.sin(b), -Math.cos(b) * Math.sin(a)]; };
    const SEG = 56, pos = [], au = [], seed = [];
    ROUTES.forEach(([a, b], ri) => {
      const A = v3(HUB[a]), B = v3(HUB[b]);
      const om = Math.acos(Math.min(1, A[0] * B[0] + A[1] * B[1] + A[2] * B[2])), so = Math.sin(om) || 1;
      const lift = 0.03 + 0.2 * om / Math.PI, sd = [ri / ROUTES.length, 0.07 + (ri * 0.618 % 1) * 0.08];
      const pt = (u) => {
        const wa = Math.sin((1 - u) * om) / so, wb = Math.sin(u * om) / so, r = R0 * (1.005 + lift * Math.sin(Math.PI * u));
        return [(A[0] * wa + B[0] * wb) * r, (A[1] * wa + B[1] * wb) * r, (A[2] * wa + B[2] * wb) * r];
      };
      for (let s = 0; s < SEG; s++) { const u0 = s / SEG, u1 = (s + 1) / SEG; pos.push(...pt(u0), ...pt(u1)); au.push(u0, u1); seed.push(...sd, ...sd); }
    });
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
    g.setAttribute("aU", new THREE.Float32BufferAttribute(au, 1));
    g.setAttribute("aS", new THREE.Float32BufferAttribute(seed, 2));
    const common = `
      uniform float uTime, uPR, uMix, uShape, uSpin, uAuto;
      mat3 rotY(float a){ float c = cos(a), s = sin(a); return mat3(c, 0.0, -s, 0.0, 1.0, 0.0, s, 0.0, c); }
      mat3 rotX(float a){ float c = cos(a), s = sin(a); return mat3(1.0, 0.0, 0.0, 0.0, c, s, 0.0, -s, c); }
      mat3 rotZ(float a){ float c = cos(a), s = sin(a); return mat3(c, s, 0.0, -s, c, 0.0, 0.0, 0.0, 1.0); }
      float earthVis(){ return 1.0 - smoothstep(0.0, 0.28, uShape); }
    `;
    const shared = { uTime: U.uTime, uPR: U.uPR, uMix: U.uMix, uShape: U.uShape, uSpin: U.uSpin, uAuto: U.uAuto };
    const lineMat = new THREE.ShaderMaterial({
      uniforms: shared,
      vertexShader: `
        attribute float aU; attribute vec2 aS; varying float vU; varying vec2 vS; varying float vF;
        ${common}
        void main(){
          vec3 p = rotX(0.30) * rotZ(-0.38) * rotY(uSpin) * position;
          vF = smoothstep(-0.2, 0.25, p.z / ${R0.toFixed(2)}) * earthVis();   // hide the far side and fade with the morph
          vU = aU; vS = aS;
          gl_Position = projectionMatrix * modelViewMatrix * vec4(p, 1.0);
        }`,
      fragmentShader: `
        varying float vU; varying vec2 vS; varying float vF;
        uniform float uTime, uMix, uAuto;
        ${PAL}
        void main(){
          float m = uMix * (1.0 - uAuto);                              // routes stay blue with the globe in auto mode
          float s1 = fract(uTime * vS.y + vS.x), s2 = fract(uTime * vS.y + vS.x + 0.5);
          float pulse = exp(-pow((vU - s1) * 16.0, 2.0)) + exp(-pow((vU - s2) * 16.0, 2.0)) * 0.6;
          vec3 col = mix(tone(0.9, 0.35, m), hiTone(m), 0.25 + pulse * 0.6);
          gl_FragColor = vec4(col, (0.38 + pulse * 0.9) * vF);
        }`,
      transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
    });
    const lines = new THREE.LineSegments(g, lineMat); lines.frustumCulled = false;

    // hub nodes: soft beacons that breathe
    const hp = [], hs = [];
    Object.values(HUB).forEach((ll, i) => { const v = v3(ll); hp.push(v[0] * R0 * 1.006, v[1] * R0 * 1.006, v[2] * R0 * 1.006); hs.push(i * 0.37 % 1); });
    const hg = new THREE.BufferGeometry();
    hg.setAttribute("position", new THREE.Float32BufferAttribute(hp, 3));
    hg.setAttribute("aS", new THREE.Float32BufferAttribute(hs, 1));
    const hubMat = new THREE.ShaderMaterial({
      uniforms: shared,
      vertexShader: `
        attribute float aS; varying vec3 vCol; varying float vA;
        ${common} ${PAL}
        void main(){
          vec3 p = rotX(0.30) * rotZ(-0.38) * rotY(uSpin) * position;
          vec4 mv = modelViewMatrix * vec4(p, 1.0); gl_Position = projectionMatrix * mv;
          float beat = 0.5 + 0.5 * sin(uTime * 1.6 + aS * 6.28);
          gl_PointSize = (7.0 + beat * 5.0) * uPR * (7.0 / -mv.z);
          float m = uMix * (1.0 - uAuto);
          vCol = mix(tone(0.85, 0.3, m), hiTone(m), 0.55);
          vA = (0.55 + 0.35 * beat) * smoothstep(-0.1, 0.3, p.z / ${R0.toFixed(2)}) * earthVis();
        }`,
      fragmentShader: SOFT_POINT_FRAG,
      transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
    });
    const hubs = new THREE.Points(hg, hubMat); hubs.frustumCulled = false;
    const grp = new THREE.Group(); grp.add(lines, hubs);
    return grp;
  }

  /* Aurora — soft drifting bands of light far behind the formation */
  function buildAurora() {
    const g = new THREE.PlaneGeometry(40, 24, 1, 1);
    const mat = new THREE.ShaderMaterial({
      uniforms: { ...G, uAlpha: { value: 0 } },
      vertexShader: `varying vec2 vP; void main(){ vP = position.xy; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
      fragmentShader: `
        uniform float uTime, uMix, uAlpha; varying vec2 vP;
        ${NOISE} ${PAL}
        void main(){
          float b = 0.0;
          for (int i = 0; i < 4; i++){
            float fi = float(i);
            float c = -0.9 + fi * 0.75 + 0.55 * sin(vP.x * 0.22 + uTime * (0.08 + fi * 0.02) + fi * 1.7) + 0.25 * snoise(vec3(vP.x * 0.12, fi * 3.1, uTime * 0.04));
            float w = 0.55 + 0.25 * fi;
            float band = exp(-pow((vP.y - c) / w, 2.0));
            float curtain = 0.65 + 0.35 * snoise(vec3(vP.x * 0.9, vP.y * 0.12 + fi, uTime * 0.07));
            b += band * curtain * (0.5 - fi * 0.08);
          }
          vec3 col = tone(0.5 + b * 0.5, 0.15, uMix) * b * 0.72;
          gl_FragColor = vec4(col * uAlpha, 1.0);
        }`,
      transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
    });
    const o = new THREE.Mesh(g, mat); o.position.set(0, 0.6, -6); o.renderOrder = -1; return { obj: o, mat };
  }

  /* Fine background dust, tinted with the current colour */
  function buildDust() {
    const n = pick(400, 700, 1100), pos = new Float32Array(n * 3), rnd = new Float32Array(n * 4);
    for (let i = 0; i < n; i++) { pos.set([(Math.random() - 0.5) * 16, (Math.random() - 0.5) * 10, -9 + Math.random() * 6.5], i * 3); rnd.set([Math.random(), Math.random(), Math.random(), Math.random()], i * 4); }
    const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.BufferAttribute(pos, 3)); g.setAttribute("aR", new THREE.BufferAttribute(rnd, 4));
    const mat = new THREE.ShaderMaterial({
      uniforms: { ...G },
      vertexShader: `
        attribute vec4 aR; uniform float uTime, uPR, uMix; varying vec3 vCol; varying float vA;
        ${PAL}
        void main(){
          vec3 p = position;
          p.x += sin(uTime * 0.03 + aR.x * 6.28) * 0.6;
          p.y += sin(uTime * 0.05 + aR.y * 6.28) * 0.35;
          vec4 mv = modelViewMatrix * vec4(p, 1.0); gl_Position = projectionMatrix * mv;
          gl_PointSize = 3.0 * (0.4 + aR.w) * uPR * (8.0 / -mv.z);
          vCol = mix(tone(0.8, 0.2, uMix), hiTone(uMix), aR.x);
          vA = 0.28 * (0.4 + 0.6 * aR.z) * (0.6 + 0.4 * sin(uTime * 0.4 + aR.w * 20.0));
        }`,
      fragmentShader: SOFT_POINT_FRAG, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
    });
    const o = new THREE.Points(g, mat); o.frustumCulled = false; return o;
  }

  /* ───────── Assemble ───────── */
  const formation = buildFormation(await loadMarks(N_PARTICLES));
  if (signal?.aborted) { disposeAll(); return null; }
  const aurora = buildAurora();
  aurora.mat.uniforms.uAlpha.value = 1;
  scene.add(buildDust(), aurora.obj, formation.group);

  /* ───────── Choreography ─────────
     Earth (hold) → morph → logo (hold) → morph → Earth …, alternating Zanvar and Hariom.
     The logo turns slowly and steadily the whole time it is on screen, square-on in the
     middle of its hold. Logos swap only while the Earth is fully formed, so it is never seen. */
  const LOGO_IN = HOLD_E + TRANS;
  function logoRotAt(t) {
    if (reduce) return 0;
    return LOGO_SPIN_RATE * (Math.max(loopT(t), HOLD_E) - (LOGO_IN + HOLD_L / 2));
  }
  const cycleIndex = (t) => Math.floor((t + OFFSET) / CYCLE);
  function shapeAt(t) {
    const l = loopT(t);
    if (l < HOLD_E) return 0;
    if (l < HOLD_E + TRANS) return (l - HOLD_E) / TRANS;
    if (l < HOLD_E + TRANS + HOLD_L) return 1;
    return 1 - (l - HOLD_E - TRANS - HOLD_L) / TRANS;
  }

  let W = 1, H = 1;
  function applyPixelRatio() { renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, maxDPR) * qScale); renderer.setSize(W, H, false); }
  function resize() {
    const r = stage.getBoundingClientRect(); W = Math.max(1, r.width); H = Math.max(1, r.height);
    applyPixelRatio();
    camera.aspect = W / H; camera.updateProjectionMatrix();
  }
  const ro = new ResizeObserver(() => { resize(); if (reduce) frame(performance.now(), true); });
  ro.observe(stage);
  cleanups.push(() => ro.disconnect());

  const t0 = performance.now();
  let lastFrame = t0, lastAccent = -1, logoRot = 0, mix = toneTarget;
  function frame(now, force) {
    const visible = !document.hidden && stage.offsetParent !== null;
    if (!visible && !force) return;
    const dt = Math.min(0.1, (now - lastFrame) / 1000); lastFrame = now;
    const t = reduce ? 5.5 : (now - t0) / 1000;   // reduced motion: one still frame of the Zanvar logo
    const ease = (rate) => (reduce ? 1 : 1 - Math.exp(-dt * rate));

    mouse.sx += (mouse.x - mouse.sx) * ease(2.6); mouse.sy += (mouse.y - mouse.sy) * ease(2.6);
    camera.position.set(mouse.sx * 0.45, mouse.sy * 0.3, 8);
    camera.lookAt(target);

    const U = formation.mat.uniforms;
    U.uShape.value = shapeAt(t);
    U.uSpin.value = spinAt(t);
    const goal = logoRotAt(t), TAU = Math.PI * 2;
    logoRot += ((((goal - logoRot) % TAU) + TAU * 1.5) % TAU - Math.PI) * ease(9);
    U.uLogoRot.value = logoRot;
    const ks = formation.keys, k = ks[cycleIndex(t) % 2] || ks[0];
    formation.setFaces(k, k);   // both faces carry the same logo, so it reads right all the way round
    U.uGlint.value = 1;
    U.uAuto.value = 0;          // colour follows the selected company, not the shape
    formation.group.rotation.y = Math.sin(t * 0.07) * 0.08;
    formation.group.rotation.x = Math.sin(t * 0.05) * 0.06;

    mix += (toneTarget - mix) * ease(2.2);
    G.uMix.value = mix;
    G.uTime.value = t; G.uPR.value = renderer.getPixelRatio();

    // headline accent follows the hero colour
    if (accentEl && Math.abs(mix - lastAccent) > 0.004) {
      lastAccent = mix;
      const c = (a, b) => Math.round(a + (b - a) * mix);
      accentEl.style.color = `rgb(${c(96, 244)} ${c(165, 63)} ${c(250, 78)})`;
    }
    renderer.render(scene, camera);
  }

  // adaptive resolution: drop the pixel ratio if frames run long, restore it when there is headroom
  let raf = 0, frames = 0, acc = 0, last = performance.now();
  function loop(now) {
    raf = requestAnimationFrame(loop);
    const dt = now - last; last = now;
    frame(now);
    if (!document.hidden && dt < 250) {
      acc += dt; frames++;
      if (frames >= 90) {
        const avg = acc / frames;
        if (avg > 21 && qScale > 0.55) { qScale = Math.max(0.55, qScale - 0.1); applyPixelRatio(); }
        else if (avg < 14.5 && qScale < 1) { qScale = Math.min(1, qScale + 0.05); applyPixelRatio(); }
        frames = 0; acc = 0;
      }
    }
  }
  cleanups.push(() => cancelAnimationFrame(raf));

  resize();
  frame(performance.now(), true);
  if (!reduce) raf = requestAnimationFrame(loop);

  return {
    setTone(next) {
      toneTarget = next === "blue" ? 0 : 1;
      if (reduce) { mix = toneTarget; frame(performance.now(), true); }
    },
    dispose: disposeAll,
  };
}
