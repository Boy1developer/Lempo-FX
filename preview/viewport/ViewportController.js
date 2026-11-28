import { QualityManager } from "./QualityManager.js";
import { ThreeViewport } from "./three/ThreeViewport.js";
import { PixiViewport } from "./pixi/PixiViewport.js";
const MAX_DT = 1 / 20;
const FIXED_DT = 1 / 60;
const MAX_STEPS = 3;
/** Owns viewport selection and the only animation-frame scheduler. */
export class ViewportController {
    constructor(doc = document) {
        this.doc = doc;
        this.quality = new QualityManager();
        this.viewport = null;
        this.mode = null;
        this.frameHandler = null;
        this.frameId = 0;
        this.lastTime = 0;
        this.accumulator = 0;
        this.dirty = true;
        this.playing = false;
        this.interactionActive = false;
        this.disposed = false;
        this.host = null;
        this.qualityToast = null;
        this.qualityToastTimer = 0;
        this.capNotice = null;
        this.requestedParticleCount = 0;
        this.onVisibilityChange = () => {
            this.lastTime = 0;
            if (this.doc.visibilityState === "visible")
                this.invalidate();
            else if (this.frameId) {
                cancelAnimationFrame(this.frameId);
                this.frameId = 0;
            }
        };
        this.onAnimationFrame = (now) => {
            this.frameId = 0;
            const elapsed = this.lastTime ? Math.min(MAX_DT, Math.max(0, (now - this.lastTime) / 1000)) : 0;
            this.lastTime = now;
            const frameStart = performance.now();
            if (this.viewport && (this.playing || this.dirty)) {
                if (this.playing) {
                    this.accumulator = Math.min(this.accumulator + elapsed, FIXED_DT * MAX_STEPS);
                    let steps = 0;
                    while (this.accumulator >= FIXED_DT && steps < MAX_STEPS) {
                        this.viewport.update(FIXED_DT);
                        this.accumulator -= FIXED_DT;
                        steps++;
                    }
                }
                else if (this.dirty) {
                    // Let control animations (for example ViewHelper camera snaps) advance
                    // on invalidated frames while the particle simulation is paused.
                    this.viewport.update(elapsed);
                }
                this.viewport.render();
                this.dirty = false;
            }
            else if (this.frameHandler) {
                this.frameHandler({ now, dt: elapsed });
                this.dirty = false;
            }
            const previousTier = this.quality.currentTier;
            const frameMs = Math.max(performance.now() - frameStart, elapsed * 1000);
            if (!this.interactionActive && this.quality.recordFrame(frameMs, elapsed)) {
                this.viewport?.setQuality(this.quality.currentTier);
                this.viewport?.setRenderScale(this.quality.scale);
                this.refreshCapNotice();
                const rank = { low: 0, medium: 1, high: 2 };
                if (rank[this.quality.currentTier] < rank[previousTier])
                    this.showQualityToast();
            }
            this.requestIfNeeded();
        };
        doc.addEventListener("visibilitychange", this.onVisibilityChange);
    }
    setFrameHandler(handler) { this.frameHandler = handler; }
    setContinuous(playing) {
        this.playing = playing;
        if (playing)
            this.invalidate();
        else
            this.requestIfNeeded();
    }
    setViewport(viewport, element) {
        this.viewport?.dispose();
        this.viewport = viewport;
        this.host = element;
        viewport.mount(element);
        if (this.playing)
            viewport.play();
        else
            viewport.pause();
        this.invalidate();
    }
    setMode(mode, element) {
        if (this.mode === mode && this.viewport)
            return;
        const viewport = mode === "3d"
            ? new ThreeViewport(() => this.invalidate(), (active) => this.setInteractionActive(active))
            : new PixiViewport(() => this.invalidate(), (active) => this.setInteractionActive(active));
        this.setViewport(viewport, element);
        this.mode = mode;
        this.viewport?.setQuality(this.quality.currentTier);
        this.viewport?.setRenderScale(this.quality.scale);
        this.refreshCapNotice();
    }
    setEffect(effect) {
        this.requestedParticleCount = Math.max(0, Math.floor(Number(effect.emitter?.maxParticles ?? 300)));
        this.requireViewport().setEffect(effect);
        this.refreshCapNotice();
        this.invalidate();
    }
    patch(ops) {
        this.requireViewport().patch(ops);
        for (const op of ops) {
            if (op.path === "/emitter/maxParticles") {
                const value = Number(op.value);
                if (Number.isFinite(value))
                    this.requestedParticleCount = Math.max(0, Math.floor(value));
            }
            else if (op.path === "/emitter") {
                const emitter = op.value;
                if (emitter && typeof emitter === "object") {
                    this.requestedParticleCount = Math.max(0, Math.floor(Number(emitter.maxParticles ?? 300)));
                }
            }
        }
        this.refreshCapNotice();
        this.invalidate();
    }
    onEmitterMoved(callback) {
        return this.requireViewport().on("emitterMoved", callback);
    }
    setTool(tool) { this.requireViewport().setTool(tool); this.invalidate(); }
    setView(opts) {
        this.requireViewport().setView(opts);
        this.invalidate();
    }
    setQuality(quality) {
        this.quality.setQuality(quality);
        this.viewport?.setQuality(quality === "auto" ? this.quality.currentTier : quality);
        this.viewport?.setRenderScale(this.quality.scale);
        this.refreshCapNotice();
        this.invalidate();
    }
    setInteractionActive(active) { this.interactionActive = active; }
    resize(w, h, dpr) {
        this.viewport?.resize(w, h, dpr);
        this.invalidate();
    }
    play() { this.playing = true; this.viewport?.play(); this.invalidate(); }
    pause() { this.playing = false; this.viewport?.pause(); this.requestIfNeeded(); }
    restart() { this.viewport?.restart(); this.invalidate(); }
    seek(t) { this.viewport?.seek(t); this.invalidate(); }
    invalidate() { this.dirty = true; this.requestIfNeeded(); }
    dispose() {
        this.disposed = true;
        if (this.frameId)
            cancelAnimationFrame(this.frameId);
        this.frameId = 0;
        this.doc.removeEventListener("visibilitychange", this.onVisibilityChange);
        if (this.qualityToastTimer)
            window.clearTimeout(this.qualityToastTimer);
        this.qualityToast?.remove();
        this.qualityToast = null;
        this.capNotice?.remove();
        this.capNotice = null;
        this.host = null;
        this.viewport?.dispose();
        this.viewport = null;
        this.mode = null;
    }
    requireViewport() {
        if (!this.viewport)
            throw new Error("No viewport has been mounted");
        return this.viewport;
    }
    requestIfNeeded() {
        if (this.disposed || this.doc.visibilityState === "hidden" || this.frameId)
            return;
        if (!this.playing && !this.dirty)
            return;
        this.frameId = requestAnimationFrame(this.onAnimationFrame);
    }
    showQualityToast() {
        if (!this.host)
            return;
        if (!this.qualityToast) {
            this.qualityToast = this.doc.createElement("div");
            this.qualityToast.setAttribute("role", "status");
            this.qualityToast.style.cssText = "position:fixed;right:20px;bottom:20px;z-index:2147483647;padding:7px 10px;border-radius:5px;background:#20232ddd;color:#fff;font:12px sans-serif;pointer-events:none";
            this.host.appendChild(this.qualityToast);
        }
        this.qualityToast.textContent = "Quality lowered for performance";
        this.qualityToast.hidden = false;
        if (this.qualityToastTimer)
            window.clearTimeout(this.qualityToastTimer);
        this.qualityToastTimer = window.setTimeout(() => {
            if (this.qualityToast)
                this.qualityToast.hidden = true;
            this.qualityToastTimer = 0;
        }, 2200);
    }
    refreshCapNotice() {
        const cap = this.quality.profile.particleCap;
        if (!this.host || this.requestedParticleCount <= cap) {
            this.capNotice?.remove();
            this.capNotice = null;
            return;
        }
        if (!this.capNotice) {
            this.capNotice = this.doc.createElement("div");
            this.capNotice.setAttribute("role", "status");
            this.capNotice.style.cssText = "position:fixed;left:50%;top:42px;transform:translateX(-50%);z-index:2147483647;padding:7px 10px;border-radius:5px;background:#6b4d12ee;color:#fff;font:12px sans-serif;pointer-events:none;white-space:nowrap";
            this.host.appendChild(this.capNotice);
        }
        this.capNotice.textContent = `Preview capped: ${cap} / ${this.requestedParticleCount} particles`;
    }
}
