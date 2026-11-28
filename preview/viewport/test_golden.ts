import { ViewportController } from "./ViewportController.js";
import type { EffectJSON, Mode, Viewport } from "./Viewport.js";

const host = document.querySelector<HTMLElement>("#host")!;
const controller = new ViewportController();

declare global {
  interface Window {
    captureViewportCase: (scenario: GoldenScenario) => Promise<void>;
  }
}

interface GoldenScenario { mode: Mode; effect: EffectJSON; seconds: number; }

window.captureViewportCase = async ({ mode, effect, seconds }: GoldenScenario): Promise<void> => {
  controller.setMode(mode, host);
  controller.pause();
  controller.setQuality("low");
  const viewport = (controller as unknown as { viewport: Viewport }).viewport;
  const start = performance.now();
  while (mode === "2d" && !(viewport as unknown as { sceneAdapter: { ready: boolean } }).sceneAdapter.ready) {
    if (performance.now() - start > 15_000) throw new Error("PixiJS initialization timed out");
    await new Promise((resolve) => window.setTimeout(resolve, 20));
  }
  controller.setView({ grid: false, guides: false, stats: false });
  controller.setEffect(effect);
  controller.seek(seconds);
  await new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve())));
  viewport.render();
};

window.addEventListener("pagehide", () => controller.dispose(), { once: true });
