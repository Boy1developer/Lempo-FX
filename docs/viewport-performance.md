# Viewport performance gate

Phase 5 performance acceptance is measured in Chromium against the built-in
Explosion, Fire, Rain, and Snow templates in both 2D and 3D, plus a 3D stress
case with up to 2,000 particles, trails, and force fields. The browser displays
the low quality tier at half render scale for this gate.

## Limits

| Run | Limit |
| --- | --- |
| Normal renderer | Each template/mode p95 stays within the Phase 0 p95 plus `max(2 ms, 10%)`; the stress case is capped at 20 ms |
| 6× CPU throttle | p95 ≤ 34 ms |
| SwiftShader software WebGL | p95 ≤ 34 ms |

The 34 ms limit represents the plan's 30 FPS target (33.3 ms) with one 60 Hz
Chromium timer-quantization step. The recorded p95 values are quantized to about
16.7 ms intervals. The harness also records update/render CPU time, draw calls,
triangles, active particles, and browser heap when exposed.

The full run warms each scene for four seconds and measures for ten seconds.
It records at least 100 animation-frame samples per scene and condition. The
report is written to `bench/viewport-benchmark.json` and uploaded as a CI
artifact, including on failed runs. The quick option is a diagnostic smoke run
only; it deliberately skips the acceptance thresholds.

## Accepted run (2026-11-28)

The committed report contains 27 measurements (nine scenes × three conditions),
with 326–602 samples per measurement. Maximum p95 was 16.8 ms normal, 33.4 ms
under 6× CPU throttle, and 33.4 ms with SwiftShader. All three conditions meet
their limits. For the matched built-in templates, normal p95 ranged from
16.7–16.8 ms and stayed within the Phase 0 baseline allowance.

The stress measurement led to tuning the low tier from its initial 600-particle
cap to 200, with trails capped at eight ribbons and eight segments. The preview
cap is separate from simulation exports and is surfaced by the viewport's
capped-preview notice. The renderer's adaptive quality manager now includes the
animation-frame interval as well as update/render work when it evaluates load.

## Run locally

```sh
npm ci
npx playwright install chromium
npm run bench:viewport
```

Use `npm run bench:viewport -- --quick` for a shorter diagnostic run. Do not use
its result as the Phase 5 acceptance report.
