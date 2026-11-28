import { QualityManager, type Quality } from "./QualityManager.js";
import { ThreeViewport } from "./three/ThreeViewport.js";
import { PixiViewport } from "./pixi/PixiViewport.js";
import type {
  EffectJSON, Mode, PatchOp, Tier, Tool, Viewport, ViewportEventPayload,
} from "./Viewport.js";

const MAX_DT = 1 / 20;
const FIXED_DT = 1 / 60;
const MAX_STEPS = 3;

export interface FrameContext { now: number; dt: number; }
export type FrameHandler = (context: FrameContext) => void;

/** Owns viewport selection and the only animation-frame scheduler. */
export class ViewportController {
  readonly quality = new QualityManager();
  private viewport: Viewport | null = null;
  private mode: Mode | null = null;
  private frameHandler: FrameHandler | null = null;
  private frameId = 0;
  private lastTime = 0;
  private accumulator = 0;
  private dirty = true;
  private playing = false;
  private interactionActive = false;
  private disposed = false;
  private host: HTMLElement | null = null;
  private qualityToast: HTMLElement | null = null;
  private qualityToastTimer = 0;
  private capNotice: HTMLElement | null = null;
  private requestedParticleCount = 0;

  constructor(private readonly doc: Document = document) {
    doc.addEventListener("visibilitychange", this.onVisibilityChange);
  }

  setFrameHandler(handler: FrameHandler): void { this.frameHandler = handler; }
  setContinuous(playing: boolean): void {
    this.playing = playing;
    if (playing) this.invalidate();
    else this.requestIfNeeded();
  }

  setViewport(viewport: Viewport, element: HTMLElement): void {
    this.viewport?.dispose();
    this.viewport = viewport;
    this.host = element;
    viewport.mount(element);
    if (this.playing) viewport.play(); else viewport.pause();
    this.invalidate();
  }

  setMode(mode: Mode, element: HTMLElement): void {
    if (this.mode === mode && this.viewport) return;
    const viewport: Viewport = mode === "3d"
      ? new ThreeViewport(() => this.invalidate(), (active) => this.setInteractionActive(active))
      : new PixiViewport(() => this.invalidate(), (active) => this.setInteractionActive(active));
    this.setViewport(viewport, element);
    this.mode = mode;
    this.viewport?.setQuality(this.quality.currentTier);
    this.viewport?.setRenderScale(this.quality.scale);
    this.refreshCapNotice();
  }

  setEffect(effect: EffectJSON): void {
    this.requestedParticleCount = Math.max(0, Math.floor(Number(effect.emitter?.maxParticles ?? 300)));
    this.requireViewport().setEffect(effect);
    this.refreshCapNotice();
    this.invalidate();
  }
  patch(ops: PatchOp[]): void {
    this.requireViewport().patch(ops);
    for (const op of ops) {
      if (op.path === "/emitter/maxParticles") {
        const value = Number(op.value);
        if (Number.isFinite(value)) this.requestedParticleCount = Math.max(0, Math.floor(value));
      } else if (op.path === "/emitter") {
        const emitter = op.value as { maxParticles?: unknown } | null;
        if (emitter && typeof emitter === "object") {
          this.requestedParticleCount = Math.max(0, Math.floor(Number(emitter.maxParticles ?? 300)));
        }
      }
    }
    this.refreshCapNotice();
    this.invalidate();
  }
  onEmitterMoved(callback: (position: ViewportEventPayload["emitterMoved"]) => void): () => void {
    return this.requireViewport().on("emitterMoved", callback);
  }
  setTool(tool: Tool): void { this.requireViewport().setTool(tool); this.invalidate(); }
  setView(opts: { grid?: boolean; guides?: boolean; stats?: boolean; trailOnly?: boolean }): void {
    this.requireViewport().setView(opts);
    this.invalidate();
  }
  setQuality(quality: Quality): void {
    this.quality.setQuality(quality);
    this.viewport?.setQuality(quality === "auto" ? this.quality.currentTier : quality);
    this.viewport?.setRenderScale(this.quality.scale);
    this.refreshCapNotice();
    this.invalidate();
  }
  setInteractionActive(active: boolean): void { this.interactionActive = active; }
  resize(w: number, h: number, dpr: number): void {
    this.viewport?.resize(w, h, dpr);
    this.invalidate();
  }
  play(): void { this.playing = true; this.viewport?.play(); this.invalidate(); }
  pause(): void { this.playing = false; this.viewport?.pause(); this.requestIfNeeded(); }
  restart(): void { this.viewport?.restart(); this.invalidate(); }
  seek(t: number): void { this.viewport?.seek(t); this.invalidate(); }
  invalidate(): void { this.dirty = true; this.requestIfNeeded(); }

  dispose(): void {
    this.disposed = true;
    if (this.frameId) cancelAnimationFrame(this.frameId);
    this.frameId = 0;
    this.doc.removeEventListener("visibilitychange", this.onVisibilityChange);
    if (this.qualityToastTimer) window.clearTimeout(this.qualityToastTimer);
    this.qualityToast?.remove();
    this.qualityToast = null;
    this.capNotice?.remove();
    this.capNotice = null;
    this.host = null;
    this.viewport?.dispose();
    this.viewport = null;
    this.mode = null;
  }

  private requireViewport(): Viewport {
    if (!this.viewport) throw new Error("No viewport has been mounted");
    return this.viewport;
  }

  private onVisibilityChange = (): void => {
    this.lastTime = 0;
    if (this.doc.visibilityState === "visible") this.invalidate();
    else if (this.frameId) { cancelAnimationFrame(this.frameId); this.frameId = 0; }
  };

  private requestIfNeeded(): void {
    if (this.disposed || this.doc.visibilityState === "hidden" || this.frameId) return;
    if (!this.playing && !this.dirty) return;
    this.frameId = requestAnimationFrame(this.onAnimationFrame);
  }

  private onAnimationFrame = (now: number): void => {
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
      } else if (this.dirty) {
        // Let control animations (for example ViewHelper camera snaps) advance
        // on invalidated frames while the particle simulation is paused.
        this.viewport.update(elapsed);
      }
      this.viewport.render();
      this.dirty = false;
    } else if (this.frameHandler) {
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
      if (rank[this.quality.currentTier] < rank[previousTier]) this.showQualityToast();
    }
    this.requestIfNeeded();
  };

  private showQualityToast(): void {
    if (!this.host) return;
    if (!this.qualityToast) {
      this.qualityToast = this.doc.createElement("div");
      this.qualityToast.setAttribute("role", "status");
      this.qualityToast.style.cssText = "position:fixed;right:20px;bottom:20px;z-index:2147483647;padding:7px 10px;border-radius:5px;background:#20232ddd;color:#fff;font:12px sans-serif;pointer-events:none";
      this.host.appendChild(this.qualityToast);
    }
    this.qualityToast.textContent = "Quality lowered for performance";
    this.qualityToast.hidden = false;
    if (this.qualityToastTimer) window.clearTimeout(this.qualityToastTimer);
    this.qualityToastTimer = window.setTimeout(() => {
      if (this.qualityToast) this.qualityToast.hidden = true;
      this.qualityToastTimer = 0;
    }, 2200);
  }

  private refreshCapNotice(): void {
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
