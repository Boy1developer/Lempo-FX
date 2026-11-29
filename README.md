<div align="center">

<img src="assets/app_icon.png" alt="Lempo Particle Editor icon" width="160">

# Lempo Particle FX

**Design stunning 2D & 3D particle effects visually — and play them in GDevelop.**

A standalone desktop editor with real-time GPU preview, paired with the **Advanced Particle Emitter** extension for GDevelop.

[![Version](https://img.shields.io/badge/version-0.2.0-orange?style=for-the-badge)](https://github.com/Boy1developer/Lempo-Particle-Editor/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-green?style=for-the-badge)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows-0078D6?style=for-the-badge&logo=windows)](https://github.com/Boy1developer/Lempo-Particle-Editor/releases)
[![GDevelop](https://img.shields.io/badge/GDevelop-extension-6c5ce7?style=for-the-badge)](https://gdevelop.io)
[![itch.io](https://img.shields.io/badge/itch.io-lempo--fx-fa5c5c?style=for-the-badge&logo=itchdotio&logoColor=white)](https://eg-dev1.itch.io/lempo-fx)
[![YouTube](https://img.shields.io/badge/YouTube-@EG_dev-red?style=for-the-badge&logo=youtube)](https://www.youtube.com/@EG_dev)

[**⬇️ Download**](https://github.com/Boy1developer/Lempo-Particle-Editor/releases) ·
[**🎮 itch.io**](https://eg-dev1.itch.io/lempo-fx) ·
[**✨ Features**](#-features) ·
[**🚀 Quick Start**](#-quick-start) ·
[**🎨 Blend Modes**](#-blend-modes) ·
[**📚 Docs**](#-documentation) ·
[**🛣️ Roadmap**](#️-roadmap)

<br>

<img src="docs/screenshots/demo.gif" alt="Lempo Particle Editor — demo" width="860">

</div>

> **📌 Which version does this describe?** This README documents the **released v0.2.0** editor and extension. Anything marked **🚧** is already in `main` but **not in a release yet** — see [Unreleased](#-unreleased-in-main). The next release is planned once the [viewport migration roadmap](docs/viewport-migration-notes.md) is complete.

---

## 📖 Overview

Lempo Particle FX is a two-part toolkit:

| Part | What it is |
| --- | --- |
| **Lempo Particle Editor** | A Dear PyGui desktop app (`LempoParticleEditor.exe`) for designing effects with a live viewport, then exporting them as JSON. |
| **Advanced Particle Emitter** | A GDevelop extension (`AdvancedParticleEmitter.json`) that renders those effects in-game: **2D** via [PixiJS](https://pixijs.com) and **3D** via [Three.js](https://threejs.org). |

Both parts share the export schema and named contracts (see [Shared Contracts](#-shared-contracts)). The editor viewport, the browser preview and the GDevelop extension are separate runtimes, so rendering and simulation details can differ between them. The GDevelop extension keeps its own simulation implementation, so a few behaviors are not yet record-identical across the preview and the game runtime; see the [viewport migration notes](docs/viewport-migration-notes.md).

> Works in any GDevelop project — design the effect in the editor, play it in-game with the Advanced Particle Emitter extension.

---

## 🖼️ Screenshots

<table>
  <tr>
    <td align="center"><img src="docs/screenshots/viewport-3d.png" alt="3D viewport"><br><sub><b>3D viewport</b></sub></td>
    <td align="center"><img src="docs/screenshots/viewport-2d.png" alt="2D viewport"><br><sub><b>2D viewport</b></sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/screenshots/fast-preview-3d.png" alt="3D fast preview"><br><sub><b>3D browser fast preview</b></sub></td>
    <td align="center"><img src="docs/screenshots/fast-preview-2d.png" alt="2D fast preview"><br><sub><b>2D browser fast preview</b></sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/screenshots/emitter-panel.png" alt="Emitter panel"><br><sub><b>Emitter panel</b></sub></td>
    <td align="center"><img src="docs/screenshots/states-panel.png" alt="States panel"><br><sub><b>Per-state colors (3D)</b></sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/screenshots/trails-2d.png" alt="Trail ribbons 2D"><br><sub><b>Trails & Ribbons (2D)</b></sub></td>
    <td align="center"><img src="docs/screenshots/trails-3d.png" alt="Trail ribbons 3D"><br><sub><b>Trails & Ribbons (3D)</b></sub></td>
  </tr>
</table>

<details>
<summary><b>More screenshots</b></summary>

<table>
  <tr>
    <td align="center"><img src="docs/screenshots/states-panel-2d.png" alt="States panel 2D"><br><sub>States panel (2D)</sub></td>
    <td align="center"><img src="docs/screenshots/custom-shape.png" alt="Custom shape"><br><sub>Custom shape</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/screenshots/shapes-list-1.png" alt="3D shapes 1"><br><sub>3D shapes (1)</sub></td>
    <td align="center"><img src="docs/screenshots/shapes-list-2.png" alt="3D shapes 2"><br><sub>3D shapes (2)</sub></td>
  </tr>
  <tr>
    <td align="center" colspan="2"><img src="docs/screenshots/shapes-list-2d.png" alt="2D shapes"><br><sub>2D shapes</sub></td>
  </tr>
</table>

</details>

---

## ✨ Features

### 🎛️ Editor
- **12 particle shapes** — circle, square, triangle, star, diamond, line, custom, sphere, cube, pyramid, torus, billboard — shared by the 2D and 3D renderers.
- **Custom 3D models & images** — upload `.glb` / `.gltf` / `.obj` (or images for 2D). Models render as themselves in the viewport, the browser preview, and in-game. Rigged/skinned GLBs are baked to their rest pose automatically.
- **Per-state colors** — birth, death and any extra states you add each keep their own color. White means natural materials; any other color tints over the base.
- **Gradual shape morph** — birth-to-death shapes cross-fade inside the `(0.25, 0.75)` window instead of snapping (desktop viewport + browser preview; game runtime keeps the classic swap for meshes).
- **Ready-made templates** — Explosion, Fire, Rain, Snow (2D + 3D variants), with 100-step undo/redo.
- **Force fields** *(export v1.2)* — age-phased turbulence, Y-axis vortex, linear-falloff attractor, and a bounce/friction collision plane. All off by default (legacy motion stays bit-identical).
- **Deterministic seed** — a nonzero `seed` makes replay deterministic within each runtime; `0` keeps legacy unseeded behavior. Identical seeds are not guaranteed to produce identical particle records across the editor, the browser preview and GDevelop.
- **Blend modes** — Normal, Additive, Subtractive, Multiply, Screen, Lighten, Overlay, selectable per emitter (see [Blend Modes](#-blend-modes)).
- **Trails & Ribbons** — a dedicated mode (key `4` for 2D, key `5` for 3D in the startup dialog) with a Unity-style inspector, width/gradient curve editors, `time` / `distance` emission, and a browser of **27 ready-made templates** (combat, magic, movement, nature, stylized) with search, favorites, and your own saved presets. 👉 Full details: [docs/trails.md](docs/trails.md)

> The Dear PyGui sidebar exposes blend, seed, and force-field widgets. The Tk fallback preserves those values on round-trip but has no widgets for them.

### ⚡ Performance
- **InstancedMesh batching (3D primitives)** — ~580 draw calls collapse into ~12 buckets, verified **pixel-identical** per particle (matrix, color, alpha), including morph flips and all blend modes.
- **Lazy buckets & pooled runtime** — empty buckets cost zero draw calls, and shape-aware mesh/material pooling keeps steady state free of per-frame allocations. Automatic fallback to the classic path if instancing is unavailable.
- **Web viewport** — the Dear PyGui editor delegates simulation, 2D/3D rendering, navigation, adaptive quality, and the performance HUD to the bundled Three.js/PixiJS viewport. The editor package does not include its retired drawlist, raster, OpenGL, or C++ simulation paths.
- **Reference simulation** — the optional Python/C++ core remains available to the Tk editor, developer tools, and parity tests; the packaged Dear PyGui editor runs the shared TypeScript preview engine.

### 🔍 Previews
- **Integrated web viewport** — a self-contained `live_effect.html` (≈1.1 MB, zero network fetches) runs in a pywebview window beside the Dear PyGui panels. It renders in Three.js (3D) or PixiJS (2D); inspector changes arrive as coalesced patches, and trail mode hides particle dots when ribbons are enabled.
- **Browser fast preview** — the same self-contained page can still be opened separately and follows the legacy `last_effect.json` polling path.
- **In-game trails (extension v0.2.0)** — exported trail effects render as ribbons inside GDevelop as well (2D quad strips, 3D billboard strips, pooled and blend-aware), with `hideParticle` honored. No new objects: the existing emitters grow trail support, and trail-less effects render bit-identical to before.
- **OS-native file dialogs** — Save / Export / Open use the OS file picker, because Dear PyGui's built-in file dialogs return empty results in this editor.

---

## 🚧 Unreleased (in `main`)

These changes belong to the [viewport migration](docs/viewport-migration-notes.md). They are in `main` but **not in the v0.2.0 binaries**: the released editor still uses its Dear PyGui viewport and the previous browser preview, and the GDevelop extension is unchanged.

- **Shared browser-preview simulation** *(Phase 1)* — the Three.js, PixiJS and Canvas adapters consume one renderer-agnostic TypeScript engine (`lempo-runtime/`) and its reusable typed-array particle frames; they do not each implement their own simulation. Seeded 120-frame regression snapshots check that preview behavior is preserved.
- **Viewport adapters** *(Phase 2)* — contract-based `ThreeViewport` and `PixiViewport`, switchable through `ViewportController.setMode()`, with adaptive quality, persisted manual quality, and a live stats HUD. The controller owns the preview's animation-frame loop (Pixi's automatic ticker is disabled). Both paths passed a 100-cycle Chromium/WebGL lifecycle check, and Three's instanced and pooled classic fallback paths are exercised.
- **Python viewport bridge** *(Phases 3 and 6 complete)* — the Dear PyGui editor uses the pywebview viewport exclusively. Inspector changes are diffed into JSON Pointer patches, coalesced, and sent at up to 30 messages/s; structural changes use a full effect load. The web page mounts the contract-based Three.js or PixiJS viewport, consumes bridge setEffect/patch/view/transport messages without polling `last_effect.json`, and forwards viewport keyboard input to the editor. Closing the viewport window is detected and the user is offered to reopen it.
- **Renderer versions** — the preview pins Three.js `0.185.1`, matching GDevelop 5.6.284. Browser PixiJS `8.21` is still a different major from GDevelop's `7.4.2`; the compatibility difference is documented in the [migration notes](docs/viewport-migration-notes.md).
- **Still open** — the GDevelop extension keeps its own simulation, so particle-record parity between the browser preview and the game runtime is not complete yet.

| Phase | Status |
| --- | --- |
| 0 · Recon, spikes & baselines | ✅ In `main` |
| 1 · Single browser-preview engine | ✅ In `main` |
| 2 · Viewport interface & renderers | ✅ In `main` |
| 3 · Python bridge | ✅ In `main` |
| 4 · Editor UX parity | ✅ Required parity in `main` (optional vignette omitted) |
| 5 · Parity & performance gates | ✅ Complete — golden images, record parity, browser lifecycle, and 27 performance measurements pass in CI |
| 6 · Deprecate legacy paths | ✅ Complete in `main`; shared Tk/developer modules remain outside the DPG package |
| 7 · Move editor panels to web | Optional / out of scope |

---

## 🚀 Quick Start

### 1. Get the editor

Download `LempoParticleEditor.exe` from the **[Releases](https://github.com/Boy1developer/Lempo-Particle-Editor/releases)** page (or from **[itch.io](https://eg-dev1.itch.io/lempo-fx)**) and run it. No Python installation required. The window title shows `v0.2.0`; it pairs with extension `v0.2.0` and export format `v1.2` (v1.0 and v1.1 files migrate automatically).

**Requirements:** Windows 10/11 (64-bit) · GPU with OpenGL 3.3 support

<details>
<summary><b>Run from source / rebuild</b></summary>

```bash
git clone https://github.com/Boy1developer/Lempo-FX.git
cd Lempo-FX
git checkout v0.2.0   # optional: the released version (main contains unreleased work)
pip install dearpygui
python editor/studio_imgui.py
```

Tk fallback (shared logic layer, no blend/seed/field widgets — values are preserved):

```bash
python editor/particle_studio.py
```

Rebuild the packaged app (compile check → C++ core build if stale → PyInstaller → smoke test → Windows shortcut):

```bash
python tools/rebuild_app.py
```

This produces `dist/LempoParticleEditor.exe` plus the `Lempo Particle Editor` desktop shortcut (both carry the Lempo icon).

> Binaries (`dist/`, `*.exe`, `*.pyd`, `node_modules/`) are never committed. They are rebuilt locally and shipped through GitHub Releases.

</details>

### 2. Use effects in GDevelop

1. **Design** your effect in Lempo Particle Editor and export it as a `.json` file.
2. **Import** `AdvancedParticleEmitter.json` into your GDevelop project as an extension (requires GDevelop **≥ 5.6.284** — older versions render 3D particles at the wrong scale).
3. **Add** the emitter object to your scene and set its **ParticleJSON** resource to the exported file. If the effect uses a custom model, also set the **Models GLB** resource to your `.glb`.
4. **Run** the preview and enjoy your effect in-game.

> Exact action/condition names depend on the extension version — see the extension's in-editor descriptions.

---

## 🎨 Blend Modes

Set per emitter from the sidebar dropdown. At object level, `BlendingMode: 'JSON'` uses each emitter's own mode; any explicit value forces all emitters.

| Mode | 2D (PixiJS) | 3D (Three.js) | Desktop GL preview | Browser preview |
| --- | --- | --- | --- | --- |
| Normal | normal | normal | `SRC_ALPHA, ONE_MINUS_SRC_ALPHA` | normal |
| Additive | add | additive | `SRC_ALPHA, ONE` | add |
| Subtractive | erase ¹ | subtractive | reverse-subtract | erase ¹ |
| Multiply | multiply | multiply | `DST_COLOR, ONE_MINUS_SRC_ALPHA` | multiply |
| Screen | screen | custom (add + `ONE, ONE_MINUS_SRC_COLOR`) | `ONE, ONE_MINUS_SRC_COLOR` | screen |
| Lighten | → Normal ² | custom max-equation | max | → Normal ² |
| Overlay | overlay | → Normal ³ | → Normal ³ | overlay |

<sub>¹ Pixi core has no subtract · ² Pixi core has no lighten · ³ No fixed-function overlay</sub>

Unsupported combinations fall back to Normal with a **single** `console.warn` — never per frame, never throwing. Extension versions before 0.1.2 don't know Screen / Lighten / Overlay and render them as Normal.

---

## 🤝 Shared Contracts

The shared data contract and named constants live in one place: [`contracts/contracts.json`](contracts/contracts.json) — particle record layout, `SHAPE_ORDER`, easings, blend modes, export schema, and morph window. The contract covers data and constants, not simulation code: each runtime implements its own simulation, and parity is checked by tests and tracked in the [Roadmap](#️-roadmap).

**Edit the JSON, run `tools/generate_contracts.py`, never the generated outputs.** CI fails on stale files or drifted consumers.

**Export format v1.2** is validated on save and load, and `migrate_effect()` upgrades v1.0/v1.1 files, fills missing optional values such as blend mode and seed, and normalizes camelCase easings.

👉 Full details (generated bindings, consumers, particle record layout): [docs/contracts.md](docs/contracts.md)

---

## 🗂️ Project Structure

<sub>🚧 = in `main`, not in a release yet.</sub>

| Folder | Contents |
| --- | --- |
| `editor/` | Desktop app — Dear PyGui UI (`studio_imgui.py`), Tk fallback and shared logic layer (`particle_studio.py`) |
| `core/` | C++ simulation core (`particle_core.cpp`) + parity and behavior tests |
| `render/` | Retained OpenGL renderer for the Tk editor and developer tests; not shipped in the Dear PyGui app |
| `preview/` | Browser fast preview (Three.js / PixiJS) and its tests. 🚧 Also: Canvas adapter, shared viewport contracts/controller/services, Three.js scene adapter with camera/gizmo/view-helper, entry points |
| `lempo-runtime/` | 🚧 Typed effect loader plus the renderer-agnostic TypeScript engine and trail math used by the browser preview; GDevelop retains a separate runtime implementation |
| `contracts/` | Shared contracts (`contracts.json`) and generated bindings (`gen/`) |
| `assets/` | App icon and bundled presets (`presets/trails/`) |
| `presets/` | Effect presets |
| `bench/` | Benchmarks |
| `packaging/` | Build / packaging files for the Windows app |
| `tests/` | Python test suite |
| `tools/` | Build, contract-generation, and CI helper scripts |
| `docs/` | Documentation and screenshots |

---

## 🧪 Testing

CI runs the parity, behavior, and contract checks on every push (`.github/workflows/ci.yml`). Highlights: Python ↔ C++ parity (**99/99**), seed replay, force fields, blend modes, trails, and the shipped GDevelop runtime tested headlessly.

🚧 `main` also adds 120-frame seeded preview-engine regression snapshots and typed-array frame-buffer reuse checks for the unreleased viewport work.

👉 Full test matrix: [docs/testing.md](docs/testing.md)

---

## 📚 Documentation

| Doc | What's inside |
| --- | --- |
| [🌐 Documentation site](https://boy1developer.github.io/Lempo-FX/) | Full visual documentation, editor guides, previews, and roadmap |
| [docs/trails.md](docs/trails.md) | Trails & Ribbons — modes, emit types, template format, adding your own template, C++ API |
| [docs/contracts.md](docs/contracts.md) | Shared contracts, generated bindings, export format, particle record layout |
| [docs/testing.md](docs/testing.md) | Full test matrix |
| [docs/viewport-migration-notes.md](docs/viewport-migration-notes.md) | 🚧 Viewport migration notes and renderer compatibility |
| [docs/viewport-performance.md](docs/viewport-performance.md) | Viewport performance limits, methodology, and accepted benchmark |
| [APP_STRUCTURE.md](APP_STRUCTURE.md) | App architecture notes |
| [PROGRESS.md](PROGRESS.md) | Development progress log |

---

## 🛣️ Roadmap

**Done**
- [x] Ready-made effect templates (Explosion, Fire, Rain, Snow)
- [x] CI for parity and behavior tests
- [x] Screenshots and a step-by-step GDevelop guide
- [x] InstancedMesh batching, lazy buckets, sampling diet *(v0.1.2)*
- [x] Screen / Lighten / Overlay blend modes *(v0.1.2)*
- [x] Deterministic seed + force fields *(v0.1.2)*
- [x] Trails & Ribbons renderer (79-key TRAIL_SCHEMA, 27 templates, Godot-style distance emission, C++ registry + DPG browser) *(v0.2.0)*
- [x] Template browser with search, favorites, and user presets + world-space 2D zoom
- [x] Over-life Bézier curves and gradient editor

**Done in `main` — not released yet** 🚧
- [x] Shared TypeScript engine for browser-preview renderers, typed-array handoff, and seeded frame-by-frame regression checks *(viewport migration Phase 1)*
- [x] `ThreeViewport` / `PixiViewport` adapters with `ViewportController`, adaptive quality, and a live stats HUD *(viewport migration Phase 2)*
- [x] Python bridge and pywebview host, `LEMPO_VIEWPORT=web` integration, coalesced editor patches, release-based undo grouping, legacy polling fallback, and viewport reopen offer *(viewport migration Phase 3)*
- [x] Bridge-host viewport integration and required editor parity: gizmo feedback, 2D zone/cone guides, trail-only mode, transport controls, and keyboard forwarding *(viewport migration Phase 4; cosmetic vignette remains optional)*
- [x] Automated Chromium/WebGL lifecycle acceptance: 100 Three.js/PixiJS switches, active trails, blend fallback checks, and resource cleanup *(viewport migration Phase 5 — first half)*
- [x] Golden image comparisons for all 12 shapes, 7 blend modes/fallbacks, and trails/fields/morph; seeded particle-record parity across Python, C++, and TypeScript *(viewport migration Phase 5)*

**Planned**
- [x] Performance gates against the Phase 0 baseline, 6× CPU throttle, and software WebGL; low tier is tuned to 200 particles *(viewport migration Phase 5)*
- [x] Retire the embedded Dear PyGui drawlist, raster, navigation, and duplicate simulation paths; keep shared Tk/developer code out of the package *(Phase 6)*
- [ ] Bring the GDevelop extension simulation into explicit particle-record parity with the shared browser-preview engine
- [ ] Flipbook animation and UV scroll for regular particles (trails already have them), soft particles
- [ ] Effect node tree with parent/child emitters and sub-emitters
- [ ] Timeline with scrubbing and a preset gallery

---

## 👤 Author

**Mostafa Fathy (EG dev)** — independent developer ([@Boy1developer](https://github.com/Boy1developer)).

🎬 YouTube: [youtube.com/@EG_dev](https://www.youtube.com/@EG_dev)

## 📦 Third-Party

| Library | License | Used for |
| --- | --- | --- |
| [Dear PyGui](https://github.com/hoffstadt/DearPyGui) | MIT | Desktop editor UI |
| [Three.js](https://threejs.org) | MIT | 3D rendering (browser preview + GDevelop extension) |
| [PixiJS](https://pixijs.com) | MIT | 2D rendering (browser preview + GDevelop extension) |

## 📄 License

Released under the [MIT License](LICENSE).

<div align="center">

<br>

Made by **Mostafa Fathy (EG dev)** · [🎬 YouTube](https://www.youtube.com/@EG_dev) · If this helps your game, consider giving it a ⭐

</div>
