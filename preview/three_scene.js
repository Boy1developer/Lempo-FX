/**
 * Three.js WebGL layer for the ParticleFX fast preview (3D mode).
 * - Reuses the ParticleEngine simulation + keyframe morph sampling
 * - Real 3D meshes per shape (InstancedMesh, additive blending)
 * - Lit solids (hemisphere + shadowed directional), shadow-catcher floor,
 *   ACES tone mapping, fog, emission-zone + cone guides
 * - Orbit camera driven by engine.cam (drag/wheel handled in preview.html)
 */
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { SHAPE_ORDER } from "../lempo-runtime/src/index.js";
import { flooredWidth, lutColor, outerColor, coreColor, flickerFactor, } from "./trails.js";
const CAP = 4000; // per-shape instance cap (matches engine MAX_POOL)
const MODEL_POOL_CAP = 150; // pooled model clones (overflow falls back to squares)
const BASE_DIST = 560;
// ribbon pool: one 5-wide cross-section strip per trail
// ([glow, edge, core, edge, glow] -> glow + outer + core in a single draw)
const TRAIL_POOL = 384;
const TRAIL_ST = 33; // maximum stations per ribbon (32 segments)
const warnedThreeBlendFallbacks = new Set();
/** Collapse SkinnedMeshes under root to static Meshes baked in rest pose.
 *
 * Pooled particles clone the template (tpl.clone(true)), and a plain
 * clone shares the source skeleton whose bones never enter the scene —
 * so rigged uploads (robots, characters) render crumpled or invisible.
 * Particles never animate bones (the pool only spins the whole object),
 * so baking once at load is exact for what the preview shows, and drops
 * per-frame skinning cost. Math mirrors the skinning equation:
 * bindMatrixInverse * (sum w * boneWorld * inverse) * bindMatrix.
 * Returns the number of meshes replaced. */
export function bakeSkinnedMeshes(root) {
    root.updateMatrixWorld(true);
    const swaps = [];
    const v = new THREE.Vector3();
    const blend = new THREE.Matrix4(), tmpM = new THREE.Matrix4();
    const full = new THREE.Matrix4(), nm = new THREE.Matrix3();
    root.traverse((o) => {
        const sk = o;
        if (!sk.isSkinnedMesh || !sk.skeleton)
            return;
        const geo = sk.geometry;
        const pos = geo.getAttribute("position");
        const sIdx = geo.getAttribute("skinIndex");
        const sW = geo.getAttribute("skinWeight");
        if (!pos || !sIdx || !sW)
            return;
        const bones = sk.skeleton.bones, inv = sk.skeleton.boneInverses;
        const nb = Math.min(bones.length, inv.length);
        if (nb <= 0)
            return;
        const out = new Float32Array(pos.count * 3);
        const nrm = geo.getAttribute("normal");
        const outN = nrm ? new Float32Array(nrm.count * 3) : null;
        const n = new THREE.Vector3();
        for (let i = 0; i < pos.count; i++) {
            v.fromBufferAttribute(pos, i);
            v.applyMatrix4(sk.bindMatrix);
            const be = blend.elements;
            for (let e = 0; e < 16; e++)
                be[e] = 0;
            for (let j = 0; j < 4; j++) {
                const w = sW.getComponent(i, j);
                if (!w)
                    continue;
                let b = sIdx.getComponent(i, j) | 0;
                if (b < 0)
                    b = 0;
                else if (b >= nb)
                    b = nb - 1;
                tmpM.multiplyMatrices(bones[b].matrixWorld, inv[b]);
                const te = tmpM.elements;
                for (let e = 0; e < 16; e++)
                    be[e] += w * te[e];
            }
            v.applyMatrix4(blend).applyMatrix4(sk.bindMatrixInverse);
            out[i * 3] = v.x;
            out[i * 3 + 1] = v.y;
            out[i * 3 + 2] = v.z;
            if (outN && nrm) {
                full.multiplyMatrices(sk.bindMatrixInverse, blend)
                    .multiply(sk.bindMatrix);
                nm.getNormalMatrix(full);
                n.fromBufferAttribute(nrm, i).applyMatrix3(nm).normalize();
                outN[i * 3] = n.x;
                outN[i * 3 + 1] = n.y;
                outN[i * 3 + 2] = n.z;
            }
        }
        const geo2 = geo.clone();
        geo2.setAttribute("position", new THREE.BufferAttribute(out, 3));
        if (outN)
            geo2.setAttribute("normal", new THREE.BufferAttribute(outN, 3));
        geo2.morphAttributes = {};
        geo2.computeBoundingSphere();
        geo2.computeBoundingBox();
        const mesh = new THREE.Mesh(geo2, sk.material);
        mesh.position.copy(sk.position);
        mesh.quaternion.copy(sk.quaternion);
        mesh.scale.copy(sk.scale);
        mesh.name = sk.name;
        const parent = sk.parent;
        if (parent) {
            swaps.push({ parent, idx: parent.children.indexOf(sk), mesh });
            geo.dispose();
        }
    });
    for (const s of swaps) {
        s.parent.children.splice(s.idx, 1, s.mesh);
        s.mesh.parent = s.parent;
    }
    if (swaps.length)
        root.updateMatrixWorld(true);
    return swaps.length;
}
function starShape2D(outer, inner) {
    const s = new THREE.Shape();
    for (let k = 0; k < 10; k++) {
        const a = (k / 10) * Math.PI * 2 - Math.PI / 2;
        const r = (k % 2 === 0) ? outer : inner;
        const x = Math.cos(a) * r, y = Math.sin(a) * r;
        if (k === 0)
            s.moveTo(x, y);
        else
            s.lineTo(x, y);
    }
    s.closePath();
    return s;
}
function triangleShape2D(r) {
    const s = new THREE.Shape();
    for (let k = 0; k < 3; k++) {
        const a = (k / 3) * Math.PI * 2 - Math.PI / 2;
        const x = Math.cos(a) * r, y = Math.sin(a) * r;
        if (k === 0)
            s.moveTo(x, y);
        else
            s.lineTo(x, y);
    }
    s.closePath();
    return s;
}
function circleLine(r, axis, seg = 48) {
    const pts = [];
    for (let k = 0; k <= seg; k++) {
        const a = (k / seg) * Math.PI * 2;
        const c = Math.cos(a) * r, s = Math.sin(a) * r;
        pts.push(axis === "xy" ? new THREE.Vector3(c, s, 0)
            : axis === "xz" ? new THREE.Vector3(c, 0, s)
                : new THREE.Vector3(0, c, s));
    }
    return new THREE.BufferGeometry().setFromPoints(pts);
}
export class ThreeScene {
    constructor(canvas, engine, options = {}) {
        this.canvas = canvas;
        this.engine = engine;
        this.scene = new THREE.Scene();
        this.meshes = [];
        this.bucketGeos = [];
        this.bucketMats = [];
        this.classicPools = [];
        this.useClassicPath = false;
        this.classicCount = 0;
        this.byShape = {};
        this.solid = [];
        this.guides = new THREE.Group();
        this.externalCamera = false;
        this.trailOnly = true;
        this.guideRev = -1;
        this.dummy = new THREE.Object3D();
        this.tmpColor = new THREE.Color();
        this.lastW = 0;
        this.lastH = 0;
        this.particleCap = CAP;
        this.renderScale = 1;
        // reused per-frame instance counters (no per-frame allocation)
        this.counts = [];
        // uploaded-model rendering (custom shape): normalized templates + clone pool
        this.modelCache = new Map();
        this.modelLoading = new Set();
        this.modelPool = [];
        this.modelRev = -1;
        this.blendMode = "";
        this.blendRev = -1;
        // ribbon strips (trails): pooled 5-wide cross-section meshes sharing one
        // vertex-colored material; hidden when the effect has no trails block
        this.ribbons = [];
        this.trailMeshCap = 64;
        this.trailStations = 9;
        this.activeRibbonCount = 0;
        // flat shapes billboard toward the camera; solids tumble slowly with age
        this.flat = new Set(["square", "billboard", "triangle", "star", "line", "circle", "custom"]);
        const renderOptions = {
            antialias: options.antialias ?? true,
            alpha: options.alpha ?? true,
            maxDpr: options.maxDpr ?? 2,
            shadows: options.shadows ?? true,
            toneMapping: options.toneMapping ?? THREE.ACESFilmicToneMapping,
        };
        this.renderer = new THREE.WebGLRenderer({
            canvas, antialias: renderOptions.antialias, alpha: renderOptions.alpha,
            stencil: false, depth: true, powerPreference: "high-performance",
            preserveDrawingBuffer: false,
        });
        this.renderer.setClearColor(0x000000, renderOptions.alpha ? 0 : 1);
        this.renderer.setPixelRatio(Math.min(renderOptions.maxDpr, window.devicePixelRatio || 1));
        this.renderer.toneMapping = renderOptions.toneMapping;
        this.renderer.toneMappingExposure = 1.1;
        this.renderer.shadowMap.enabled = renderOptions.shadows;
        this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
        this.useClassicPath = options.forceClassicPath ?? (!this.renderer.capabilities.isWebGL2 &&
            !this.renderer.extensions.has("ANGLE_instanced_arrays"));
        if (this.useClassicPath)
            console.warn("[Lempo viewport] Instancing is unavailable; using the pooled classic mesh path.");
        this.camera = new THREE.PerspectiveCamera(60, 1, 1, 6000);
        this.scene.fog = new THREE.Fog(0x101218, 900, 2400);
        // lighting rig: cool sky / warm ground + shadowed key light
        this.scene.add(new THREE.HemisphereLight(0x8fb4ff, 0x2a1a10, 0.85));
        const key = new THREE.DirectionalLight(0xfff2e0, 2.4);
        key.position.set(180, 260, 120);
        key.castShadow = true;
        key.shadow.mapSize.set(1024, 1024);
        key.shadow.camera.left = -320;
        key.shadow.camera.right = 320;
        key.shadow.camera.top = 320;
        key.shadow.camera.bottom = -320;
        key.shadow.camera.far = 1200;
        key.shadow.bias = -0.002;
        this.scene.add(key);
        const rim = new THREE.DirectionalLight(0x4d9fff, 0.7);
        rim.position.set(-220, 120, -180);
        this.scene.add(rim);
        // shadow-catcher floor + grid + axes + emitter dot
        const floor = new THREE.Mesh(new THREE.PlaneGeometry(1400, 1400), new THREE.ShadowMaterial({ opacity: 0.35 }));
        floor.rotation.x = -Math.PI / 2;
        floor.position.y = -0.5;
        floor.receiveShadow = true;
        this.scene.add(floor);
        this.grid = new THREE.GridHelper(520, 10, 0x3a3d55, 0x2c2e44);
        this.scene.add(this.grid);
        this.scene.add(new THREE.AxesHelper(70));
        const dot = new THREE.Mesh(new THREE.SphereGeometry(4, 12, 10), new THREE.MeshBasicMaterial({ color: 0xffffff }));
        this.scene.add(dot);
        this.scene.add(this.guides);
        const geos = {
            sphere: new THREE.SphereGeometry(0.9, 14, 10),
            cube: new THREE.BoxGeometry(1.4, 1.4, 1.4),
            pyramid: new THREE.ConeGeometry(0.95, 1.7, 4),
            torus: new THREE.TorusGeometry(0.65, 0.30, 10, 20),
            diamond: new THREE.OctahedronGeometry(1.0),
            square: new THREE.PlaneGeometry(1.8, 1.8),
            billboard: new THREE.PlaneGeometry(1.8, 1.8),
            triangle: new THREE.ShapeGeometry(triangleShape2D(1.15)),
            star: new THREE.ShapeGeometry(starShape2D(1.15, 0.52)),
            line: new THREE.PlaneGeometry(3.4, 0.5),
            circle: new THREE.CircleGeometry(1.0, 28),
            custom: new THREE.PlaneGeometry(1.8, 1.8),
        };
        geos["pyramid"].rotateY(Math.PI / 4);
        const order = ["sphere", "cube", "pyramid", "torus", "diamond",
            "square", "billboard", "triangle", "star", "line", "circle", "custom"];
        order.forEach((key, idx) => {
            const isSolid = !this.flat.has(key);
            const mat = isSolid
                ? new THREE.MeshStandardMaterial({
                    roughness: 0.38, metalness: 0.05,
                    transparent: true, opacity: 1,
                    blending: THREE.AdditiveBlending, depthWrite: false,
                })
                : new THREE.MeshBasicMaterial({
                    transparent: true, opacity: 1,
                    blending: THREE.AdditiveBlending, depthWrite: false,
                    side: THREE.DoubleSide,
                });
            mat.onBeforeCompile = (shader) => {
                shader.vertexShader = shader.vertexShader
                    .replace("#include <common>", "#include <common>\n#ifdef USE_INSTANCING\nattribute float instanceAlpha;\nvarying float vLempoInstanceAlpha;\n#endif")
                    .replace("#include <begin_vertex>", "#include <begin_vertex>\n#ifdef USE_INSTANCING\nvLempoInstanceAlpha = instanceAlpha;\n#endif");
                shader.fragmentShader = shader.fragmentShader
                    .replace("#include <common>", "#include <common>\n#ifdef USE_INSTANCING\nvarying float vLempoInstanceAlpha;\n#endif")
                    .replace("#include <color_fragment>", "#include <color_fragment>\n#ifdef USE_INSTANCING\ndiffuseColor.a *= vLempoInstanceAlpha;\n#endif");
            };
            mat.customProgramCacheKey = () => "lempo-instance-alpha-v1";
            this.meshes.push(null);
            this.bucketGeos.push(geos[key]);
            this.bucketMats.push(mat);
            this.classicPools.push([]);
            this.solid.push(isSolid);
            this.byShape[key] = idx;
        });
        // ribbon pool (preallocated 7-across strips, zero per-frame allocation:
        // [glow, edge, core, core, core, edge, glow] -> under-pass + outer +
        // core bands in a single draw)
        this.ribbonMat = new THREE.MeshBasicMaterial({
            vertexColors: true, transparent: true, opacity: 1,
            blending: THREE.AdditiveBlending, depthWrite: false,
            side: THREE.DoubleSide,
        });
        const ridx = [];
        for (let s = 0; s < TRAIL_ST - 1; s++) {
            const b = s * 7;
            for (let q = 0; q < 6; q++) {
                const a = b + q, c = b + q + 7;
                ridx.push(a, c, a + 1, a + 1, c, c + 1);
            }
        }
        for (let r = 0; r < TRAIL_POOL; r++) {
            const g = new THREE.BufferGeometry();
            g.setAttribute("position", new THREE.BufferAttribute(new Float32Array(TRAIL_ST * 7 * 3), 3)
                .setUsage(THREE.DynamicDrawUsage));
            g.setAttribute("color", new THREE.BufferAttribute(new Float32Array(TRAIL_ST * 7 * 3), 3)
                .setUsage(THREE.DynamicDrawUsage));
            g.setIndex(ridx);
            const mesh = new THREE.Mesh(g, this.ribbonMat);
            mesh.frustumCulled = false;
            mesh.visible = false;
            mesh.renderOrder = 5;
            this.scene.add(mesh);
            this.ribbons.push(mesh);
        }
    }
    normShape(shape) {
        const s = String(shape ?? "sphere").toLowerCase();
        if (s === "billboard")
            return "billboard";
        return Object.prototype.hasOwnProperty.call(this.byShape, s) ? s : "sphere";
    }
    /** Drop pools whose ref vanished; kick off async loads for new blobs. */
    syncModels() {
        const live = new Set(this.engine.customRefs());
        for (let i = this.modelPool.length - 1; i >= 0; i--) {
            if (!live.has(this.modelPool[i].ref)) {
                const p = this.modelPool[i];
                this.scene.remove(p.obj);
                for (const e of p.mats)
                    e.m.dispose();
                this.modelPool.splice(i, 1);
            }
        }
        for (const ref of live) {
            if (this.modelCache.has(ref) || this.modelLoading.has(ref))
                continue;
            const blob = this.engine.modelBlob(ref);
            if (!blob)
                continue; // no bytes shipped -> square fallback stays
            this.modelLoading.add(ref);
            this.loadModel(ref, blob).finally(() => this.modelLoading.delete(ref));
        }
    }
    async loadModel(ref, blob) {
        try {
            const bin = Uint8Array.from(atob(blob.data), (c) => c.charCodeAt(0));
            const isBin = blob.mime.indexOf("json") < 0;
            const payload = isBin
                ? bin.buffer.slice(bin.byteOffset, bin.byteOffset + bin.byteLength)
                : new TextDecoder().decode(bin);
            const gltf = await new GLTFLoader().parseAsync(payload, "");
            const root = gltf.scene;
            bakeSkinnedMeshes(root); // rigged uploads pose statically (see helper)
            const box = new THREE.Box3().setFromObject(root);
            const sphere = box.getBoundingSphere(new THREE.Sphere());
            const r = Math.max(1e-6, sphere.radius);
            root.position.sub(sphere.center);
            const norm = new THREE.Group();
            norm.add(root);
            norm.scale.setScalar(1 / r); // unit bounding sphere like other shapes
            this.modelCache.set(ref, norm);
        }
        catch (e) {
            console.warn("[preview] model parse failed:", ref, e);
            /* draco/ktx2/foreign data -> square fallback stays */
        }
    }
    /** Draw one particle as its uploaded model. False -> use square bucket. */
    drawModel(ref, x, y, z, s, age, r, g, b, a) {
        const tpl = this.modelCache.get(ref);
        if (!tpl)
            return false;
        let slot = -1;
        for (let i = 0; i < this.modelPool.length; i++) {
            const p = this.modelPool[i];
            if (p.ref === ref && !p.used) {
                slot = i;
                break;
            }
        }
        if (slot < 0) {
            if (this.modelPool.length >= MODEL_POOL_CAP)
                return false;
            const obj = tpl.clone(true);
            const mats = [];
            obj.traverse((o) => {
                const anyObj = o;
                if (!anyObj.isMesh)
                    return;
                if (anyObj.castShadow !== undefined)
                    anyObj.castShadow = true;
                const ms = Array.isArray(anyObj.material)
                    ? anyObj.material : anyObj.material ? [anyObj.material] : [];
                if (!ms.length)
                    return; // material-less mesh: shared default stays
                const own = ms.map((m) => m.clone());
                anyObj.material = Array.isArray(anyObj.material) ? own : own[0];
                for (const m of own) {
                    m.transparent = true;
                    const mc = m;
                    mats.push({
                        m, base: mc.color
                            ? { r: mc.color.r, g: mc.color.g, b: mc.color.b }
                            : { r: 1, g: 1, b: 1 },
                    });
                }
            });
            this.scene.add(obj);
            this.modelPool.push({ ref, obj, mats, used: true });
            slot = this.modelPool.length - 1;
        }
        const p = this.modelPool[slot];
        p.used = true;
        p.obj.position.set(x, y, z);
        p.obj.rotation.set(age * 0.7, age * 0.9, 0);
        p.obj.scale.set(s, s, s);
        p.obj.updateMatrix();
        // white particle color = natural materials, else tint over the base
        const tinted = !(r === 255 && g === 255 && b === 255);
        for (const e of p.mats) {
            const mc = e.m;
            if (mc.color) {
                if (tinted)
                    mc.color.setRGB(e.base.r * r / 255, e.base.g * g / 255, e.base.b * b / 255);
                else
                    mc.color.setRGB(e.base.r, e.base.g, e.base.b);
            }
            if (typeof mc.opacity === "number")
                mc.opacity = a;
        }
        return true;
    }
    /** Apply the effect blend mode to every particle material (same fallbacks as the game runtime). */
    syncBlending() {
        const mode = String(this.engine.blendingMode() ?? "Normal");
        if (mode === this.blendMode)
            return;
        this.blendMode = mode;
        let blending = THREE.NormalBlending;
        let equation = null;
        let src = null;
        let dst = null;
        if (mode === "Additive")
            blending = THREE.AdditiveBlending;
        else if (mode === "Subtractive")
            blending = THREE.SubtractiveBlending;
        else if (mode === "Multiply")
            blending = THREE.MultiplyBlending;
        else if (mode === "Screen") {
            blending = THREE.CustomBlending;
            equation = THREE.AddEquation;
            src = THREE.OneFactor;
            dst = THREE.OneMinusSrcColorFactor;
        }
        else if (mode === "Lighten") {
            blending = THREE.CustomBlending;
            equation = THREE.MaxEquation;
        }
        else if (mode === "Overlay" && !warnedThreeBlendFallbacks.has(mode)) {
            warnedThreeBlendFallbacks.add(mode);
            console.warn("[Lempo viewport] Three.js Overlay blending is unsupported; using Normal.");
        }
        const apply = (m) => {
            m.blending = blending;
            if (equation !== null) {
                m.blendEquation = equation;
                if (src !== null && dst !== null) {
                    m.blendSrc = src;
                    m.blendDst = dst;
                }
            }
            m.needsUpdate = true;
        };
        for (const material of this.bucketMats)
            apply(material);
        for (const pool of this.classicPools)
            for (const mesh of pool)
                apply(mesh.material);
        for (const p of this.modelPool)
            for (const e of p.mats)
                apply(e.m);
        apply(this.ribbonMat);
    }
    /** Rebuild zone + cone wireframes when a new effect is loaded. */
    rebuildGuides() {
        while (this.guides.children.length) {
            const c = this.guides.children.pop();
            if (!c)
                break;
            this.guides.remove(c);
            c.traverse((o) => {
                const anyObj = o;
                if (anyObj.geometry)
                    anyObj.geometry.dispose();
                const mats = Array.isArray(anyObj.material)
                    ? anyObj.material : anyObj.material ? [anyObj.material] : [];
                for (const mm of mats)
                    mm.dispose();
            });
        }
        const mat = (color) => new THREE.LineBasicMaterial({ color, transparent: true, opacity: 0.75 });
        const z = this.engine.zoneInfo();
        const zmat = mat(0x4d9fff);
        if (z.shape === "sphere" || z.shape === "circle") {
            const r = Math.max(1, z.radius);
            for (const ax of ["xy", "xz", "yz"])
                this.guides.add(new THREE.Line(circleLine(r, ax), zmat));
        }
        else if (z.shape === "box" || z.shape === "rectangle") {
            const g = new THREE.BoxGeometry(Math.max(1, z.width), Math.max(1, z.height), Math.max(1, z.depth));
            const e = new THREE.LineSegments(new THREE.EdgesGeometry(g), zmat);
            e.rotation.y = (z.rot || 0) * Math.PI / 180;
            this.guides.add(e);
            g.dispose();
        }
        else if (z.shape === "line") {
            const half = Math.max(1, z.length) / 2;
            const g = new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(-half, 0, 0), new THREE.Vector3(half, 0, 0)]);
            const l = new THREE.Line(g, zmat);
            l.rotation.y = (z.rot || 0) * Math.PI / 180;
            this.guides.add(l);
        }
        const cn = this.engine.coneInfo();
        if (cn.spread < 360) {
            const cmat = mat(0xe8d44d);
            const az = cn.direction * Math.PI / 180;
            const el = cn.directionY * Math.PI / 180;
            const bx = Math.cos(el) * Math.cos(az);
            const by = Math.sin(el);
            const bz = Math.cos(el) * Math.sin(az);
            const L = 110;
            const off = Math.tan((cn.spread / 2) * Math.PI / 180);
            // orthonormal basis around the base direction
            let ux = 0, uy = 1, uz = 0;
            if (Math.abs(by) > 0.95) {
                ux = 1;
                uy = 0;
            }
            let ex = by * uz - bz * uy, ey = bz * ux - bx * uz, ez = bx * uy - by * ux;
            const n = Math.hypot(ex, ey, ez) || 1;
            ex /= n;
            ey /= n;
            ez /= n;
            const pts = [];
            for (const sgn of [1, -1]) {
                let dx = bx + ex * off * sgn, dy = by + ey * off * sgn, dz = bz + ez * off * sgn;
                const m = Math.hypot(dx, dy, dz) || 1;
                dx /= m;
                dy /= m;
                dz /= m;
                pts.push(new THREE.Vector3(0, 0, 0), new THREE.Vector3(dx * L, dy * L, dz * L));
            }
            // rim arc across the two edge rays
            const rimPts = [];
            for (let k = 0; k <= 24; k++) {
                const t = k / 24 - 0.5; // -0.5..0.5 across
                const ang = Math.atan(off) * t * 2;
                const ca = Math.cos(ang), sa = Math.sin(ang);
                rimPts.push(new THREE.Vector3((bx * ca + ex * sa) * L, (by * ca + ey * sa) * L, (bz * ca + ez * sa) * L));
            }
            const cg = new THREE.BufferGeometry().setFromPoints(pts.concat(rimPts));
            this.guides.add(new THREE.LineSegments(cg, cmat));
        }
    }
    /** One trail as a camera-facing 7-across strip
     * ([glow, edge, core, core, core, edge, glow] -> under-pass + outer +
     * core bands in a single draw). t = 0 at the head (newest point). */
    drawRibbon(mesh, pts, cfg, wlut, grad, now, key) {
        const n = pts.length;
        const stations = Math.min(n, this.trailStations);
        const pos = mesh.geometry.getAttribute("position");
        const col = mesh.geometry.getAttribute("color");
        const pa = pos.array;
        const ca = col.array;
        const segmentCount = Math.max(1, stations - 1);
        const span = Math.max(0, n - 1);
        const S = stations;
        let acc = 0;
        const ks = String(key);
        for (let i = 0; i < ks.length; i++)
            acc += ks.charCodeAt(i);
        const fl = flickerFactor(now, cfg.flickerHz, cfg.flickerAmt, (acc % 1000) / 1000);
        const cam = this.camera.position;
        let sx = 1, sy = 0, sz = 0; // last valid side vector
        for (let s = 0; s < stations; s++) {
            const pointIndex = span <= segmentCount ? s : Math.round(s * span / segmentCount);
            const src = pts[pointIndex];
            const t = S < 2 ? 0 : 1 - pointIndex / span;
            const w = flooredWidth(t, cfg, wlut);
            const [r, g, b, a] = lutColor(grad, t);
            const ao = Math.max(0, Math.min(1, (a / 255) * fl));
            const [er, eg, eb] = outerColor([r, g, b], cfg.edgeColor, cfg.intensity);
            const [cr, cg, cb] = coreColor([r, g, b], cfg.coreColor, cfg.intensity);
            // tangent from neighbours (central difference on strided stations)
            const previousIndex = s === 0 ? pointIndex : span <= segmentCount ? s - 1 : Math.round((s - 1) * span / segmentCount);
            const nextIndex = s + 1 >= stations ? pointIndex : span <= segmentCount ? s + 1 : Math.round((s + 1) * span / segmentCount);
            const p0 = pts[previousIndex];
            const p1 = pts[nextIndex];
            let dx = p1.x - p0.x, dy = p1.y - p0.y, dz = p1.z - p0.z;
            const dl = Math.hypot(dx, dy, dz);
            if (dl > 1e-6) {
                dx /= dl;
                dy /= dl;
                dz /= dl;
                let vx = cam.x - src.x, vy = cam.y - src.y, vz = cam.z - src.z;
                const vl = Math.hypot(vx, vy, vz) || 1;
                vx /= vl;
                vy /= vl;
                vz /= vl;
                const qx = dy * vz - dz * vy;
                const qy = dz * vx - dx * vz;
                const qz = dx * vy - dy * vx;
                const ql = Math.hypot(qx, qy, qz);
                if (ql > 1e-6) {
                    sx = qx / ql;
                    sy = qy / ql;
                    sz = qz / ql;
                }
            }
            const hw = w / 2;
            const gw = hw + Math.max(0, cfg.glowWidth);
            const ga = ao * Math.max(0, Math.min(1, cfg.glowAlpha));
            const cw = hw * Math.max(0, Math.min(1, cfg.coreWidth));
            for (let v = 0; v < 7; v++) {
                const glowEdge = v === 0 || v === 6;
                const outerEdge = v === 1 || v === 5;
                const o = glowEdge ? gw : outerEdge ? hw : v === 2 || v === 4 ? cw : 0;
                const rr = v === 2 || v === 3 || v === 4 ? cr : er;
                const gg = v === 2 || v === 3 || v === 4 ? cg : eg;
                const bb = v === 2 || v === 3 || v === 4 ? cb : eb;
                const edgeAlpha = glowEdge ? ga : ao;
                const vi = (s * 7 + v) * 3;
                pa[vi] = src.x + sx * o;
                pa[vi + 1] = src.y + sy * o;
                pa[vi + 2] = src.z + sz * o;
                // premultiplied into 0..1 like the particle buckets
                ca[vi] = rr * edgeAlpha / 255;
                ca[vi + 1] = gg * edgeAlpha / 255;
                ca[vi + 2] = bb * edgeAlpha / 255;
            }
        }
        pos.needsUpdate = true;
        col.needsUpdate = true;
        mesh.geometry.setDrawRange(0, Math.max(0, S - 1) * 36);
        mesh.visible = S >= 2;
    }
    /** One morph side (or a whole particle): model pool first, else bucket. */
    placeParticle(x, y, z, age, size, r, g, b, shape, ref, alpha, counts) {
        const key = this.normShape(shape);
        if (key === "custom" && ref && this.drawModel(ref, x, y, z, Math.max(0.01, size), age, r, g, b, alpha))
            return;
        const mi = this.byShape[key];
        if (this.useClassicPath) {
            if (this.classicCount >= Math.min(600, this.particleCap))
                return;
            const slot = counts[mi]++;
            const pool = this.classicPools[mi];
            while (pool.length <= slot) {
                const material = this.bucketMats[mi].clone();
                const mesh = new THREE.Mesh(this.bucketGeos[mi], material);
                mesh.frustumCulled = false;
                mesh.visible = false;
                this.scene.add(mesh);
                pool.push(mesh);
            }
            const mesh = pool[slot];
            const s = Math.max(0.01, size);
            mesh.position.set(x, y, z);
            if (this.flat.has(key))
                mesh.quaternion.copy(this.camera.quaternion);
            else
                mesh.rotation.set(age * 0.7, age * 0.9, 0);
            mesh.scale.set(s, s, s);
            mesh.visible = true;
            const material = mesh.material;
            material.color.setRGB(r / 255, g / 255, b / 255);
            material.opacity = alpha;
            this.classicCount++;
            return;
        }
        const slot = counts[mi]++;
        if (slot >= CAP)
            return;
        let mesh = this.meshes[mi];
        if (!mesh) {
            mesh = new THREE.InstancedMesh(this.bucketGeos[mi], this.bucketMats[mi], CAP);
            mesh.frustumCulled = false;
            mesh.castShadow = this.solid[mi];
            mesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
            const alphaAttr = new THREE.InstancedBufferAttribute(new Float32Array(CAP), 1);
            alphaAttr.setUsage(THREE.DynamicDrawUsage);
            mesh.geometry.setAttribute("instanceAlpha", alphaAttr);
            mesh.count = 0;
            this.scene.add(mesh);
            this.meshes[mi] = mesh;
        }
        const s = Math.max(0.01, size);
        this.dummy.position.set(x, y, z);
        if (this.flat.has(key)) {
            this.dummy.quaternion.copy(this.camera.quaternion);
        }
        else {
            this.dummy.rotation.set(age * 0.7, age * 0.9, 0);
        }
        this.dummy.scale.set(s, s, s);
        this.dummy.updateMatrix();
        mesh.setMatrixAt(slot, this.dummy.matrix);
        this.tmpColor.setRGB(r / 255, g / 255, b / 255);
        mesh.setColorAt(slot, this.tmpColor);
        const alphaAttr = mesh.geometry.getAttribute("instanceAlpha");
        if (alphaAttr)
            alphaAttr.setX(slot, alpha);
        mesh.instanceColor?.setUsage(THREE.DynamicDrawUsage);
    }
    render() {
        const W = Math.max(1, Math.round(this.canvas.clientWidth || 1));
        const H = Math.max(1, Math.round(this.canvas.clientHeight || 1));
        if (W !== this.lastW || H !== this.lastH) {
            this.lastW = W;
            this.lastH = H;
            this.renderer.setSize(W, H, false);
            this.camera.aspect = W / H;
            this.camera.updateProjectionMatrix();
        }
        if (this.guideRev !== this.engine.effectVersion) {
            this.guideRev = this.engine.effectVersion;
            this.rebuildGuides();
        }
        if (this.modelRev !== this.engine.effectVersion) {
            this.modelRev = this.engine.effectVersion;
            this.syncModels();
        }
        if (this.blendRev !== this.engine.effectVersion) {
            this.blendRev = this.engine.effectVersion;
            this.syncBlending();
        }
        for (const p of this.modelPool)
            p.used = false;
        // Fast preview keeps its legacy engine.cam orbit. The viewport adapter
        // opts into external OrbitControls without replacing the particle renderer.
        if (!this.externalCamera) {
            const cam = this.engine.cam;
            const d = BASE_DIST / Math.max(0.3, cam.zoom);
            const cp = Math.cos(cam.pitch), sp = Math.sin(cam.pitch);
            this.camera.position.set(d * cp * Math.sin(cam.yaw), d * sp, d * cp * Math.cos(cam.yaw));
            this.camera.lookAt(0, 0, 0);
        }
        const counts = this.counts.length === this.meshes.length
            ? (this.counts.fill(0), this.counts)
            : (this.counts = new Array(this.meshes.length).fill(0));
        const tf = this.engine.trailFrame(this.trailMeshCap);
        const hideDots = this.trailOnly && this.engine.trailsHideDots();
        this.classicCount = 0;
        if (!hideDots) {
            const frame = this.engine.writeFrame();
            const n = Math.min(frame.count, this.particleCap);
            for (let i = 0; i < n; i++) {
                const p = i * 3;
                const x = frame.position[p], y = frame.position[p + 1], z = frame.position[p + 2];
                const age = frame.age[i], size = frame.size[i];
                const r = frame.color[p], g = frame.color[p + 1], b = frame.color[p + 2];
                const alpha = frame.alpha[i];
                const shape = SHAPE_ORDER[frame.shape[i]];
                const mp = this.engine.morphAt(age);
                if (mp && (mp.aShape !== mp.bShape ||
                    (mp.aShape === "custom" && mp.aRef !== mp.bRef))) {
                    this.placeParticle(x, y, z, age, size, r, g, b, mp.aShape, mp.aRef, alpha * (1 - mp.t), counts);
                    this.placeParticle(x, y, z, age, size, r, g, b, mp.bShape, mp.bRef, alpha * mp.t, counts);
                }
                else {
                    this.placeParticle(x, y, z, age, size, r, g, b, shape, this.engine.modelRefAt(age), alpha, counts);
                }
            }
        }
        for (let m = 0; m < this.meshes.length; m++) {
            if (this.useClassicPath) {
                for (let i = counts[m]; i < this.classicPools[m].length; i++)
                    this.classicPools[m][i].visible = false;
                continue;
            }
            const mesh = this.meshes[m];
            if (!mesh)
                continue;
            mesh.count = counts[m];
            // empty buckets cost no draw call (guides/floor are separate objects)
            mesh.visible = counts[m] > 0;
            mesh.instanceMatrix.clearUpdateRanges();
            if (counts[m] > 0)
                mesh.instanceMatrix.addUpdateRange(0, counts[m] * 16);
            mesh.instanceMatrix.needsUpdate = true;
            const alphaAttr = mesh.geometry.getAttribute("instanceAlpha");
            if (alphaAttr) {
                alphaAttr.clearUpdateRanges();
                if (counts[m] > 0)
                    alphaAttr.addUpdateRange(0, counts[m]);
                alphaAttr.needsUpdate = true;
            }
            const ic = mesh.instanceColor;
            if (ic) {
                ic.clearUpdateRanges();
                if (counts[m] > 0)
                    ic.addUpdateRange(0, counts[m] * 3);
                ic.needsUpdate = true;
            }
        }
        for (const p of this.modelPool) {
            if (!p.used) {
                p.obj.position.set(0, 0, 0);
                p.obj.scale.set(0.0001, 0.0001, 0.0001);
                p.obj.updateMatrix();
            }
        }
        // ribbons: pooled strips, hidden when the effect has no trails block
        if (tf) {
            const list = tf.trails;
            const use = Math.min(list.length, this.trailMeshCap);
            for (let r = 0; r < use; r++) {
                const tr = list[r];
                this.drawRibbon(this.ribbons[r], tr.pts, tf.cfg, tf.wlut, tf.grad, tf.now, tr.key);
            }
            for (let r = use; r < this.activeRibbonCount; r++)
                this.ribbons[r].visible = false;
            this.activeRibbonCount = use;
        }
        else {
            for (let r = 0; r < this.activeRibbonCount; r++)
                this.ribbons[r].visible = false;
            this.activeRibbonCount = 0;
        }
        this.renderer.render(this.scene, this.camera);
    }
    setExternalCamera(enabled) { this.externalCamera = enabled; }
    setQuality(maxDpr, particleCap, renderScale = 1) {
        this.particleCap = Math.max(1, Math.min(CAP, Math.floor(particleCap)));
        if (this.particleCap <= 600) {
            this.trailMeshCap = 8;
            this.trailStations = 9;
        }
        else if (this.particleCap <= 1500) {
            this.trailMeshCap = 160;
            this.trailStations = 17;
        }
        else {
            this.trailMeshCap = TRAIL_POOL;
            this.trailStations = TRAIL_ST;
        }
        this.renderScale = Math.max(0.5, Math.min(1, renderScale));
        this.renderer.setPixelRatio(Math.min(2, Math.max(0.5, maxDpr) * this.renderScale, window.devicePixelRatio || 1));
    }
    setView(opts) {
        if (opts.grid !== undefined)
            this.grid.visible = opts.grid;
        if (opts.guides !== undefined)
            this.guides.visible = opts.guides;
        if (opts.trailOnly !== undefined)
            this.trailOnly = opts.trailOnly;
    }
    dispose() {
        for (let i = 0; i < this.meshes.length; i++) {
            if (this.meshes[i])
                continue;
            this.bucketGeos[i].dispose();
            this.bucketMats[i].dispose();
        }
        this.scene.traverse((object) => {
            const drawable = object;
            drawable.geometry?.dispose();
            const materials = drawable.material;
            if (Array.isArray(materials))
                materials.forEach((material) => material.dispose());
            else
                materials?.dispose();
        });
        for (const entry of this.modelCache.values()) {
            entry.traverse((object) => {
                const mesh = object;
                mesh.geometry?.dispose();
                if (Array.isArray(mesh.material))
                    mesh.material.forEach((material) => material.dispose());
                else
                    mesh.material?.dispose();
            });
        }
        this.scene.clear();
        this.modelCache.clear();
        this.modelLoading.clear();
        this.modelPool.length = 0;
        this.meshes.length = 0;
        this.bucketGeos.length = 0;
        this.bucketMats.length = 0;
        this.classicPools.length = 0;
        this.ribbons.length = 0;
        this.counts.length = 0;
        this.renderer.dispose();
        this.renderer.forceContextLoss();
    }
}
