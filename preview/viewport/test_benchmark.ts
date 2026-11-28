import { PixiViewport } from "./pixi/PixiViewport.js";
import { ThreeViewport } from "./three/ThreeViewport.js";
import type { EffectJSON, Mode, Viewport } from "./Viewport.js";

const host = document.querySelector<HTMLElement>("#host")!;

declare global {
  interface Window {
    measureViewportCase: (scenario: BenchmarkScenario) => Promise<BenchmarkResult>;
  }
}

interface BenchmarkScenario { mode: Mode; effect: EffectJSON; warmupMs: number; durationMs: number; }
interface BenchmarkResult {
  samples: number; frameP50Ms: number; frameP95Ms: number; cpuP50Ms: number; cpuP95Ms: number;
  drawCalls: number; triangles: number; particles: number; particlesCap: number; heapBytes: number | null;
}

window.measureViewportCase = async ({ mode, effect, warmupMs, durationMs }: BenchmarkScenario): Promise<BenchmarkResult> => {
  const viewport: Viewport = mode === "3d" ? new ThreeViewport() : new PixiViewport();
  viewport.mount(host);
  viewport.setQuality("low");
  viewport.setRenderScale(0.5);
  const startWait = performance.now();
  while (mode === "2d" && !(viewport as unknown as { sceneAdapter: { ready: boolean } }).sceneAdapter.ready) {
    if (performance.now() - startWait > 15_000) throw new Error("PixiJS initialization timed out");
    await new Promise((resolve) => window.setTimeout(resolve, 20));
  }
  viewport.setView({ grid: false, guides: false, stats: false });
  viewport.setEffect(effect);
  viewport.play();
  const frames: number[] = [];
  const cpu: number[] = [];
  let firstTime = 0, lastTime = 0, measuredAt = 0;
  const result = await new Promise<BenchmarkResult>((resolve) => {
    const frame = (now: number): void => {
      if (!firstTime) { firstTime = now; lastTime = now; }
      const frameMs = now - lastTime;
      lastTime = now;
      const cpuStart = performance.now();
      viewport.update(Math.min(1 / 20, Math.max(0, frameMs / 1000)));
      viewport.render();
      const cpuMs = performance.now() - cpuStart;
      if (now - firstTime >= warmupMs) {
        if (!measuredAt) measuredAt = now;
        frames.push(frameMs); cpu.push(cpuMs);
      }
      if (measuredAt && now - measuredAt >= durationMs) {
        const scene = (viewport as unknown as { sceneAdapter?: { lastDrawCalls?: number; activeTrailMeshCount?: number; renderer?: { info?: { render?: { calls?: number; triangles?: number } } } } }).sceneAdapter;
        const rendererInfo = (viewport as unknown as { renderer?: { info?: { render?: { calls?: number; triangles?: number } } } }).renderer?.info?.render;
        const engine = (viewport as unknown as { engine?: { activeCount?: number } }).engine;
        const particles = engine?.activeCount ?? 0;
        resolve({
          samples: frames.length,
          frameP50Ms: quantile(frames, 0.50), frameP95Ms: quantile(frames, 0.95),
          cpuP50Ms: quantile(cpu, 0.50), cpuP95Ms: quantile(cpu, 0.95),
          drawCalls: scene?.lastDrawCalls ?? rendererInfo?.calls ?? 0,
          triangles: scene?.renderer?.info?.render?.triangles ?? rendererInfo?.triangles ?? particles * 2 + (scene?.activeTrailMeshCount ?? 0) * 32,
          particles, particlesCap: 200,
          heapBytes: (performance as Performance & { memory?: { usedJSHeapSize: number } }).memory?.usedJSHeapSize ?? null,
        });
        return;
      }
      requestAnimationFrame(frame);
    };
    requestAnimationFrame(frame);
  });
  viewport.pause();
  viewport.dispose();
  return result;
};

function quantile(values: number[], q: number): number {
  if (!values.length) return 0;
  values.sort((a, b) => a - b);
  return values[Math.min(values.length - 1, Math.ceil(values.length * q) - 1)];
}
