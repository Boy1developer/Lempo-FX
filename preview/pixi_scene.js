/**
 * PixiJS WebGL layer for the ParticleFX fast preview (2D mode).
 * - Reuses the ParticleEngine simulation + keyframe morph sampling
 * - One shared sprite pool (4000) with baked-glow textures per shape,
 *   tinted per particle, additive blending — same look as the 2D canvas
 *   preview, GPU-batched
 */
import * as PIXI from "pixi.js";
import { SHAPE_ORDER } from "../lempo-runtime/src/index.js";
import { flooredWidth, lutColor, outerColor, coreColor, flickerFactor, strideIndices, } from "./trails.js";
const POOL = 4000;
const TEX = 128; // texture atlas cell (px)
const TEX_R = TEX * 0.26; // shape radius inside the cell (room for glow)
const TRAIL_CAP = 384; // max ribbons drawn per frame
const TRAIL_ST = 17; // stations per ribbon
let warnedPixiLightenFallback = false;
function bake(draw) {
    const c = document.createElement("canvas");
    c.width = TEX;
    c.height = TEX;
    const g = c.getContext("2d");
    if (!g)
        throw new Error("2d context unavailable");
    g.clearRect(0, 0, TEX, TEX);
    g.fillStyle = "#ffffff";
    g.strokeStyle = "#ffffff";
    g.lineWidth = Math.max(2, TEX * 0.03);
    g.shadowColor = "rgba(255,255,255,0.85)";
    g.shadowBlur = TEX * 0.10;
    draw(g, TEX / 2, TEX_R);
    return PIXI.Texture.from(c);
}
function starPath(g, c, r) {
    g.beginPath();
    for (let k = 0; k < 10; k++) {
        const a = (k / 10) * Math.PI * 2 - Math.PI / 2;
        const rr = (k % 2 === 0) ? r : r * 0.45;
        const x = c + Math.cos(a) * rr, y = c + Math.sin(a) * rr;
        if (k === 0)
            g.moveTo(x, y);
        else
            g.lineTo(x, y);
    }
    g.closePath();
    g.fill();
}
function buildTextures() {
    const circle = (g, c, r) => {
        g.beginPath();
        g.arc(c, c, r, 0, 6.2832);
        g.fill();
    };
    return {
        sphere: bake(circle),
        circle: bake(circle),
        square: bake((g, c, r) => { g.fillRect(c - r, c - r, r * 2, r * 2); }),
        cube: bake((g, c, r) => { g.fillRect(c - r * 0.9, c - r * 0.9, r * 1.8, r * 1.8); }),
        billboard: bake((g, c, r) => { g.fillRect(c - r, c - r, r * 2, r * 2); }),
        triangle: bake((g, c, r) => {
            g.beginPath();
            g.moveTo(c, c - r * 1.2);
            g.lineTo(c + r * 1.1, c + r * 0.9);
            g.lineTo(c - r * 1.1, c + r * 0.9);
            g.closePath();
            g.fill();
        }),
        pyramid: bake((g, c, r) => {
            g.beginPath();
            g.moveTo(c, c - r * 1.2);
            g.lineTo(c + r * 1.1, c + r * 0.8);
            g.lineTo(c - r * 1.1, c + r * 0.8);
            g.closePath();
            g.fill();
        }),
        diamond: bake((g, c, r) => {
            g.beginPath();
            g.moveTo(c, c - r);
            g.lineTo(c + r * 0.7, c);
            g.lineTo(c, c + r);
            g.lineTo(c - r * 0.7, c);
            g.closePath();
            g.fill();
        }),
        star: bake(starPath),
        line: bake((g, c, r) => { g.fillRect(c - r * 1.6, c - r * 0.22, r * 3.2, r * 0.44); }),
        torus: bake((g, c, r) => {
            g.beginPath();
            g.arc(c, c, r, 0, 6.2832);
            g.fill();
            g.save();
            g.globalCompositeOperation = "destination-out";
            g.shadowBlur = 0;
            g.beginPath();
            g.arc(c, c, r * 0.45, 0, 6.2832);
            g.fill();
            g.restore();
        }),
        custom: bake((g, c, r) => { g.strokeRect(c - r, c - r, r * 2, r * 2); }),
    };
}
export class PixiScene {
    get lastDrawCalls() { return this.drawCalls; }
    get resolution() { return this.ready ? this.app.renderer.resolution : 1; }
    get activeTrailMeshCount() { return this.activeTrailMeshUsed; }
    constructor(canvas, engine) {
        this.canvas = canvas;
        this.engine = engine;
        this.app = new PIXI.Application();
        this.particleBuckets = new Map();
        this.particlesByShape = new Map();
        this.trailMeshes = [];
        this.trailPositions = [];
        this.trailDynamic = false;
        this.trailOnly = true;
        this.guideZone = {};
        this.guideCone = {};
        this.guidesDirty = true;
        this.lastGuideX = Number.NaN;
        this.lastGuideY = Number.NaN;
        this.tex = {};
        this.customTex = new Map();
        this.lastW = 0;
        this.lastH = 0;
        this.blend = "";
        this.maxDpr = 2;
        this.particleCap = POOL;
        this.renderScale = 1;
        this.trailMeshCap = TRAIL_CAP;
        this.trailStations = TRAIL_ST;
        this.activeTrailMeshUsed = 0;
        this.lastGizmoX = Number.NaN;
        this.lastGizmoY = Number.NaN;
        this.initialized = false;
        this.destroyed = false;
        this.drawCalls = 0;
        this.restoreDrawCallCounters = [];
        this.ready = false;
    }
    async init(options = {}) {
        this.maxDpr = options.maxDpr ?? 2;
        this.trailDynamic = options.dynamicTrails ?? false;
        await this.app.init({
            canvas: this.canvas,
            background: "#14151c",
            antialias: options.antialias ?? true,
            autoStart: false,
            autoDensity: true,
            resolution: Math.min(options.maxDpr ?? 1, window.devicePixelRatio || 1),
            powerPreference: "high-performance",
            roundPixels: true,
        });
        this.initialized = true;
        this.installDrawCallCounter();
        this.app.ticker.stop();
        this.world = new PIXI.Container();
        this.app.stage.addChild(this.world);
        this.tex = buildTextures();
        this.grid = new PIXI.Graphics();
        this.world.addChild(this.grid);
        this.guides = new PIXI.Graphics();
        this.world.addChild(this.guides);
        this.particleLayer = new PIXI.Container();
        this.world.addChild(this.particleLayer);
        this.trails = new PIXI.Graphics();
        this.trails.visible = !this.trailDynamic;
        this.world.addChild(this.trails);
        if (this.trailDynamic)
            this.createTrailMeshes();
        this.gizmo = new PIXI.Graphics();
        this.world.addChild(this.gizmo);
        this.ready = true;
    }
    /** Render from the viewport's shared animation-frame loop. */
    render() {
        if (!this.ready)
            return;
        this.drawCalls = 0;
        this.app.renderer.render({ container: this.app.stage });
    }
    setTransform(x, y, zoom) {
        if (!this.ready)
            return;
        this.world.position.set(x, y);
        this.world.scale.set(zoom);
    }
    setView(options) {
        if (options.grid !== undefined)
            this.grid.visible = options.grid;
        if (options.guides !== undefined)
            this.guides.visible = options.guides;
        if (options.guides !== undefined)
            this.gizmo.visible = options.guides;
        if (options.trailOnly !== undefined)
            this.trailOnly = options.trailOnly;
    }
    setGuides(zone, cone) {
        this.guideZone = { ...zone };
        this.guideCone = { ...cone };
        this.guidesDirty = true;
    }
    setQuality(maxDpr, particleCap = POOL, renderScale = 1) {
        this.maxDpr = Math.max(0.5, Math.min(2, maxDpr));
        this.particleCap = Math.max(1, Math.min(POOL, Math.floor(particleCap)));
        if (this.particleCap <= 200) {
            this.trailMeshCap = 8;
            this.trailStations = 9;
        }
        else if (this.particleCap <= 1500) {
            this.trailMeshCap = 160;
            this.trailStations = 17;
        }
        else {
            this.trailMeshCap = TRAIL_CAP;
            this.trailStations = TRAIL_ST;
        }
        this.renderScale = Math.max(0.5, Math.min(1, renderScale));
        if (this.ready)
            this.app.renderer.resolution = Math.min(this.maxDpr * this.renderScale, window.devicePixelRatio || 1);
    }
    resize(width, height, dpr = window.devicePixelRatio || 1) {
        if (!this.ready)
            return;
        this.app.renderer.resolution = Math.min(this.maxDpr * this.renderScale, dpr);
        this.app.renderer.resize(Math.max(1, width), Math.max(1, height));
        this.lastW = Math.max(1, width);
        this.lastH = Math.max(1, height);
        this.drawGrid(this.lastW, this.lastH);
    }
    destroy() {
        if (!this.initialized || this.destroyed)
            return;
        this.destroyed = true;
        this.app.ticker.stop();
        for (const restore of this.restoreDrawCallCounters)
            restore();
        this.restoreDrawCallCounters.length = 0;
        for (const bucket of this.particleBuckets.values())
            bucket.destroy({ children: true });
        this.particleBuckets.clear();
        this.particlesByShape.clear();
        for (const mesh of this.trailMeshes)
            mesh.destroy({ children: true });
        this.trailMeshes = [];
        this.trailPositions = [];
        for (const texture of this.customTex.values())
            texture.destroy(true);
        this.customTex.clear();
        for (const texture of Object.values(this.tex))
            texture.destroy(true);
        this.tex = {};
        this.ready = false;
        this.app.destroy({ removeView: false }, { children: true });
        this.world = null;
        this.particleLayer = null;
        this.trails = null;
        this.gizmo = null;
        this.grid = null;
        this.app = null;
        this.canvas = null;
    }
    normShape(shape) {
        const s = String(shape ?? "circle").toLowerCase();
        return Object.prototype.hasOwnProperty.call(this.tex, s) ? s : "circle";
    }
    /** Preload custom-shape image textures from refs (served by the preview server). */
    async preloadCustomRefs(refs) {
        const base = window.location.origin + window.location.pathname.replace(/\/[^\/]*$/, "/");
        for (const ref of refs) {
            if (this.customTex.has(ref))
                continue;
            try {
                const url = new URL(ref, base).href;
                const t = await PIXI.Texture.from(url);
                this.customTex.set(ref, t);
            }
            catch (e) {
                console.warn("[PixiScene] Failed to load custom texture:", ref, e);
            }
        }
    }
    /** Lookup a preloaded custom texture by ref; null when not loaded / missing. */
    customTextureFor(ref) {
        return this.customTex.get(ref) ?? null;
    }
    /** Pixi blend string for an effect mode (same fallbacks as the extension). */
    pixiBlend(mode) {
        switch (String(mode ?? "Normal")) {
            case "Additive": return "add";
            case "Multiply": return "multiply";
            case "Subtractive": return "erase";
            case "Screen": return "screen";
            case "Overlay": return "overlay";
            case "Lighten":
                if (!warnedPixiLightenFallback) {
                    warnedPixiLightenFallback = true;
                    console.warn("[Lempo viewport] PixiJS Lighten blending is unsupported; using Normal.");
                }
                return "normal";
            default: return "normal";
        }
    }
    drawGrid(W, H) {
        const g = this.grid;
        g.clear();
        const horizon = H * 0.42;
        g.strokeStyle = { width: 1, color: 0x3a3d55 };
        g.moveTo(0, horizon);
        g.lineTo(W, horizon);
        g.strokeStyle = { width: 1, color: 0x2c2e44 };
        for (let i = 1; i < 9; i++) {
            const y = horizon + (H - horizon) * Math.pow(i / 9, 1.6);
            g.moveTo(0, y);
            g.lineTo(W, y);
        }
        const ccx = W / 2;
        for (let i = -10; i <= 10; i++) {
            g.moveTo(ccx, horizon);
            g.lineTo(ccx + (i * W) / 14, H);
        }
        g.stroke();
    }
    installDrawCallCounter() {
        const renderer = this.app.renderer;
        const gl = renderer.gl;
        if (!gl)
            return;
        for (const name of ["drawArrays", "drawElements", "drawArraysInstanced", "drawElementsInstanced"]) {
            const original = gl[name];
            if (typeof original !== "function")
                continue;
            const scene = this;
            const wrapped = function (...args) {
                scene.drawCalls++;
                return original.apply(gl, args);
            };
            try {
                gl[name] = wrapped;
                this.restoreDrawCallCounters.push(() => { gl[name] = original; });
            }
            catch { /* Some browser WebGL bindings expose non-writable draw methods. */ }
        }
    }
    createTrailMeshes() {
        const indices = new Uint32Array((TRAIL_ST - 1) * 6);
        const uvs = new Float32Array(TRAIL_ST * 4);
        for (let i = 0; i < TRAIL_ST; i++) {
            uvs[i * 4] = i / (TRAIL_ST - 1);
            uvs[i * 4 + 1] = 0;
            uvs[i * 4 + 2] = i / (TRAIL_ST - 1);
            uvs[i * 4 + 3] = 1;
            if (i === TRAIL_ST - 1)
                continue;
            const k = i * 6, v = i * 2;
            indices.set([v, v + 1, v + 2, v + 1, v + 3, v + 2], k);
        }
        for (let i = 0; i < TRAIL_CAP; i++) {
            const positions = new Float32Array(TRAIL_ST * 4);
            const geometry = new PIXI.MeshGeometry({ positions, uvs, indices });
            const mesh = new PIXI.Mesh({ geometry, texture: PIXI.Texture.WHITE });
            mesh.tint = 0xffffff;
            mesh.alpha = 0;
            mesh.blendMode = "add";
            this.trailMeshes.push(mesh);
            this.trailPositions.push(positions);
            this.world.addChild(mesh);
        }
    }
    syncTrailMesh(mesh, positions, pts, cfg, wlut, grad) {
        const ids = strideIndices(pts.length, this.trailStations - 1);
        if (ids.length < 2) {
            mesh.alpha = 0;
            return;
        }
        let r = 0, g = 0, b = 0, samples = 0;
        let lastX = 0, lastY = 0;
        for (let i = 0; i < this.trailStations; i++) {
            const station = Math.min(i, ids.length - 1);
            const t = i / (this.trailStations - 1);
            const pt = pts[ids[station]];
            const prev = pts[ids[Math.max(0, station - 1)]];
            const next = pts[ids[Math.min(ids.length - 1, station + 1)]];
            const dx = next.x - prev.x, dy = next.y - prev.y;
            const length = Math.hypot(dx, dy) || 1;
            const half = Math.max(0.5, flooredWidth(t, cfg, wlut) / 2);
            const nx = -dy / length * half, ny = dx / length * half;
            const j = i * 4;
            positions[j] = pt.x + nx;
            positions[j + 1] = pt.y + ny;
            positions[j + 2] = pt.x - nx;
            positions[j + 3] = pt.y - ny;
            lastX = pt.x;
            lastY = pt.y;
            const [cr, cg, cb] = lutColor(grad, t);
            r += cr;
            g += cg;
            b += cb;
            samples++;
        }
        for (let i = this.trailStations; i < TRAIL_ST; i++) {
            const j = i * 4;
            positions[j] = positions[j + 2] = lastX;
            positions[j + 1] = positions[j + 3] = lastY;
        }
        mesh.geometry.getBuffer("aPosition").update();
        mesh.tint = (Math.round(r / samples) << 16) | (Math.round(g / samples) << 8) | Math.round(b / samples);
        mesh.alpha = Math.max(0, Math.min(1, cfg.intensity));
    }
    /** One ribbon as flat quads (glow + outer + core per segment). */
    drawRibbon(g, pts, cfg, wlut, grad, now, key) {
        const n = pts.length;
        const idx = strideIndices(n, this.trailStations - 1);
        const S = idx.length;
        if (S < 2)
            return;
        let acc = 0;
        const ks = String(key);
        for (let i = 0; i < ks.length; i++)
            acc += ks.charCodeAt(i);
        const fl = flickerFactor(now, cfg.flickerHz, cfg.flickerAmt, (acc % 1000) / 1000);
        // station frames (2D normals, head = newest = last point)
        const fx = [], fy = [];
        const nx = [], ny = [];
        const tw = [];
        const te = [];
        const tc = [];
        const ta = [];
        let lx = 1, ly = 0;
        for (let s = 0; s < S; s++) {
            const p = pts[idx[s]];
            const t = 1 - idx[s] / (n - 1);
            const p0 = pts[idx[Math.max(0, s - 1)]];
            const p1 = pts[idx[Math.min(S - 1, s + 1)]];
            let dx = p1.x - p0.x, dy = p1.y - p0.y;
            const dl = Math.hypot(dx, dy);
            if (dl > 1e-6) {
                lx = -dy / dl;
                ly = dx / dl;
            }
            const w = flooredWidth(t, cfg, wlut);
            const [r, gg, b, a] = lutColor(grad, t);
            fx.push(p.x);
            fy.push(p.y);
            nx.push(lx);
            ny.push(ly);
            tw.push(w);
            te.push(outerColor([r, gg, b], cfg.edgeColor, cfg.intensity));
            tc.push(coreColor([r, gg, b], cfg.coreColor, cfg.intensity));
            ta.push(Math.max(0, Math.min(1, (a / 255) * fl)));
        }
        const quad = (half, col, alpha) => {
            for (let s = 0; s < S - 1; s++) {
                const h0 = half(s), h1 = half(s + 1);
                const c0 = col(s), c1 = col(s + 1);
                const a0 = alpha(s), a1 = alpha(s + 1);
                if (Math.max(a0, a1) <= 0)
                    continue;
                const am = (a0 + a1) / 2;
                const rm = Math.round((c0[0] + c1[0]) / 2);
                const gm = Math.round((c0[1] + c1[1]) / 2);
                const bm = Math.round((c0[2] + c1[2]) / 2);
                g.poly([
                    fx[s] + nx[s] * h0, fy[s] + ny[s] * h0,
                    fx[s] - nx[s] * h0, fy[s] - ny[s] * h0,
                    fx[s + 1] - nx[s + 1] * h1, fy[s + 1] - ny[s + 1] * h1,
                    fx[s + 1] + nx[s + 1] * h1, fy[s + 1] + ny[s + 1] * h1,
                ]).fill({ color: (rm << 16) | (gm << 8) | bm, alpha: am });
            }
        };
        const gw = Math.max(0, cfg.glowWidth);
        const ga = Math.max(0, Math.min(1, cfg.glowAlpha));
        if (gw > 0 && ga > 0) {
            quad((s) => tw[s] / 2 + gw, (s) => te[s], (s) => ta[s] * ga);
        }
        quad((s) => tw[s] / 2, (s) => te[s], (s) => ta[s]);
        const cw = Math.max(0, Math.min(1, cfg.coreWidth));
        if (cw > 0) {
            quad((s) => (tw[s] / 2) * cw, (s) => tc[s], (s) => ta[s]);
        }
    }
    /** Sync sprites from engine state; rendering is driven by ViewportController. */
    sync(ex, ey) {
        if (!this.ready)
            return;
        // Lazily preload any custom-shape image textures not yet loaded (covers
        // the boot race where pixi.init() finishes after the first applyEffect).
        const pending = this.engine.customImageRefs?.().filter((r) => !this.customTex.has(r));
        if (pending.length)
            this.preloadCustomRefs(pending);
        const W = Math.max(1, Math.round(this.canvas.clientWidth || 1));
        const H = Math.max(1, Math.round(this.canvas.clientHeight || 1));
        if (W !== this.lastW || H !== this.lastH) {
            this.lastW = W;
            this.lastH = H;
            const dpr = Math.min(this.maxDpr * this.renderScale, window.devicePixelRatio || 1);
            this.app.renderer.resolution = dpr;
            this.app.renderer.resize(W, H);
            this.drawGrid(W, H);
            this.guidesDirty = true;
        }
        const frame = this.engine.writeFrame();
        const n = Math.min(frame.count, POOL, this.particleCap);
        const wantBlend = this.pixiBlend(this.engine.blendingMode());
        if (wantBlend !== this.blend) {
            this.blend = wantBlend;
            for (const bucket of this.particleBuckets.values())
                bucket.blendMode = wantBlend;
        }
        const hideDots = this.trailOnly && this.engine.trailsHideDots();
        const grouped = new Map();
        const textures = new Map();
        // One lazily grown ParticleContainer per shape keeps texture state shared
        // within a batch while the total live particle capacity stays bounded.
        const M = 96;
        for (let i = 0; i < n; i++) {
            if (hideDots)
                continue;
            const p = i * 3;
            const x = frame.position[p], y = frame.position[p + 1];
            if (x < -M || y < -M || x > W + M || y > H + M) {
                continue;
            }
            const shape = this.normShape(SHAPE_ORDER[frame.shape[i]]);
            const ref = shape === "custom" ? this.engine.customRefAt(frame.age[i]) : null;
            const texture = ref ? this.customTextureFor(ref) : null;
            const bucketKey = texture && ref ? `custom:${ref}` : shape;
            const entries = grouped.get(bucketKey) ?? [];
            textures.set(bucketKey, texture ?? this.tex[shape]);
            const color = ((Math.max(0, Math.min(255, Math.round(frame.alpha[i] * 255))) << 24) |
                (frame.color[p] << 16) | (frame.color[p + 1] << 8) | frame.color[p + 2]) >>> 0;
            entries.push({ x, y, size: Math.max(0.5, frame.size[i] / TEX_R), color });
            grouped.set(bucketKey, entries);
        }
        for (const [shape, entries] of grouped) {
            let bucket = this.particleBuckets.get(shape);
            let particles = this.particlesByShape.get(shape);
            if (!bucket || !particles) {
                bucket = new PIXI.ParticleContainer({
                    texture: textures.get(shape),
                    dynamicProperties: { position: true, vertex: true, color: true, rotation: false, uvs: false },
                    roundPixels: true,
                });
                bucket.blendMode = wantBlend;
                particles = [];
                this.particleBuckets.set(shape, bucket);
                this.particlesByShape.set(shape, particles);
                this.particleLayer.addChild(bucket);
            }
            while (particles.length < entries.length) {
                const particle = new PIXI.Particle({ texture: textures.get(shape), anchorX: 0.5, anchorY: 0.5 });
                particles.push(particle);
                bucket.addParticle(particle);
            }
            for (let i = 0; i < particles.length; i++) {
                const particle = particles[i];
                const entry = entries[i];
                if (!entry) {
                    particle.scaleX = 0;
                    particle.scaleY = 0;
                    continue;
                }
                particle.x = entry.x;
                particle.y = entry.y;
                particle.scaleX = entry.size;
                particle.scaleY = entry.size;
                particle.color = entry.color;
            }
        }
        for (const [shape, particles] of this.particlesByShape) {
            if (!grouped.has(shape))
                for (const particle of particles) {
                    particle.scaleX = 0;
                    particle.scaleY = 0;
                }
        }
        // ribbons (cleared + redrawn every frame; hidden without a block)
        const gz0 = this.trails;
        if (!this.trailDynamic)
            gz0.clear();
        const tf = this.engine.trailFrame(this.trailMeshCap);
        if (tf) {
            const list = tf.trails;
            const use = Math.min(list.length, this.trailMeshCap);
            for (let r = 0; r < use; r++) {
                const tr = list[r];
                if (this.trailDynamic)
                    this.syncTrailMesh(this.trailMeshes[r], this.trailPositions[r], tr.pts, tf.cfg, tf.wlut, tf.grad);
                else
                    this.drawRibbon(gz0, tr.pts, tf.cfg, tf.wlut, tf.grad, tf.now, tr.key);
            }
            if (this.trailDynamic)
                for (let r = use; r < this.activeTrailMeshUsed; r++)
                    this.trailMeshes[r].alpha = 0;
            this.activeTrailMeshUsed = use;
        }
        else if (this.trailDynamic) {
            for (let r = 0; r < this.activeTrailMeshUsed; r++)
                this.trailMeshes[r].alpha = 0;
            this.activeTrailMeshUsed = 0;
        }
        // emitter gizmo (X red / Y blue)
        if (ex !== this.lastGizmoX || ey !== this.lastGizmoY) {
            this.lastGizmoX = ex;
            this.lastGizmoY = ey;
            const gz = this.gizmo;
            gz.clear();
            gz.rect(ex, ey - 2, 95, 4);
            gz.fill({ color: 0xff3b3b });
            gz.rect(ex - 2, ey - 95, 4, 95);
            gz.fill({ color: 0x2f6bff });
        }
        if (this.guidesDirty || ex !== this.lastGuideX || ey !== this.lastGuideY) {
            this.lastGuideX = ex;
            this.lastGuideY = ey;
            this.drawEmitterGuides(ex, ey);
        }
    }
    drawEmitterGuides(ex, ey) {
        const g = this.guides;
        g.clear();
        const zone = this.guideZone, cone = this.guideCone;
        if (zone.showZone !== false) {
            const shape = String(zone.shape ?? "circle").toLowerCase();
            const rotation = Number(zone.rotation ?? zone.rotationZ ?? 0) * Math.PI / 180;
            const cs = Math.cos(rotation), sn = Math.sin(rotation);
            g.strokeStyle = { color: 0x4d9fff, alpha: 0.9, width: 1.5 };
            if (shape === "rectangle" || shape === "box") {
                const hw = Math.max(0, Number(zone.width ?? 100)) / 2;
                const hh = Math.max(0, Number(zone.height ?? 60)) / 2;
                const corners = [[-hw, -hh], [hw, -hh], [hw, hh], [-hw, hh]];
                corners.forEach(([x, y], i) => {
                    const px = ex + x * cs - y * sn, py = ey + x * sn + y * cs;
                    if (i === 0)
                        g.moveTo(px, py);
                    else
                        g.lineTo(px, py);
                });
                g.closePath();
                g.stroke();
            }
            else if (shape === "line") {
                const half = Math.max(0, Number(zone.length ?? 100)) / 2;
                g.moveTo(ex - half * cs, ey - half * sn);
                g.lineTo(ex + half * cs, ey + half * sn);
                g.stroke();
            }
            else if (shape !== "point") {
                g.circle(ex, ey, Math.max(2, Number(zone.radius ?? 50))).stroke();
            }
            else {
                g.circle(ex, ey, 3).stroke();
            }
        }
        if (cone.showCone !== false) {
            const spread = Math.max(0, Math.min(360, Number(cone.spread ?? 90)));
            if (spread < 360) {
                const direction = Number(cone.direction ?? cone.directionZ ?? 0);
                const start = direction - spread / 2, length = 110;
                const toPoint = (angle) => {
                    const r = angle * Math.PI / 180;
                    return [ex + Math.cos(r) * length, ey + Math.sin(r) * length];
                };
                g.strokeStyle = { color: 0xffd166, alpha: 0.9, width: 1.5 };
                const [x1, y1] = toPoint(start), [x2, y2] = toPoint(start + spread);
                g.moveTo(ex, ey);
                g.lineTo(x1, y1);
                g.moveTo(ex, ey);
                g.lineTo(x2, y2);
                for (let i = 0; i <= 16; i++) {
                    const [x, y] = toPoint(start + spread * i / 16);
                    if (i === 0)
                        g.moveTo(x, y);
                    else
                        g.lineTo(x, y);
                }
                g.stroke();
            }
        }
        this.guidesDirty = false;
    }
}
