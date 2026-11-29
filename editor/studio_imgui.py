# -*- coding: utf-8 -*-
"""
Lempo Particle Editor — Dear ImGui edition (via Dear PyGui).
Edits effects with undo/redo and JSON export while the web viewport owns
particle simulation, rendering, and navigation.

Logic reused from particle_studio (defaults / validation / templates); the
UI layer is ImGui: sidebar form, viewport host controls, dialogs, and chooser.

Run: python editor/studio_imgui.py
"""
import copy
import json
import math
import os
import queue
import sys
import threading
import time
import traceback
import webbrowser
from functools import partial

# Repo layout: this file lives in editor/ next to particle_studio.py;
# the repo root (particle_core.pyd) is added to sys.path when running
# from source. Frozen exe bundles everything, so skip the tweak there.
if not getattr(sys, "frozen", False):
    _REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if _REPO_ROOT not in sys.path:
        sys.path.insert(0, _REPO_ROOT)

import dearpygui.dearpygui as dpg

import particle_studio as PS
import mesh_cache

BUILD_ID = getattr(PS, "BUILD_ID", "b-imgui") + "-imgui"
APP_VERSION = getattr(PS, "APP_VERSION", "?")
_VIEWPORT_MODE_REQUESTED = os.environ.get("LEMPO_VIEWPORT", "web").strip().lower()
if _VIEWPORT_MODE_REQUESTED != "web":
    PS.debug_log("viewport-mode-legacy-removed", _VIEWPORT_MODE_REQUESTED,
                 "using web")
VIEWPORT_MODE = "web"

# ---------- ImGui dark theme (matches Tk palette) ----------
BG = (26, 27, 34)
SIDEBAR = (34, 35, 46)
CARD = (38, 39, 51)
INPUT = (20, 21, 28)
TEXT = (232, 232, 238)
MUTED = (154, 154, 173)
ACCENT = (123, 97, 255)
OK = (61, 220, 132)
WARN = (255, 92, 92)
YELLOW = (232, 212, 77)
BLUE = (77, 159, 255)


def hex_to_rgb(col, default=(255, 255, 255)):
    h = (col or "").lstrip("#")
    if len(h) == 3:
        h = h[0] * 2 + h[1] * 2 + h[2] * 2
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except ValueError:
        return default


def rgba(col, a=255):
    r, g, b = hex_to_rgb(col)
    return (r, g, b, a)


def _safe_action(fn):
    """Button callbacks must never die silently: log + status on error."""
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as e:
            PS.debug_log("UI-ACTION-EXC", fn.__name__,
                         traceback.format_exc().replace("\n", " | ")[:800])
            APP.set_status(f"Error: {e}", WARN)
    return wrapper

# ================= framework-free simulation =================

# ================= application state =================
class App:
    def __init__(self):
        self.ptype = "2d"
        self.trail = False
        self.editor_mode = "2d"
        self.filename = "Default"
        self.filepath = None
        self.states = [PS.default_state("birth", 0), PS.default_state("death", 1)]
        self.sel_state = 0
        self.em = PS.default_emitter("2d")
        self.emitter_pos = [0.0, 0.0, 0.0]
        self.emitter2d = [0.0, 0.0]
        self.glow = True
        self.colormode = "gradient"  # or "selected"
        self._history = []
        self._hidx = -1
        self._restoring = False
        self._dirty = True
        self._cache_t = 0.0
        self._cached_eff = None
        self._last_edit = 0.0
        self._models_fp = None
        self._live_push_on = False
        self._last_push = 0.0
        self._status = "Ready"
        self._status_col = OK
        self._viewport_bridge = None
        self._viewport_events = queue.Queue()
        self._viewport_ready = False
        self._viewport_closing = False
        self._viewport_reopen_offered = False
        self._viewport_stats = None
        self._viewport_last_emitter = None
        self._viewport_dirty = False
        self._viewport_last_effect = None
        self._viewport_patch_pending = {}
        self._viewport_patch_last_sent = 0.0
        self._viewport_models_data = None
        self._sim_paused = False
        self._gizmo = None
        self._drag = None
        self._wheel = 0
        self._dblclick = False
        self._custom_nodes = []
        self._editor_open = False
        self._tpl_t = 0.0
        self.trail_collapsed = {}
        self.trail_lut = None
        self._sim_ms = 0.0
        self._render_ms = 0.0

    # ---------- projection / camera (same math as Tk edition) ----------

    # ---------- effect assembly (mirrors StudioApp.current_effect) ----------
    @staticmethod
    def _fnum(v, default=0.0):
        try:
            f = float(v)
        except (ValueError, TypeError):
            return default
        return f if math.isfinite(f) else default

    def _read_fields(self, f):
        """Sanitized fields block (None planeY stays None = disabled)."""
        d = PS.default_fields()
        if isinstance(f, dict):
            for k in ("turbulence", "vortex", "attractor", "collision"):
                if isinstance(f.get(k), dict):
                    d[k].update(f[k])
        F = self._fnum
        t, v, a, c = d["turbulence"], d["vortex"], d["attractor"], d["collision"]
        py = c.get("planeY")
        try:
            py = float(py) if py is not None else None
        except (ValueError, TypeError):
            py = None
        return {
            "turbulence": {"amount": F(t.get("amount", 0), 0),
                           "scale": F(t.get("scale", 0.05), 0.05),
                           "speed": F(t.get("speed", 1.0), 1.0)},
            "vortex": {"strength": F(v.get("strength", 0), 0)},
            "attractor": {"x": F(a.get("x", 0), 0), "y": F(a.get("y", 0), 0),
                          "z": F(a.get("z", 0), 0),
                          "strength": F(a.get("strength", 0), 0),
                          "radius": max(0.0, F(a.get("radius", 200), 200))},
            "collision": {"planeY": py, "bounce": F(c.get("bounce", 0.5), 0.5),
                          "friction": F(c.get("friction", 0.1), 0.1)},
        }

    def _read_trails(self, t):
        """Sanitized trails block (off by default = legacy look)."""
        return PS.sanitize_trails(t)

    def read_emitter(self):
        """Rebuild a type-correct emitter dict every read (like the Tk
        edition): switching 2D<->3D never leaks the other mode's keys,
        so spawn/export always match the ACTIVE editor."""
        src = self.em if isinstance(self.em, dict) else {}
        g = src.get("gravity", {}) or {}
        z = src.get("emissionZone", {}) or {}
        c = src.get("propagationCone", {}) or {}
        F = self._fnum
        flow = max(0.0, F(src.get("flow", 40), 40))
        maxp = max(1, int(F(src.get("maxParticles", 300), 300)))
        resv = max(0, int(F(src.get("reservoir", 50), 50)))
        mode = str(src.get("mode", "Infinite"))
        rev = bool(src.get("reverse", False))
        ali = bool(src.get("alignDir", False))
        fields = self._read_fields(src.get("fields"))
        trails = self._read_trails(src.get("trails"))
        if self.ptype == "3d":
            zs = str(z.get("shape", "sphere") or "sphere").lower()
            if zs not in PS.ZONE_3D:
                zs = "sphere"
            return {
                "flow": flow, "flowMode": "rate", "flowInterval": 1,
                "maxParticles": maxp, "reservoir": resv,
                "mode": mode, "reverse": rev, "alignDir": ali,
                "billboard": True, "rotationMode": "speed",
                "gravity": {"x": F(g.get("x", 0)), "y": F(g.get("y", 0)),
                            "z": F(g.get("z", 0))},
                "emissionZone": {
                    "shape": zs,
                    "radius": max(0.0, F(z.get("radius", 10), 10)),
                    "width": max(0.0, F(z.get("width", 100), 100)),
                    "height": max(0.0, F(z.get("height", 60), 60)),
                    "depth": max(0.0, F(z.get("depth", 60), 60)),
                    "length": max(0.0, F(z.get("length", 100), 100)),
                    "mode": str(z.get("mode", "Surface")),
                    "rotationX": 0, "rotationY": 0,
                    "rotationZ": F(z.get("rotationZ", z.get("rotation", 0))),
                    "showZone": bool(z.get("showZone", True))},
                "propagationCone": {
                    "directionX": 0,
                    "directionY": F(c.get("directionY", 0)),
                    "directionZ": F(c.get("directionZ",
                                          c.get("direction", 0))),
                    "spread": max(0.0, min(360.0, F(c.get("spread", 90),
                                                    90))),
                    "showCone": bool(c.get("showCone", True))},
                "blendingMode": (src.get("blendingMode") if src.get("blendingMode") in PS.BLEND_MODES else "Normal"),
                "seed": int(src.get("seed", 0) or 0),
                "fields": fields,
                "trails": trails,
            }
        zs = str(z.get("shape", "Circle") or "Circle")
        if zs not in PS.ZONE_2D:
            zs = "Circle"
        return {
            "flow": flow, "flowMode": "rate", "flowInterval": 1,
            "maxParticles": maxp, "reservoir": resv,
            "mode": mode, "reverse": rev, "alignDir": ali,
            "rotationMode": "speed",
            "gravity": {"x": F(g.get("x", 0)), "y": F(g.get("y", 0))},
            "emissionZone": {
                "shape": zs,
                "rotation": F(z.get("rotation", z.get("rotationZ", 0))),
                "radius": max(0.0, F(z.get("radius", 10), 10)),
                "width": max(0.0, F(z.get("width", 100), 100)),
                "height": max(0.0, F(z.get("height", 60), 60)),
                "length": max(0.0, F(z.get("length", 100), 100)),
                "mode": str(z.get("mode", "Surface")),
                "showZone": bool(z.get("showZone", True))},
            "propagationCone": {
                "direction": F(c.get("direction", c.get("directionZ", 0))),
                "spread": max(0.0, min(360.0, F(c.get("spread", 90), 90))),
                "showCone": bool(c.get("showCone", True))},
            "blendingMode": (src.get("blendingMode") if src.get("blendingMode") in PS.BLEND_MODES else "Normal"),
            "seed": int(src.get("seed", 0) or 0),
            "fields": fields,
            "trails": trails,
        }

    def current_effect(self):
        em = self.read_emitter()
        states = []
        for s in self.states:
            ns = json.loads(json.dumps(s))
            shp = str(ns.get("shape", "") or "").lower()
            if self.ptype == "3d":
                ns["shape"] = shp if shp in PS.SHAPES_3D else "sphere"
                mv = ns.get("movement", {})
                zmin = mv.get("minRot", mv.get("minRotZ", 0))
                zmax = mv.get("maxRot", mv.get("maxRotZ", 0))
                mv.update({"minRotX": 0, "maxRotX": 0, "minRotY": 0,
                           "maxRotY": 0, "minRotZ": zmin, "maxRotZ": zmax})
                mv.pop("minRot", None)
                mv.pop("maxRot", None)
                ns["movement"] = mv
            else:
                ns["shape"] = shp if shp in PS.SHAPES_2D else "circle"
            ns.pop("customModel", None)
            states.append(ns)
        eff = PS.build_effect(self.ptype, em, states)
        if self.ptype == "3d":
            block = PS.effect_models_block(self.states, states)
            if block is not None:
                eff["models"] = block
        return eff

    def cached_effect(self):
        now = time.time()
        if self._cached_eff is None or self._dirty or now - self._cache_t > 0.15:
            try:
                self._cached_eff = self.current_effect()
            except Exception:
                self._cached_eff = None
            self._cache_t = now
            self._dirty = False
        return self._cached_eff

    def mark_dirty(self):
        self._dirty = True
        self._last_edit = time.time()

    # ---------- undo / redo ----------
    def snapshot(self):
        return {"ptype": self.ptype, "trail": bool(getattr(self, "trail", False)),
                "editor_mode": getattr(self, "editor_mode", self.ptype),
                "filename": self.filename,
                "emitter": copy.deepcopy(self.em),
                "states": copy.deepcopy(self.states),
                "sel": self.sel_state,
                "emitter_pos": list(self.emitter_pos),
                "emitter2d": list(self.emitter2d)}

    def history_commit(self):
        if self._restoring:
            return
        snap = self.snapshot()
        key = json.dumps(snap, sort_keys=True, ensure_ascii=False)
        if self._history and self._history[self._hidx][0] == key:
            return
        del self._history[self._hidx + 1:]
        self._history.append((key, snap))
        if len(self._history) > 100:
            self._history.pop(0)
        self._hidx = len(self._history) - 1

    def history_restore(self, snap):
        self._restoring = True
        try:
            self.ptype = snap["ptype"]
            self.trail = bool(snap.get("trail", False))
            self.editor_mode = snap.get("editor_mode",
                                        "trail2d" if self.trail and self.ptype == "2d"
                                        else "trail3d" if self.trail
                                        else self.ptype)
            self.filename = snap.get("filename", "Default")
            self.em = copy.deepcopy(snap["emitter"])
            self.states = copy.deepcopy(snap["states"])
            self.sel_state = max(0, min(snap.get("sel", 0), len(self.states) - 1))
            self.emitter_pos = list(snap.get("emitter_pos", (0.0, 0.0, 0.0)))
            self.emitter2d = list(snap.get("emitter2d", (0.0, 0.0)))
            self.sync_state_form()
        finally:
            self._restoring = False

    def undo(self):
        self.history_commit()
        if self._hidx > 0:
            self._hidx -= 1
            self.history_restore(self._history[self._hidx][1])
            self._dirty = True
            self._viewport_dirty = True
            self._need_commit = False
            self.set_status("Undo", MUTED)

    def redo(self):
        if self._hidx < len(self._history) - 1:
            self._hidx += 1
            self.history_restore(self._history[self._hidx][1])
            self._dirty = True
            self._viewport_dirty = True
            self._need_commit = False
            self.set_status("Redo", MUTED)

    def set_status(self, text, col=OK):
        self._status = text
        self._status_col = col
        try:
            dpg.set_value("status_text", text)
            dpg.configure_item("status_text", color=list(col) + [255])
        except Exception:
            pass


# ================= web viewport bridge =================
def apply_theme():
    with dpg.theme() as th:
        with dpg.theme_component(dpg.mvAll):
            dpg.add_theme_color(dpg.mvThemeCol_WindowBg, list(BG) + [255])
            dpg.add_theme_color(dpg.mvThemeCol_ChildBg, list(SIDEBAR) + [255])
            dpg.add_theme_color(dpg.mvThemeCol_FrameBg, list(INPUT) + [255])
            dpg.add_theme_color(dpg.mvThemeCol_FrameBgHovered,
                                [52, 54, 70, 255])
            dpg.add_theme_color(dpg.mvThemeCol_FrameBgActive,
                                [52, 54, 70, 255])
            dpg.add_theme_color(dpg.mvThemeCol_Button, list(CARD) + [255])
            dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered,
                                [52, 54, 70, 255])
            dpg.add_theme_color(dpg.mvThemeCol_ButtonActive,
                                list(ACCENT) + [255])
            dpg.add_theme_color(dpg.mvThemeCol_CheckMark,
                                list(ACCENT) + [255])
            dpg.add_theme_color(dpg.mvThemeCol_SliderGrab,
                                list(ACCENT) + [255])
            dpg.add_theme_color(dpg.mvThemeCol_Header, list(CARD) + [255])
            dpg.add_theme_color(dpg.mvThemeCol_HeaderHovered,
                                [52, 54, 70, 255])
            dpg.add_theme_color(dpg.mvThemeCol_TitleBg,
                                [35, 36, 47, 255])
            dpg.add_theme_color(dpg.mvThemeCol_TitleBgActive,
                                [35, 36, 47, 255])
            dpg.add_theme_color(dpg.mvThemeCol_Text, list(TEXT) + [255])
            dpg.add_theme_color(dpg.mvThemeCol_Border, [53, 54, 70, 255])
            dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, 6)
            dpg.add_theme_style(dpg.mvStyleVar_WindowRounding, 0)
            dpg.add_theme_style(dpg.mvStyleVar_FramePadding, 6, 4)
    dpg.bind_theme(th)


ACCENT_THEME = None


def bind_accent_buttons():
    global ACCENT_THEME
    try:
        with dpg.theme() as accent_th:
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button,
                                    list(ACCENT) + [255])
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered,
                                    [143, 118, 255, 255])
        ACCENT_THEME = accent_th
        dpg.bind_item_theme("export_btn", accent_th)
        dpg.bind_item_theme("preview_btn", accent_th)
    except Exception:
        pass


APP = App()
APP._f_was_down = False
APP._edge = {}
APP._drag_kind = None
APP.side_w = 320
APP._split = None
APP._split_hover = False


def _viewport_effect_payload(effect):
    """Attach model bytes only when their source data changes."""
    fingerprint = PS.model_fingerprint(APP.states)
    models_changed = fingerprint != APP._models_fp
    if models_changed:
        APP._models_fp = fingerprint
        APP._viewport_models_data = PS.model_blobs_for_states(APP.states)
    payload = copy.deepcopy(effect)
    if APP._viewport_models_data:
        payload["modelsData"] = copy.deepcopy(APP._viewport_models_data)
    else:
        payload.pop("modelsData", None)
    return payload, models_changed


def _prepare_web_viewport_page(effect):
    """Rebuild the self-contained host page with the current boot effect."""
    preview_dir = os.path.join(PS.app_base_dir(), "preview")
    with open(os.path.join(preview_dir, "preview.html"), encoding="utf-8") as f:
        template = f.read()
    with open(os.path.join(preview_dir, "live_bundle.js"), encoding="utf-8") as f:
        bundle = f.read()
    boot = json.dumps(effect, ensure_ascii=False).replace("</", "<\\/")
    page = template.replace(
        '<script type="module" src="./main.js"></script>',
        '<script type="module">\n' + bundle + "\n</script>", 1)
    page = page.replace(
        '<script id="boot-effect" type="application/json"></script>',
        '<script id="boot-effect" type="application/json">' + boot + "</script>", 1)
    if page == template or "__previewBooted" not in page:
        raise ValueError("Preview template markers are missing")
    with open(os.path.join(preview_dir, "live_effect.html"), "w",
              encoding="utf-8") as f:
        f.write(page)


def _viewport_effect_diff(previous, current, path=""):
    """Return JSON Pointer leaf patches and whether a full reload is required."""
    if isinstance(previous, dict) and isinstance(current, dict):
        if previous.keys() != current.keys():
            return [], True
        ops = []
        for key in current:
            child = path + "/" + str(key).replace("~", "~0").replace("/", "~1")
            child_ops, structural = _viewport_effect_diff(
                previous[key], current[key], child)
            if structural:
                return [], True
            ops.extend(child_ops)
        return ops, False
    if isinstance(previous, list) and isinstance(current, list):
        if len(previous) != len(current):
            return [], True
        ops = []
        for index, (old_value, new_value) in enumerate(zip(previous, current)):
            child_ops, structural = _viewport_effect_diff(
                old_value, new_value, path + "/" + str(index))
            if structural:
                return [], True
            ops.extend(child_ops)
        return ops, False
    if previous != current:
        return [{"path": path, "value": copy.deepcopy(current)}], False
    return [], False


def start_web_viewport():
    """Start the opt-in web viewport and seed it with the current effect."""
    if VIEWPORT_MODE != "web" or APP._viewport_bridge is not None:
        return
    bridge = None
    try:
        from viewport_bridge import ViewportBridge

        effect, _models_changed = _viewport_effect_payload(gather())
        _prepare_web_viewport_page(effect)
        bridge = ViewportBridge()
        APP._viewport_bridge = bridge
        for event in ("ready", "emitterMoved", "pick", "stats", "error", "exit"):
            bridge.on(event, lambda message, name=event:
                      APP._viewport_events.put((name, message)))
        bridge.start()
        bridge.set_effect(effect)
        bridge.set_view(trailOnly=bool(APP.trail))
        if APP._sim_paused:
            bridge.transport("pause")
        APP._viewport_last_effect = copy.deepcopy(effect)
        APP._viewport_dirty = False
        APP._viewport_patch_pending.clear()
        APP._viewport_patch_last_sent = time.time()
        APP.set_status("Web viewport starting…", MUTED)
        PS.debug_log("viewport-web-started", bridge.process.pid if bridge.process else "?")
    except Exception as exc:
        PS.debug_log("viewport-web-start-failed", str(exc)[:300])
        APP._viewport_bridge = None
        if bridge is not None:
            try:
                bridge.shutdown()
            except Exception:
                pass
        APP.set_status(f"Web viewport failed: {exc}", WARN)


def sync_web_viewport_trail_mode():
    bridge = APP._viewport_bridge
    if bridge is None:
        return
    try:
        bridge.set_view(trailOnly=bool(APP.trail))
    except Exception as exc:
        PS.debug_log("viewport-web-view-failed", str(exc)[:240])


def toggle_preview_playback():
    APP._sim_paused = not APP._sim_paused
    action = "pause" if APP._sim_paused else "play"
    bridge = APP._viewport_bridge
    if bridge is not None:
        try:
            bridge.transport(action)
        except Exception as exc:
            PS.debug_log("viewport-web-transport-failed", str(exc)[:240])
    dpg.configure_item("preview_play_btn",
                       label="Play" if APP._sim_paused else "Pause")


def restart_preview_playback():
    APP._sim_paused = False
    bridge = APP._viewport_bridge
    if bridge is not None:
        try:
            bridge.transport("restart")
        except Exception as exc:
            PS.debug_log("viewport-web-transport-failed", str(exc)[:240])
    dpg.configure_item("preview_play_btn", label="Pause")


def flush_web_viewport_patches(effect=None, now=None):
    """Diff editor state and send coalesced patches at no more than 30 Hz."""
    bridge = APP._viewport_bridge
    if VIEWPORT_MODE != "web" or bridge is None or not APP._viewport_dirty:
        return
    now = time.time() if now is None else now
    try:
        effect = effect if effect is not None else APP.cached_effect()
        if effect is None:
            return
        current, models_changed = _viewport_effect_payload(effect)
        previous = APP._viewport_last_effect
        if previous is None:
            bridge.set_effect(current)
            APP._viewport_last_effect = copy.deepcopy(current)
            APP._viewport_patch_pending.clear()
            APP._viewport_patch_last_sent = now
            APP._viewport_dirty = False
            return
        ops, structural = _viewport_effect_diff(previous, current)
        structural = structural or models_changed or previous.get("type") != current.get("type")
        APP._viewport_last_effect = copy.deepcopy(current)
        APP._viewport_dirty = False
        if structural:
            bridge.set_effect(current)
            APP._viewport_patch_pending.clear()
            APP._viewport_patch_last_sent = now
            return
        for op in ops:
            APP._viewport_patch_pending[op["path"]] = op
        if APP._viewport_patch_pending and \
                now - APP._viewport_patch_last_sent >= (1.0 / 30.0):
            bridge.patch(list(APP._viewport_patch_pending.values()))
            APP._viewport_patch_pending.clear()
            APP._viewport_patch_last_sent = now
    except Exception as exc:
        PS.debug_log("viewport-web-patch-failed", str(exc)[:300])


def stop_web_viewport():
    bridge = APP._viewport_bridge
    if bridge is None:
        return
    APP._viewport_closing = True
    APP._viewport_bridge = None
    try:
        bridge.shutdown()
    except Exception as exc:
        PS.debug_log("viewport-web-shutdown-failed", str(exc)[:300])


def reopen_web_viewport():
    """Re-launch the web viewport after it was closed by the user."""
    if APP._viewport_bridge is not None:
        return
    APP._viewport_reopen_offered = False
    try:
        dpg.configure_item("viewport_reopen_btn", show=False)
    except Exception:
        pass
    start_web_viewport()


def _drain_viewport_events():
    events = APP._viewport_events
    while True:
        try:
            event, message = events.get_nowait()
        except queue.Empty:
            return
        if event == "keyDown":
            key = str(message.get("key", "")).lower()
            ctrl = bool(message.get("ctrlKey"))
            shift = bool(message.get("shiftKey"))
            if ctrl and key == "z":
                APP.redo() if shift else APP.undo()
            elif ctrl and key == "y":
                APP.redo()
            elif ctrl and key == "s":
                do_save()
            elif key in ("2", "3", "4", "5") and dpg.is_item_shown("chooser_win"):
                choose(MODE_BY_KEY[key]["id"])
            elif key == "escape" and HAS_TPL_UI:
                TTU.close_popup()
        elif event == "ready":
            APP._viewport_ready = True
            ready_path = os.environ.get("LEMPO_SMOKE_READY_FILE")
            if ready_path:
                try:
                    with open(ready_path, "w", encoding="utf-8") as marker:
                        marker.write("ready\n")
                except OSError as exc:
                    PS.debug_log("viewport-smoke-marker-failed", str(exc)[:200])
            APP.set_status("Web viewport ready", OK)
            PS.debug_log("viewport-web-ready", message)
        elif event == "error":
            detail = str(message.get("message", "Unknown viewport error"))[:160]
            APP.set_status("Web viewport: " + detail, WARN)
            PS.debug_log("viewport-web-error", detail)
        elif event == "emitterMoved":
            APP._viewport_last_emitter = message
            try:
                mode = str(message.get("mode", APP.ptype))
                x, y = float(message["x"]), float(message["y"])
                if mode == "3d":
                    z = float(message.get("z", APP.emitter_pos[2]))
                    APP.emitter_pos = [x, y, z]
                    coords = f"3D  X {x:.1f}  Y {y:.1f}  Z {z:.1f}"
                else:
                    APP.emitter2d = [x, y]
                    coords = f"2D  X {x:.1f}  Y {y:.1f}"
                dpg.set_value("viewport_emitter_text", coords)
            except (KeyError, TypeError, ValueError, RuntimeError):
                PS.debug_log("viewport-emitter-invalid", str(message)[:180])
        elif event == "stats":
            APP._viewport_stats = message
        elif event == "pick":
            APP._viewport_selection = message
        elif event == "exit" and not APP._viewport_closing:
            APP.set_status("Web viewport closed", WARN)
            APP._viewport_reopen_offered = True
            try:
                dpg.configure_item("viewport_reopen_btn", show=True)
            except Exception:
                pass
            PS.debug_log("viewport-web-exit", message)


def show_msg(title, text):
    dpg.set_value("msg_text", text)
    dpg.configure_item("msg_win", label=title, show=True)


def em_set(path, value):
    """Write nested emitter dict: em_set(('gravity','x'), 1.0)."""
    d = APP.em
    for k in path[:-1]:
        d = d.setdefault(k, {})
    d[path[-1]] = value
    APP.mark_dirty()


def cb_em_float(path):
    def _cb(sender=None, app_data=None, *r):
        try:
            em_set(path, float(app_data))
        except (ValueError, TypeError):
            pass
    return _cb


def cb_em_int(path):
    def _cb(sender=None, app_data=None, *r):
        try:
            em_set(path, int(app_data))
        except (ValueError, TypeError):
            pass
    return _cb


def cb_em_seed(sender=None, app_data=None, *r):
    """Seed box: store the value and reseed the spawn stream immediately."""
    try:
        em_set(("seed",), int(app_data))
    except (ValueError, TypeError):
        pass


def _field_col():
    f = APP.em.get("fields")
    if not isinstance(f, dict):
        f = {}
        APP.em["fields"] = f
    c = f.get("collision")
    if not isinstance(c, dict):
        c = {}
        f["collision"] = c
    return c


def cb_field_plane_toggle(sender=None, app_data=None, *r):
    """Plane checkbox: enable at 300 (or keep) / disable to null."""
    try:
        c = _field_col()
        if app_data:
            if c.get("planeY") is None:
                c["planeY"] = 300.0
                dpg.set_value("em_planey", 300.0)
        else:
            c["planeY"] = None
        APP.mark_dirty()
    except (ValueError, TypeError):
        pass


def cb_field_plane_y(sender=None, app_data=None, *r):
    """Plane Y value: setting a number implicitly enables the plane."""
    try:
        c = _field_col()
        c["planeY"] = float(app_data)
        dpg.set_value("em_plane_on", True)
        APP.mark_dirty()
    except (ValueError, TypeError):
        pass


def cb_em_combo(path, lower=False):
    def _cb(sender=None, app_data=None, *r):
        em_set(path, str(app_data).lower() if lower else str(app_data))
    return _cb


def cb_em_bool(path):
    def _cb(sender=None, app_data=None, *r):
        em_set(path, bool(app_data))
    return _cb


def cb_em_text(path):
    def _cb(sender=None, app_data=None, *r):
        em_set(path, str(app_data or ""))
    return _cb


def cur_state():
    if 0 <= APP.sel_state < len(APP.states):
        return APP.states[APP.sel_state]
    return None


def cb_st_text(key, conv=str):
    def _cb(sender=None, app_data=None, *r):
        if APP._restoring:
            return
        s = cur_state()
        if s is None:
            return
        try:
            s[key] = conv(app_data)
        except (ValueError, TypeError):
            return
        APP.mark_dirty()
    return _cb


def cb_st_ap(key, conv=float):
    def _cb(sender=None, app_data=None, *r):
        if APP._restoring:
            return
        s = cur_state()
        if s is None:
            return
        try:
            s.setdefault("appearance", {})[key] = conv(app_data)
        except (ValueError, TypeError):
            return
        APP.mark_dirty()
    return _cb


def cb_st_mv(key):
    def _cb(sender=None, app_data=None, *r):
        if APP._restoring:
            return
        s = cur_state()
        if s is None:
            return
        try:
            s.setdefault("movement", {})[key] = float(app_data)
        except (ValueError, TypeError):
            return
        APP.mark_dirty()
    return _cb


def cb_st_shape(sender=None, app_data=None, *r):
    if APP._restoring:
        return
    s = cur_state()
    if s is None:
        return
    s["shape"] = str(app_data)
    APP.mark_dirty()
    refresh_custom_row()


def cb_st_ease(sender=None, app_data=None, *r):
    if APP._restoring:
        return
    s = cur_state()
    if s is None:
        return
    s["easing"] = str(app_data)
    APP.mark_dirty()


@_safe_action
def cb_color_edit(sender=None, app_data=None, *r):
    if APP._restoring:
        return
    s = cur_state()
    if s is None:
        return
    vals = app_data
    if vals is None:
        # DPG sometimes invokes callbacks with no payload: fall back to
        # the widget's live value instead of dying silently (widget keeps
        # showing the picked color while the state never updates).
        try:
            vals = dpg.get_value(sender or "st_color_edit")
        except Exception:
            return
    try:
        comps = [float(vals[i]) for i in range(3)]
    except (ValueError, TypeError, IndexError):
        return
    # DPG may deliver 0-255 or normalized 0-1 floats; a fractional part
    # below 1.0 means normalized (whole numbers are the 0-255 scale).
    if all(0.0 <= v <= 1.0 for v in comps) and \
            any(v != 0.0 and v != 1.0 and v != float(int(v)) for v in comps):
        comps = [v * 255.0 for v in comps]
    r, g, b = [max(0, min(255, int(round(v)))) for v in comps]
    hx = "#%02x%02x%02x" % (r, g, b)
    s.setdefault("appearance", {})["color"] = hx
    s.setdefault("appearance", {})["opacity"] = 255
    try:
        dpg.set_value("st_color_hex", hx)
    except Exception:
        pass
    APP.mark_dirty()


@_safe_action
def cb_color_hex(sender=None, app_data=None, *r):
    if APP._restoring:
        return
    s = cur_state()
    if s is None:
        return
    hx = str(app_data).strip() if app_data is not None else ""
    if not hx:
        try:
            hx = str(dpg.get_value("st_color_hex")).strip()
        except Exception:
            return
    import re as _re
    if not _re.fullmatch(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})", hx):
        # tolerate a missing leading '#'
        if _re.fullmatch(r"([0-9a-fA-F]{6}|[0-9a-fA-F]{3})", hx):
            hx = "#" + hx
        else:
            return
    s.setdefault("appearance", {})["color"] = hx
    s.setdefault("appearance", {})["opacity"] = 255
    try:
        dpg.set_value("st_color_edit", tuple(hex_to_rgb(hx)) + (255,))
    except Exception:
        pass
    APP.mark_dirty()


def refresh_custom_row():
    try:
        s = cur_state()
        show = s is not None and str(s.get("shape", "")).lower() == "custom"
        dpg.configure_item("row_custom", show=show)
        dpg.configure_item("custom_hint", show=show)
        multi = show and APP.ptype == "3d" and len(APP._custom_nodes) > 1
        dpg.configure_item("row_custom_node", show=bool(multi))
        if show:
            dpg.set_value("upload_btn_label",
                          "Upload 3D" if APP.ptype == "3d" else "Upload image")
            cm = (s.get("customModel") or {}) if s else {}
            dpg.set_value("custom_file_text",
                          cm.get("file") or "no file")
    except Exception:
        pass


def rebuild_node_combo(nodes, keep=""):
    APP._custom_nodes = list(nodes)
    try:
        items = nodes if nodes else ["(whole file)"]
        dpg.configure_item("st_node", items=items)
        dpg.set_value("st_node", keep if keep in nodes else (nodes[0] if nodes else "(whole file)"))
    except Exception:
        pass


def refresh_chips():
    try:
        dpg.delete_item("chip_group", children_only=True)
        for i, s in enumerate(APP.states):
            sel = (i == APP.sel_state)
            dpg.add_button(label=("● " if sel else "○ ") + str(s.get("label")),
                           parent="chip_group",
                           callback=lambda *a, u=i: select_state(u))
    except Exception:
        pass


@_safe_action
def select_state(i):
    APP.sel_state = max(0, min(i, len(APP.states) - 1))
    APP.sync_state_form()
    refresh_chips()
    APP.mark_dirty()
    APP.history_commit()


def set_type(t, commit=True):
    APP.ptype = t
    APP.editor_mode = ("trail3d" if t == "3d" else "trail2d") \
        if getattr(APP, "trail", False) else t
    try:
        dpg.set_value("type_radio", "3D" if t == "3d" else "2D")
        zshapes = PS.ZONE_3D if t == "3d" else PS.ZONE_2D
        dpg.configure_item("em_zshape", items=zshapes)
        pshapes = PS.SHAPES_3D if t == "3d" else PS.SHAPES_2D
        dpg.configure_item("st_shape", items=pshapes)
        show3 = (t == "3d")
        dpg.configure_item("row_gz", show=show3)
        dpg.configure_item("row_diry", show=show3)
        dpg.configure_item("row_depth", show=show3)
        dpg.configure_item("row_zonemode", show=show3)
        dpg.set_value("dirz_label", "Dir. Z" if show3 else "Direction")
        tr = bool(getattr(APP, "trail", False))
        dpg.configure_item("side_particles_top", show=not tr)
        dpg.configure_item("side_particles_rest", show=not tr)
        dpg.configure_item("side_trails", show=tr)
        sync_trails_visibility()
        z = APP.em.get("emissionZone", {})
        if t == "3d":
            z["shape"] = str(z.get("shape", "sphere")).lower()
            if z["shape"] not in PS.ZONE_3D:
                z["shape"] = "sphere"
            dpg.set_value("em_zshape", z["shape"])
        else:
            if z.get("shape") not in PS.ZONE_2D:
                z["shape"] = "Circle"
            dpg.set_value("em_zshape", z["shape"])
        s = cur_state()
        if s is not None and str(s.get("shape", "")).lower() not in pshapes:
            s["shape"] = pshapes[0]
        APP.sync_state_form()
        refresh_custom_row()
    except Exception:
        pass
    APP.mark_dirty()
    if commit:
        APP.history_commit()


@_safe_action
def on_type_radio(sender=None, app_data=None, *r):
    try:
        v = app_data if app_data is not None else dpg.get_value("type_radio")
    except Exception:
        v = "2D"
    t = "3d" if str(v).upper() == "3D" else "2d"
    if t != APP.ptype:
        set_type(t)


# ================= widget sync =================
_orig_mark = App.mark_dirty


def _mark_dirty2(self):
    _orig_mark(self)
    self._need_commit = True
    self._viewport_dirty = True


App.mark_dirty = _mark_dirty2
APP._need_commit = False


def _sf_size(self):
    s = cur_state()
    return float((s.get("appearance", {}) or {}).get("size", 8))


def _sf_shape(self):
    s = cur_state()
    return str((s or {}).get("shape", ""))


App.sf_size = _sf_size
App.sf_shape = _sf_shape


def _set(tag, value):
    try:
        dpg.set_value(tag, value)
    except Exception:
        pass


def sync_state_form(self):
    s = cur_state()
    if s is None:
        return
    ap = s.get("appearance", {})
    mv = s.get("movement", {})
    _set("st_label", str(s.get("label", "")))
    _set("st_dur", float(s.get("duration", 0.5) or 0.5))
    _set("st_shape", str(s.get("shape", "")))
    _set("st_ease", str(s.get("easing", "linear")))
    _set("st_size", float(ap.get("size", 8) or 0))
    _set("st_sizemax", float(ap.get("sizeMax", ap.get("size", 8)) or 0))
    # Show this state's own color (each state keeps its own appearance).
    hx = str(ap.get("color") or "#ffffff")
    import re as _re
    if not _re.fullmatch(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})", hx):
        hx = "#ffffff"
    _set("st_color_hex", hx)
    try:
        dpg.set_value("st_color_edit", tuple(hex_to_rgb(hx)) + (255,))
    except Exception:
        pass
    _set("st_op", float(ap.get("opacity", 255)
                        if ap.get("opacity") is not None else 255))
    _set("st_mins", float(mv.get("minSpeed", 0) or 0))
    _set("st_maxs", float(mv.get("maxSpeed", mv.get("minSpeed", 0)) or 0))
    cm = s.get("customModel") or {}
    _set("custom_file_text", cm.get("file") or "no file")
    rebuild_node_combo(list(cm.get("nodes") or []), keep=cm.get("node", ""))
    refresh_custom_row()


App.sync_state_form = sync_state_form


def _sync_fields_form(f):
    """Push the fields block into the sidebar widgets (defaults when absent)."""
    d = PS.default_fields()
    if isinstance(f, dict):
        for k in ("turbulence", "vortex", "attractor", "collision"):
            if isinstance(f.get(k), dict):
                d[k].update(f[k])
    t, v, a, c = d["turbulence"], d["vortex"], d["attractor"], d["collision"]
    _set("em_turb", float(t.get("amount", 0) or 0))
    _set("em_turbsc", float(t.get("scale", 0.05) or 0))
    _set("em_turbsp", float(t.get("speed", 1.0) or 0))
    _set("em_vortex", float(v.get("strength", 0) or 0))
    _set("em_attr", float(a.get("strength", 0) or 0))
    _set("em_attrr", float(a.get("radius", 200) or 0))
    _set("em_attrx", float(a.get("x", 0) or 0))
    _set("em_attry", float(a.get("y", 0) or 0))
    py = c.get("planeY")
    try:
        py = float(py) if py is not None else None
    except (ValueError, TypeError):
        py = None
    _set("em_plane_on", py is not None)
    _set("em_planey", py if py is not None else 300.0)
    _set("em_bounce", float(c.get("bounce", 0.5) or 0))
    _set("em_fric", float(c.get("friction", 0.1) or 0))


def sync_emitter_form(self):
    e = self.em
    g = e.get("gravity", {})
    z = e.get("emissionZone", {})
    c = e.get("propagationCone", {})
    _set("em_flow", float(e.get("flow", 40)))
    _set("em_max", int(e.get("maxParticles", 300)))
    _set("em_mode", str(e.get("mode", "Infinite")))
    _set("em_rev", bool(e.get("reverse", False)))
    _set("em_align", bool(e.get("alignDir", False)))
    _set("em_blend", str(e.get("blendingMode", "Normal")))
    _set("em_seed", int(e.get("seed", 0) or 0))
    _sync_fields_form(e.get("fields"))
    sync_trails_form()
    _m = e.get("material") or {}
    _fb = _m.get("flipbook") or {}
    _uv = _m.get("uvScroll") or {}
    _sp = _m.get("softParticles") or {}
    _set("em_tex", str(_m.get("texture", "") or ""))
    _set("em_fb_on", bool(_fb.get("enabled", False)))
    _set("em_fb_cols", int(_fb.get("columns", 1) or 1))
    _set("em_fb_rows", int(_fb.get("rows", 1) or 1))
    _set("em_fb_frames", int(_fb.get("frames", 1) or 1))
    _set("em_fb_fps", float(_fb.get("fps", 10.0) or 10.0))
    _set("em_uv_u", float(_uv.get("speedU", 0.0) or 0.0))
    _set("em_uv_v", float(_uv.get("speedV", 0.0) or 0.0))
    _set("em_soft_on", bool(_sp.get("enabled", False)))
    _set("em_soft_amt", float(_sp.get("softness", 1.0) or 1.0))
    _set("em_gx", float(g.get("x", 0)))
    _set("em_gy", float(g.get("y", 0)))
    _set("em_gz", float(g.get("z", 0)))
    _set("em_zshape", str(z.get("shape", "Circle")))
    if self.ptype == "3d":
        _set("em_rot", float(z.get("rotationZ", z.get("rotation", 0)) or 0))
    else:
        _set("em_rot", float(z.get("rotation", 0) or 0))
    _set("em_radius", float(z.get("radius", 10) or 0))
    _set("em_width", float(z.get("width", 100) or 0))
    _set("em_height", float(z.get("height", 60) or 0))
    _set("em_length", float(z.get("length", 100) or 0))
    _set("em_depth", float(z.get("depth", 60) or 0))
    _set("em_zonemode", str(z.get("mode", "Surface")))
    _set("em_showzone", bool(z.get("showZone", True)))
    if self.ptype == "3d":
        _set("em_dirz", float(c.get("directionZ", c.get("direction", 0)) or 0))
    else:
        _set("em_dirz", float(c.get("direction", 0) or 0))
    _set("em_diry", float(c.get("directionY", 0) or 0))
    _set("em_spread", float(c.get("spread", 90) or 0))
    _set("em_showcone", bool(c.get("showCone", True)))


App.sync_emitter_form = sync_emitter_form


def sync_all(self):
    _set("filename_input", self.filename)
    _set("colormode_radio",
         "Selected" if self.colormode == "selected" else "Gradient")
    self.sync_emitter_form()
    self.sync_state_form()
    refresh_chips()


App.sync_all = sync_all


def cb_zone_rot(sender=None, app_data=None, *r):
    try:
        v = float(app_data)
    except (ValueError, TypeError):
        return
    z = APP.em.setdefault("emissionZone", {})
    if APP.ptype == "3d":
        z["rotationZ"] = v
    else:
        z["rotation"] = v
    APP.mark_dirty()


def cb_dirz(sender=None, app_data=None, *r):
    try:
        v = float(app_data)
    except (ValueError, TypeError):
        return
    c = APP.em.setdefault("propagationCone", {})
    if APP.ptype == "3d":
        c["directionZ"] = v
    else:
        c["direction"] = v
    APP.mark_dirty()


def cb_colormode(sender=None, app_data=None, *r):
    APP.colormode = "selected" if str(app_data) == "Selected" else "gradient"
    APP.mark_dirty()


def cb_st_node(sender=None, app_data=None, *r):
    if APP._restoring:
        return
    s = cur_state()
    if s is None:
        return
    v = str(app_data)
    if v == "(whole file)":
        v = ""
    cm = s.setdefault("customModel", {"file": "", "node": "", "kind": "model",
                                      "nodes": list(APP._custom_nodes)})
    cm["node"] = v
    _validate_custom_node(s)  # bone node -> whole file + warning
    APP.mark_dirty()


# ================= UI construction =================
def sec(title):
    dpg.add_text(title, color=list(MUTED) + [255])
    dpg.add_separator()


def num_row(label, tag, default, cb, width=-1):
    with dpg.group(horizontal=True):
        dpg.add_text(label, color=list(MUTED) + [255])
        dpg.add_input_float(tag=tag, default_value=float(default), width=width,
                            callback=cb)


try:
    import trail_widgets as TW
    HAS_TRAIL_WIDGETS = True
except Exception:
    TW = None
    HAS_TRAIL_WIDGETS = False

try:
    import trail_templates_ui as TTU
    HAS_TPL_UI = True
except Exception:
    TTU = None
    HAS_TPL_UI = False


TRAIL_EDITORS = {}  # dl_tag -> CurveEditor/GradientEditor
TRAIL_DRAG_LABELS = {}  # label_tag -> (key, step)
TRAIL_SECTIONS = [
    ("A", "Trail"),
    ("B", "Shape"),
    ("C", "Color"),
    ("D", "Texture"),
    ("E", "Per-Particle"),
    ("F", "Lighting & Sorting"),
    ("G", "Tools & Motion"),
]
TRAIL_SEC_TITLES = dict(TRAIL_SECTIONS)
TRAIL_UI_STATE_FILE = "trail_ui.json"


def _trail_spec(key):
    for f in PS.TRAIL_SCHEMA:
        if f["key"] == key:
            return f
    return None


def trail_tag(key):
    return "trx_" + key


def rebake_trails_lut():
    """Bake width/gradient LUTs from the live block (only on change)."""
    try:
        t = APP.em.get("trails") or {}
        APP.trail_lut = {
            "w": PS.bake_curve(t.get("widthCurve"), 64),
            "c": PS.bake_gradient(t.get("colorStops"), t.get("alphaStops")),
            "lc": PS.bake_gradient(t.get("lifeColorStops"),
                                   t.get("lifeAlphaStops")),
        }
    except Exception:
        pass


def trail_ui_state(load=True):
    """Persist foldout collapse state (session file, never the effect)."""
    try:
        if load:
            p = os.path.join(PS.app_base_dir(), TRAIL_UI_STATE_FILE)
            if os.path.isfile(p):
                with open(p, encoding="utf-8") as f:
                    APP.trail_collapsed.update(json.load(f))
        else:
            p = os.path.join(PS.app_base_dir(), TRAIL_UI_STATE_FILE)
            with open(p, "w", encoding="utf-8") as f:
                json.dump(getattr(APP, "trail_collapsed", {}), f)
    except Exception:
        pass


def cb_trail_num(key):
    spec = _trail_spec(key) or {}
    conv = int if spec.get("type") == "int" else float
    lo, hi = spec.get("min"), spec.get("max")

    def _cb(sender=None, app_data=None, *r):
        try:
            v = conv(app_data)
            if lo is not None:
                v = max(lo, v)
            if hi is not None:
                v = min(hi, v)
            em_set(("trails", key), v)
            try:
                dpg.set_value(trail_tag(key), v)
            except Exception:
                pass
            if key in ("widthCurve", "colorStops", "alphaStops",
                       "lifeColorStops", "lifeAlphaStops"):
                rebake_trails_lut()
            if key == "source":
                sync_trails_visibility()
        except (ValueError, TypeError):
            pass
    return _cb


def cb_trail_bool(key):
    def _cb(sender=None, app_data=None, *r):
        em_set(("trails", key), bool(app_data))
        if key == "source":
            sync_trails_visibility()
    return _cb


def cb_trail_combo(key):
    def _cb(sender=None, app_data=None, *r):
        em_set(("trails", key), str(app_data))
        if key == "source":
            sync_trails_visibility()
    return _cb


def cb_trail_text(key):
    def _cb(sender=None, app_data=None, *r):
        em_set(("trails", key), str(app_data or ""))
    return _cb


def trail_reset_section(sec):
    try:
        d = PS.default_trails()
        t = APP.em.setdefault("trails", {})
        for f in PS.TRAIL_SCHEMA:
            if f["sec"] == sec and f["key"] in d:
                t[f["key"]] = d[f["key"]]
        APP.mark_dirty()
        rebake_trails_lut()
        sync_trails_form()
    except Exception:
        pass


def trail_section_clipboard(sec, mode):
    """Copy/paste one section (or the whole block) via the OS clipboard."""
    try:
        keys = [f["key"] for f in PS.TRAIL_SCHEMA
                if sec == "*" or f["sec"] == sec]
        if mode == "copy":
            t = APP.em.get("trails") or {}
            dpg.set_clipboard_text(json.dumps(
                {k: t.get(k) for k in keys}, ensure_ascii=False))
        else:
            raw = dpg.get_clipboard_text()
            data = json.loads(raw)
            t = APP.em.setdefault("trails", {})
            for k in keys:
                if k in data:
                    t[k] = data[k]
            APP.em["trails"] = PS.sanitize_trails(t)
            APP.mark_dirty()
            rebake_trails_lut()
            sync_trails_form()
    except Exception:
        pass


def trail_step_row(key):
    """Unity-style row: drag-label + input + -/+ steppers + tooltip."""
    spec = _trail_spec(key)
    if spec is None:
        return
    tag = trail_tag(key)
    ty = spec["type"]
    step = spec.get("step", 1 if ty == "int" else 0.1)
    with dpg.group(horizontal=True):
        lab = dpg.add_text(spec["label"], color=list(MUTED) + [255],
                            tag=tag + "_lab")
        if spec.get("hint"):
            with dpg.tooltip(lab):
                dpg.add_text(spec["hint"], wrap=240)
        if ty == "bool":
            dpg.add_checkbox(tag=tag, callback=cb_trail_bool(key))
        elif ty == "combo":
            dpg.add_combo(tag=tag, items=list(spec["items"]),
                          width=-1, callback=cb_trail_combo(key))
        elif ty in ("color", "text", "file"):
            dpg.add_input_text(tag=tag, width=-1,
                               callback=cb_trail_text(key))
            if ty == "file":
                dpg.add_button(label="Import", width=60,
                               callback=lambda *a, k=key: pick_trail_texture(k))
        else:
            dpg.add_input_float(tag=tag, width=-1, step=step,
                                step_fast=step * 10.0,
                                callback=cb_trail_num(key))
            TRAIL_DRAG_LABELS[lab] = (key, step)


def _trail_step(key, delta):
    try:
        t = APP.em.get("trails") or {}
        spec = _trail_spec(key) or {}
        conv = int if spec.get("type") == "int" else float
        v = conv(t.get(key, 0)) + delta
        if spec.get("min") is not None:
            v = max(spec["min"], v)
        if spec.get("max") is not None:
            v = min(spec["max"], v)
        em_set(("trails", key), v)
        try:
            dpg.set_value(trail_tag(key), v)
        except Exception:
            pass
    except (ValueError, TypeError):
        pass


def trail_drag_tick():
    """Global left-drag router: dragging a row label scrubs its value."""
    try:
        for lab, (key, step) in TRAIL_DRAG_LABELS.items():
            try:
                if not dpg.is_item_hovered(lab):
                    continue
            except Exception:
                continue
            try:
                dx = float(dpg.get_mouse_drag_delta()[0])
            except Exception:
                dx = 0.0
            if dx:
                try:
                    dpg.reset_mouse_drag_tracker()
                except Exception:
                    pass
                _trail_step(key, dx * step * 0.1)
                break
    except Exception:
        pass


def _trail_sec_open(sec, sender=None, app_data=None):
    """Header clicked: persist the new collapse state (matches DPG toggle)."""
    try:
        APP.trail_collapsed[sec] = not APP.trail_collapsed.get(
            sec, sec in ("E", "F"))
        trail_ui_state(load=False)
    except Exception:
        pass


def build_trail_section(sec, title, row_keys):
    """One foldout: rows live inside the header (closed = zero cost)."""
    collapsed = APP.trail_collapsed.get(sec, sec in ("E", "F"))
    with dpg.group(tag="trail_sec_" + sec):
        with dpg.group(horizontal=True):
            dpg.add_collapsing_header(
                label=title, tag="trail_hd_" + sec,
                default_open=not collapsed)
            dpg.push_container_stack("trail_hd_" + sec)
            for key in row_keys:
                if key == "widthCurve":
                    _build_curve_row()
                elif key == "colorStops":
                    _build_grad_row("trail_grad", "Color Stops",
                                    "colorStops", "alphaStops")
                elif key == "lifeColorStops":
                    _build_grad_row("trail_lifegrad", "Life Gradient",
                                    "lifeColorStops", "lifeAlphaStops")
                elif key in ("alphaStops", "lifeAlphaStops"):
                    continue
                else:
                    trail_step_row(key)
            dpg.pop_container_stack()
            dpg.add_button(label="R", width=24,
                           callback=lambda *a, s=sec: trail_reset_section(s))
    try:
        with dpg.popup("trail_hd_" + sec,
                       mousebutton=dpg.mvMouseButton_Right):
            dpg.add_button(label="Reset section", width=140,
                           callback=lambda *a, s=sec: trail_reset_section(s))
            dpg.add_button(label="Copy section", width=140,
                           callback=lambda *a, s=sec: trail_section_clipboard(
                               s, "copy"))
            dpg.add_button(label="Paste section", width=140,
                           callback=lambda *a, s=sec: trail_section_clipboard(
                               s, "paste"))
    except Exception:
        pass
    try:
        with dpg.item_handler_registry(
                tag="trail_hd_" + sec + "_hr") as hr:
            dpg.add_item_clicked_handler(
                callback=lambda *a, s=sec: _trail_sec_open(s))
        dpg.bind_item_handler_registry("trail_hd_" + sec,
                                       "trail_hd_" + sec + "_hr")
    except Exception:
        pass


def _trail_curve_changed(keys):
    em_set(("trails", "widthCurve"), keys)
    rebake_trails_lut()


def _trail_grad_changed(colors, alphas):
    em_set(("trails", "colorStops"), colors)
    em_set(("trails", "alphaStops"), alphas)
    rebake_trails_lut()


def _trail_lifegrad_changed(colors, alphas):
    em_set(("trails", "lifeColorStops"), colors)
    em_set(("trails", "lifeAlphaStops"), alphas)
    rebake_trails_lut()


def sync_trails_visibility():
    """E visible only for per-particle sources; F-3D rows greyed in 2D."""
    try:
        t = APP.em.get("trails") or {}
        show_e = str(t.get("source", "particles")) == "particles"
        dpg.configure_item("trail_sec_E", show=show_e)
        is3d = APP.ptype == "3d"
        for tag in ("trx_genLighting", "trx_castShadow",
                    "trx_receiveShadow", "trx_softFade"):
            try:
                dpg.configure_item(tag, enabled=is3d)
            except Exception:
                pass
    except Exception:
        pass


def build_trail_inspector():
    by_sec = {}
    for f in PS.TRAIL_SCHEMA:
        by_sec.setdefault(f["sec"], []).append(f["key"])
    for sec, title in TRAIL_SECTIONS:
        build_trail_section(sec, title, by_sec.get(sec, []))
    _build_trail_tools()
    _build_trail_templates_section()


def _build_trail_templates_section():
    """Sibling of the particle Templates row.

    Full category names must never truncate in the 320px panel, so the
    five buttons wrap 2 + 2 + 1 (small buttons) instead of 3 + 2.
    """
    sec("Templates")
    _rows = [[("combat", "Combat & Weapons"), ("magic", "Magic & Energy")],
             [("movement", "Movement & Vehicles"),
              ("nature", "Nature & Elements")],
             [("stylized", "Stylized & Tools")]]
    for _row in _rows:
        with dpg.group(horizontal=True):
            for _cid, _clab in _row:
                dpg.add_button(label=_clab, width=128, small=True,
                               callback=lambda *a, u=_cid: TTU.open_popup(u) if HAS_TPL_UI else None)
    dpg.add_text("", tag="tpl_applied", color=list(MUTED) + [255], wrap=250)


def _build_curve_row():
    dpg.add_text("Width Curve (0=head, 1=tail)",
                 color=list(MUTED) + [255])
    if not HAS_TRAIL_WIDGETS:
        return
    t = APP.em.get("trails") or {}
    ed = TW.CurveEditor("trail_wcurve", t.get("widthCurve"),
                        _trail_curve_changed)
    ed.build()
    TRAIL_EDITORS["trail_wcurve_dl"] = ed


def _build_grad_row(tag, label, ckey, akey):
    dpg.add_text(label, color=list(MUTED) + [255])
    if not HAS_TRAIL_WIDGETS:
        return
    t = APP.em.get("trails") or {}
    cb = _trail_grad_changed if tag == "trail_grad" else \
        _trail_lifegrad_changed
    ed = TW.GradientEditor(tag, t.get(ckey), t.get(akey), cb)
    ed.build()
    TRAIL_EDITORS[tag + "_dl"] = ed


def _build_trail_tools():
    with dpg.group(horizontal=True):
        dpg.add_text("Preset", color=list(MUTED) + [255])
        dpg.add_combo(tag="trail_preset_combo", items=_trail_preset_names(),
                      width=-1, callback=_on_trail_preset)
    with dpg.group(horizontal=True):
        dpg.add_input_text(tag="trail_preset_name", default_value="",
                           width=118)
        dpg.add_button(label="Save", width=52,
                       callback=lambda *a: _trail_preset_save())
        dpg.add_button(label="Del", width=44,
                       callback=lambda *a: _trail_preset_delete())
    with dpg.group(horizontal=True):
        dpg.add_button(label="Copy trails", width=110,
                       callback=lambda *a: trail_section_clipboard("*",
                                                                  "copy"))
        dpg.add_button(label="Paste trails", width=110,
                       callback=lambda *a: trail_section_clipboard("*",
                                                                   "paste"))



def _trail_preset_names():
    try:
        names = []
        for f in sorted(os.listdir(os.path.join(PS.app_base_dir(),
                                                "presets"))):
            if f.startswith("trail_") and f.endswith(".json"):
                names.append(os.path.splitext(f)[0])
        return names
    except Exception:
        return []


def _on_trail_preset(sender=None, app_data=None, *r):
    if app_data:
        load_trail_preset(str(app_data))


def _trail_preset_save():
    try:
        name = "".join(
            c if (c.isalnum() or c in ("_", "-")) else "_"
            for c in dpg.get_value("trail_preset_name"))[:48]
        if not name:
            return
        if not name.startswith("trail_"):
            name = "trail_" + name
        eff = APP.current_effect()
        p = os.path.join(PS.app_base_dir(), "presets", name + ".json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(eff, f, ensure_ascii=False, indent=2)
        dpg.configure_item("trail_preset_combo",
                           items=_trail_preset_names())
        dpg.set_value("trail_preset_combo", name)
        APP.set_status("Preset saved: " + name, OK)
    except Exception as e:
        show_msg("Error", str(e))


def _trail_preset_delete():
    try:
        name = dpg.get_value("trail_preset_combo")
        if not name:
            return
        p = os.path.join(PS.app_base_dir(), "presets", name + ".json")
        if os.path.isfile(p):
            os.remove(p)
        dpg.configure_item("trail_preset_combo",
                           items=_trail_preset_names())
        APP.set_status("Preset deleted: " + name, WARN)
    except Exception as e:
        show_msg("Error", str(e))


def sync_trails_form():
    """Push the trails block into schema widgets + editors."""
    t = PS.sanitize_trails((APP.em.get("trails") or {}))
    for f in PS.TRAIL_SCHEMA:
        k, ty = f["key"], f["type"]
        if ty in ("curve", "gradient-color", "gradient-alpha"):
            continue
        try:
            v = t.get(k, PS.default_trails()[k])
            if ty == "int":
                v = int(v)
            elif ty == "float":
                v = float(v)
            elif ty in ("bool",):
                v = bool(v)
            else:
                v = str(v)
            _set(trail_tag(k), v)
        except Exception:
            pass
    try:
        ed = TRAIL_EDITORS.get("trail_wcurve_dl")
        if ed is not None:
            ed.set_keys(t.get("widthCurve"))
        ed = TRAIL_EDITORS.get("trail_grad_dl")
        if ed is not None:
            ed.set_stops(t.get("colorStops"), t.get("alphaStops"))
        ed = TRAIL_EDITORS.get("trail_lifegrad_dl")
        if ed is not None:
            ed.set_stops(t.get("lifeColorStops"), t.get("lifeAlphaStops"))
        try:
            dpg.set_value("trail_preset_combo", "")
        except Exception:
            pass
    except Exception:
        pass
    sync_trails_visibility()
    rebake_trails_lut()


def sync_trails_changed(changed):
    """Set only the widgets whose field ids really changed (template apply)."""
    try:
        t = APP.em.get("trails") or {}
        for key in changed or []:
            if key in ("widthCurve", "colorStops", "alphaStops",
                       "lifeColorStops", "lifeAlphaStops"):
                continue
            try:
                _set(trail_tag(key), t.get(key))
            except Exception:
                pass
        ed = TRAIL_EDITORS.get("trail_wcurve_dl")
        if ed is not None and "widthCurve" in (changed or []):
            ed.set_keys(t.get("widthCurve"))
        ed = TRAIL_EDITORS.get("trail_grad_dl")
        if ed is not None and ("colorStops" in (changed or []) or
                               "alphaStops" in (changed or [])):
            ed.set_stops(t.get("colorStops"), t.get("alphaStops"))
        ed = TRAIL_EDITORS.get("trail_lifegrad_dl")
        if ed is not None and ("lifeColorStops" in (changed or []) or
                               "lifeAlphaStops" in (changed or [])):
            ed.set_stops(t.get("lifeColorStops"), t.get("lifeAlphaStops"))
    except Exception:
        pass
    sync_trails_visibility()


def trail_reset_all():
    """Whole-block reset (popup footer)."""
    try:
        APP.em["trails"] = PS.default_trails()
        APP.mark_dirty()
        rebake_trails_lut()
        sync_trails_form()
    except Exception:
        pass


def init_tpl_ctx():
    if not HAS_TPL_UI:
        return
    TTU.init_ctx(
        get_ptype=lambda: APP.ptype,
        get_trails=lambda: APP.em.get("trails") or {},
        set_trails=lambda new: APP.em.__setitem__("trails", dict(new)),
        sync_changed=lambda ch: sync_trails_changed(ch),
        rebake=lambda: rebake_trails_lut(),
        reset_sim=restart_preview_playback,
        dirty=lambda: APP.mark_dirty(),
        commit=lambda msg: (APP.history_commit(),
                            APP.set_status(msg, OK)),
        status=lambda msg: (APP.set_status(msg, OK),
                            setattr(APP, "_tpl_t", time.time())),
        reset_trails=lambda: trail_reset_all())


def build_sidebar():
    with dpg.group(tag="side_particles_top"):
        sec("Emitter")
        dpg.add_text("2D  X 0.0  Y 0.0", tag="viewport_emitter_text",
                     color=list(MUTED) + [255])
        dpg.add_text("PARTICLE OUTPUT", color=list(MUTED) + [255])
        num_row("Flow", "em_flow", 40, cb_em_float(("flow",)))
        with dpg.group(horizontal=True):
            dpg.add_text("Max", color=list(MUTED) + [255])
            dpg.add_input_int(tag="em_max", default_value=300, width=-1,
                              callback=cb_em_int(("maxParticles",)))
        with dpg.group(horizontal=True):
            dpg.add_text("Mode", color=list(MUTED) + [255])
            dpg.add_combo(tag="em_mode", items=PS.MODES, default_value="Infinite",
                          width=-1, callback=cb_em_combo(("mode",)))
        with dpg.group(horizontal=True):
            dpg.add_text("Reverse", color=list(MUTED) + [255])
            dpg.add_checkbox(tag="em_rev", callback=cb_em_bool(("reverse",)))
        with dpg.group(horizontal=True):
            dpg.add_text("Align dir.", color=list(MUTED) + [255])
            dpg.add_checkbox(tag="em_align", default_value=True,
                             callback=cb_em_bool(("alignDir",)))
        with dpg.group(horizontal=True):
            dpg.add_text("Blend", color=list(MUTED) + [255])
            dpg.add_combo(tag="em_blend", items=PS.BLEND_MODES, default_value="Normal",
                          width=-1, callback=cb_em_combo(("blendingMode",)))
        with dpg.group(horizontal=True):
            dpg.add_text("Seed", color=list(MUTED) + [255])
            dpg.add_input_int(tag="em_seed", default_value=0, width=-1,
                              callback=cb_em_seed)
    dpg.add_text("FORCE FIELDS", color=list(MUTED) + [255])
    num_row("Turb amount", "em_turb", 0, cb_em_float(("fields", "turbulence", "amount")))
    num_row("Turb scale", "em_turbsc", 0.05, cb_em_float(("fields", "turbulence", "scale")))
    num_row("Turb speed", "em_turbsp", 1.0, cb_em_float(("fields", "turbulence", "speed")))
    num_row("Vortex", "em_vortex", 0, cb_em_float(("fields", "vortex", "strength")))
    num_row("Attr strength", "em_attr", 0, cb_em_float(("fields", "attractor", "strength")))
    num_row("Attr radius", "em_attrr", 200, cb_em_float(("fields", "attractor", "radius")))
    num_row("Attr X", "em_attrx", 0, cb_em_float(("fields", "attractor", "x")))
    num_row("Attr Y", "em_attry", 0, cb_em_float(("fields", "attractor", "y")))
    with dpg.group(horizontal=True):
        dpg.add_text("Plane", color=list(MUTED) + [255])
        dpg.add_checkbox(tag="em_plane_on", callback=cb_field_plane_toggle)
    num_row("Plane Y", "em_planey", 300, cb_field_plane_y)
    num_row("Bounce", "em_bounce", 0.5, cb_em_float(("fields", "collision", "bounce")))
    num_row("Friction", "em_fric", 0.1, cb_em_float(("fields", "collision", "friction")))
    with dpg.group(tag="side_trails", show=False):
        build_trail_inspector()
    with dpg.group(tag="side_particles_rest"):
        dpg.add_text("GRAVITY", color=list(MUTED) + [255])
        num_row("Gravity X", "em_gx", 0, cb_em_float(("gravity", "x")))
        num_row("Gravity Y", "em_gy", 0, cb_em_float(("gravity", "y")))
        with dpg.group(horizontal=True, tag="row_gz", show=False):
            dpg.add_text("Gravity Z", color=list(MUTED) + [255])
            dpg.add_input_float(tag="em_gz", default_value=0, width=-1,
                                callback=cb_em_float(("gravity", "z")))
        dpg.add_text("EMISSION ZONE", color=list(MUTED) + [255])
        with dpg.group(horizontal=True):
            dpg.add_text("Shape", color=list(MUTED) + [255])
            dpg.add_combo(tag="em_zshape", items=PS.ZONE_2D, default_value="Circle",
                          width=-1, callback=cb_em_combo(("emissionZone", "shape")))
        num_row("Rotation", "em_rot", 0, cb_zone_rot)
        num_row("Radius", "em_radius", 10, cb_em_float(("emissionZone", "radius")))
        num_row("Width", "em_width", 100, cb_em_float(("emissionZone", "width")))
        num_row("Height", "em_height", 60, cb_em_float(("emissionZone", "height")))
        num_row("Length", "em_length", 100, cb_em_float(("emissionZone", "length")))
        with dpg.group(horizontal=True, tag="row_depth", show=False):
            dpg.add_text("Depth", color=list(MUTED) + [255])
            dpg.add_input_float(tag="em_depth", default_value=60, width=-1,
                                callback=cb_em_float(("emissionZone", "depth")))
        with dpg.group(horizontal=True, tag="row_zonemode", show=False):
            dpg.add_text("Mode", color=list(MUTED) + [255])
            dpg.add_radio_button(tag="em_zonemode", items=PS.ZONE_MODE,
                                 default_value="Surface", horizontal=True,
                                 callback=cb_em_combo(("emissionZone", "mode")))
        with dpg.group(horizontal=True):
            dpg.add_text("Show zone", color=list(MUTED) + [255])
            dpg.add_checkbox(tag="em_showzone", default_value=True,
                             callback=cb_em_bool(("emissionZone", "showZone")))
        dpg.add_text("PROPAGATION CONE", color=list(MUTED) + [255])
        with dpg.group(horizontal=True):
            dpg.add_text("Direction", color=list(MUTED) + [255], tag="dirz_label")
            dpg.add_input_float(tag="em_dirz", default_value=0, width=-1,
                                callback=cb_dirz)
        with dpg.group(horizontal=True, tag="row_diry", show=False):
            dpg.add_text("Dir. Y", color=list(MUTED) + [255])
            dpg.add_input_float(tag="em_diry", default_value=0, width=-1,
                                callback=cb_em_float(("propagationCone",
                                                      "directionY")))
        num_row("Spread", "em_spread", 90,
                cb_em_float(("propagationCone", "spread")))
        with dpg.group(horizontal=True):
            dpg.add_text("Show cone", color=list(MUTED) + [255])
            dpg.add_checkbox(tag="em_showcone", default_value=True,
                             callback=cb_em_bool(("propagationCone", "showCone")))
        sec("Material (texture / flipbook / UV / soft)")
        with dpg.group(horizontal=True):
            dpg.add_text("Texture", color=list(MUTED) + [255])
            dpg.add_button(label="Import", callback=pick_material_texture, width=60)
            dpg.add_input_text(tag="em_tex", default_value="", width=-1,
                               callback=cb_em_text(("material", "texture")))
        with dpg.group(horizontal=True):
            dpg.add_text("Flipbook", color=list(MUTED) + [255])
            dpg.add_checkbox(tag="em_fb_on", callback=cb_em_bool(("material", "flipbook", "enabled")))
        num_row("FB cols", "em_fb_cols", 4, cb_em_int(("material", "flipbook", "columns")))
        num_row("FB rows", "em_fb_rows", 4, cb_em_int(("material", "flipbook", "rows")))
        num_row("FB frames", "em_fb_frames", 16, cb_em_int(("material", "flipbook", "frames")))
        num_row("FB fps", "em_fb_fps", 12.0, cb_em_float(("material", "flipbook", "fps")))
        with dpg.group(horizontal=True):
            dpg.add_text("UV scroll U", color=list(MUTED) + [255])
            dpg.add_input_float(tag="em_uv_u", default_value=0.0, width=-1,
                                callback=cb_em_float(("material", "uvScroll", "speedU")))
        with dpg.group(horizontal=True):
            dpg.add_text("UV scroll V", color=list(MUTED) + [255])
            dpg.add_input_float(tag="em_uv_v", default_value=0.0, width=-1,
                                callback=cb_em_float(("material", "uvScroll", "speedV")))
        with dpg.group(horizontal=True):
            dpg.add_text("Soft particles", color=list(MUTED) + [255])
            dpg.add_checkbox(tag="em_soft_on", callback=cb_em_bool(("material", "softParticles", "enabled")))
        num_row("Softness", "em_soft_amt", 1.0, cb_em_float(("material", "softParticles", "softness")))
        sec("States")
        with dpg.group(horizontal=True):
            dpg.add_text("Preview", color=list(MUTED) + [255])
            dpg.add_radio_button(tag="colormode_radio",
                                 items=["Selected", "Gradient"],
                                 default_value="Gradient", horizontal=True,
                                 callback=cb_colormode)
        with dpg.group(horizontal=True):
            dpg.add_text("Label", color=list(MUTED) + [255])
            dpg.add_input_text(tag="st_label", default_value="birth", width=-1,
                               callback=cb_st_text("label"))
        with dpg.group(horizontal=True):
            dpg.add_text("Duration", color=list(MUTED) + [255])
            dpg.add_input_float(tag="st_dur", default_value=0.5, width=-1,
                                callback=cb_st_text("duration", float))
        with dpg.group(horizontal=True):
            dpg.add_text("Shape", color=list(MUTED) + [255])
            dpg.add_combo(tag="st_shape", items=PS.SHAPES_2D,
                          default_value="circle", width=-1, callback=cb_st_shape)
        with dpg.group(horizontal=True):
            dpg.add_text("Easing", color=list(MUTED) + [255])
            dpg.add_combo(tag="st_ease", items=PS.EASINGS,
                          default_value="linear", width=-1, callback=cb_st_ease)
        with dpg.group(horizontal=True):
            dpg.add_text("Size", color=list(MUTED) + [255])
            dpg.add_input_float(tag="st_size", default_value=8, width=-1,
                                callback=cb_st_ap("size"))
        with dpg.group(horizontal=True):
            dpg.add_text("SizeMax", color=list(MUTED) + [255])
            dpg.add_input_float(tag="st_sizemax", default_value=12, width=-1,
                                callback=cb_st_ap("sizeMax"))
        with dpg.group(horizontal=True):
            dpg.add_text("Color", color=list(MUTED) + [255])
            dpg.add_color_edit(tag="st_color_edit",
                               default_value=(255, 255, 255, 255), width=-1,
                               callback=cb_color_edit)
            dpg.add_input_text(tag="st_color_hex", default_value="#ffffff",
                               width=90, callback=cb_color_hex)
        with dpg.group(horizontal=True):
            dpg.add_text("Opacity", color=list(MUTED) + [255])
            dpg.add_input_float(tag="st_op", default_value=255, width=-1,
                                callback=cb_st_ap("opacity",
                                                  lambda v: int(float(v))))
        with dpg.group(horizontal=True):
            dpg.add_text("MinSpeed", color=list(MUTED) + [255])
            dpg.add_input_float(tag="st_mins", default_value=60, width=-1,
                                callback=cb_st_mv("minSpeed"))
        with dpg.group(horizontal=True):
            dpg.add_text("MaxSpd", color=list(MUTED) + [255])
            dpg.add_input_float(tag="st_maxs", default_value=160, width=-1,
                                callback=cb_st_mv("maxSpeed"))
        with dpg.group(horizontal=True):
            dpg.add_button(label="Save", callback=lambda *a: save_state(),
                           width=90)
            dpg.add_button(label="Delete", callback=lambda *a: del_state(),
                           width=90)
        with dpg.group(horizontal=True, tag="row_custom", show=False):
            dpg.add_button(label="Upload 3D", tag="upload_btn_label",
                           callback=lambda *a: upload_custom_model(), width=110)
            dpg.add_text("no file", tag="custom_file_text",
                         color=list(MUTED) + [255])
            dpg.add_button(label="X", callback=lambda *a: clear_custom_model(),
                           width=30)
        with dpg.group(horizontal=True, tag="row_custom_node", show=False):
            dpg.add_text("Node", color=list(MUTED) + [255])
            dpg.add_combo(tag="st_node", items=["(whole file)"],
                          default_value="(whole file)", width=-1,
                          callback=cb_st_node)
        dpg.add_text("", tag="custom_hint", show=False, wrap=260)
        sec("Templates")
        with dpg.group(horizontal=True):
            for name in PS.TEMPLATES:
                dpg.add_button(label=name, width=74,
                               callback=lambda *a, u=name: apply_template(u))
        dpg.add_button(label="Export JSON", tag="export_btn", width=-1, height=36,
                       callback=lambda *a: do_save_as(), parent="side_child")


def build_topbar():
    with dpg.group(horizontal=True):
        dpg.add_text("Lempo", color=[225, 93, 255, 255])
        dpg.add_input_text(tag="filename_input", default_value="Default",
                           width=130,
                           callback=lambda s, a, *r: setattr(APP, "filename",
                                                         str(a) or "Default"))
        dpg.add_radio_button(tag="type_radio", items=["2D", "3D"],
                             default_value="2D", horizontal=True,
                             callback=on_type_radio)
        dpg.add_button(label="New", callback=lambda *a: do_new(), width=60)
        dpg.add_button(label="Save", callback=lambda *a: do_save(), width=60)
        dpg.add_button(label="Save As", callback=lambda *a: do_save_as(),
                       width=80)
        dpg.add_button(label="Open", callback=lambda *a: do_open(), width=60)


def build_timeline():
    with dpg.group(horizontal=True):
        dpg.add_text("STATES", color=list(MUTED) + [255])
        dpg.add_group(tag="chip_group", horizontal=True)
        dpg.add_button(label="+", callback=lambda *a: add_state(), width=36)
        dpg.add_button(label="Fast preview 60FPS", tag="preview_btn",
                       callback=lambda *a: open_fast_preview())
        dpg.add_button(label="Pause", tag="preview_play_btn",
                       callback=lambda *a: toggle_preview_playback(), width=64)
        dpg.add_button(label="Restart", tag="preview_restart_btn",
                       callback=lambda *a: restart_preview_playback(), width=74)
        dpg.add_button(label="Reopen viewport", tag="viewport_reopen_btn",
                       callback=lambda *a: reopen_web_viewport(), show=False,
                       width=110)
        dpg.add_text("Ready", tag="status_text", color=list(OK) + [255])


def build_viewport():
    with dpg.child_window(tag="vp_child", autosize_x=True, height=-1,
                          border=False):
        dpg.add_text(
            "The web viewport runs in its own window. Use Reopen viewport "
            "if you closed it.",
            tag="web_viewport_notice", wrap=540,
        )
        build_timeline()


def load_fonts():
    """Segoe UI (like the old Tk edition) instead of the built-in
    monospace-looking font. Falls back to default when missing."""
    try:
        candidates = [
            r"C:\Windows\Fonts\segoeui.ttf",
            r"C:\WinNT\Fonts\segoeui.ttf",
        ]
        path = next((p for p in candidates if os.path.isfile(p)), None)
        if path is None:
            return
        with dpg.font_registry():
            dpg.add_font(path, 17, tag="font_ui")
            dpg.add_font(path, 15, tag="font_sm")
        dpg.bind_font("font_ui")
    except Exception as e:
        PS.debug_log("font-fallback", repr(e)[:200])


# ================= chooser modes (data-driven) =================
# id: editor mode; ptype: sim dimensionality ("2d"/"3d");
# trail: Trails/Ribbons overlay flag; key: keyboard shortcut.
MODES = [
    {"id": "2d", "label": "2D  |  Sprites & SVG", "key": "2",
     "ptype": "2d", "trail": False},
    {"id": "3d", "label": "3D  |  Meshes & Billboards", "key": "3",
     "ptype": "3d", "trail": False},
    {"id": "trail2d", "label": "2D  |  Trails & Ribbons", "key": "4",
     "ptype": "2d", "trail": True},
    {"id": "trail3d", "label": "3D  |  Trails & Ribbons", "key": "5",
     "ptype": "3d", "trail": True},
]
MODE_BY_ID = {m["id"]: m for m in MODES}
MODE_BY_KEY = {m["key"]: m for m in MODES}
CHOOSER_BTN_W, CHOOSER_BTN_H = 220, 84


def build_chooser():
    with dpg.window(tag="chooser_win", label="Lempo Particle Editor",
                    modal=True, show=True, no_resize=True, no_move=True,
                    width=480, height=600, pos=[400, 100]):
        try:
            w, h, ch, data = dpg.load_image(
                os.path.join(PS.app_base_dir(), "assets", "app_icon.png"))
            with dpg.texture_registry():
                dpg.add_static_texture(w, h, data, tag="logo_tex")
            dpg.add_spacer(height=6)
            dpg.add_image("logo_tex", width=200, height=200, pos=[140, 40])
            dpg.add_spacer(height=206)
        except Exception:
            pass
        dpg.add_text("LEMPO", color=[255, 122, 0, 255])
        dpg.add_text("PARTICLE EDITOR", color=[0, 200, 83, 255])
        dpg.add_text("ParticleFX — Choose your editor mode",
                     color=list(MUTED) + [255])
        dpg.add_separator()
        dpg.add_spacer(height=4)
        with dpg.group(horizontal=True):
            for m in MODES[:2]:
                dpg.add_button(label=m["label"], width=CHOOSER_BTN_W,
                               height=CHOOSER_BTN_H,
                               callback=lambda *a, _id=m["id"]: choose(_id))
        with dpg.group(horizontal=True):
            for m in MODES[2:4]:
                dpg.add_button(label=m["label"], width=CHOOSER_BTN_W,
                               height=CHOOSER_BTN_H,
                               callback=lambda *a, _id=m["id"]: choose(_id))
        dpg.add_spacer(height=6)
        dpg.add_text("press 2 / 3 / 4 / 5", color=list(MUTED) + [255])


def _dialog_cancelled(sender=None, app_data=None, *r):
    """Fires only when a file dialog is dismissed via Cancel.

    Lets empty main-callback fires be told apart from real cancellations
    in the debug log (a Cancel must never look like a failed OK).
    """
    try:
        PS.debug_log("DLG-CANCEL", str(sender))
    except Exception:
        pass


def build_dialogs():
    with dpg.file_dialog(tag="dlg_open", show=False, width=600, height=400,
                         callback=open_chosen,
                         cancel_callback=_dialog_cancelled):
        dpg.add_file_extension(".json")
    with dpg.file_dialog(tag="dlg_save", show=False, width=600, height=400,
                         callback=save_chosen,
                         cancel_callback=_dialog_cancelled):
        dpg.add_file_extension(".json")
    with dpg.window(tag="msg_win", label="Message", modal=True, show=False,
                    width=420, height=160, pos=[430, 320]):
        dpg.add_text("", tag="msg_text", wrap=380)
        dpg.add_button(label="OK", width=80,
                       callback=lambda *a: dpg.configure_item("msg_win",
                                                           show=False))


def _trail_wheel_route(sender=None, app_data=None, *r):
    """Wheel over the curve plot zooms Y; elsewhere it orbits/zooms."""
    try:
        if HAS_TRAIL_WIDGETS and dpg.is_item_hovered("trail_wcurve_dl"):
            ed = TRAIL_EDITORS.get("trail_wcurve_dl")
            if ed is not None:
                ed.on_wheel(sender, app_data)
                return
    except Exception:
        pass
    try:
        APP._wheel += float(app_data)
    except Exception:
        pass


def _trail_editors_drag():
    try:
        for ed in TRAIL_EDITORS.values():
            if getattr(ed, "_drag", False):
                ed.on_drag()
    except Exception:
        pass


def _trail_editors_release_poll():
    """DPG has no release handler: poll the button once per frame."""
    try:
        if not any(getattr(ed, "_drag", False)
                   for ed in TRAIL_EDITORS.values()):
            return
        down = True
        try:
            down = bool(dpg.is_mouse_button_down(dpg.mvMouseButton_Left))
        except Exception:
            pass
        if not down:
            for ed in TRAIL_EDITORS.values():
                if getattr(ed, "_drag", False):
                    ed.on_release()
    except Exception:
        pass


def build_ui():
    with dpg.window(tag="primary"):
        build_topbar()
        dpg.add_separator()
        with dpg.group(horizontal=True):
            with dpg.child_window(tag="side_child", width=APP.side_w,
                                  height=-1):
                build_sidebar()
            build_viewport()
    dpg.set_primary_window("primary", True)
    build_chooser()
    build_dialogs()
    with dpg.handler_registry():
        dpg.add_mouse_wheel_handler(
            callback=_trail_wheel_route)
        dpg.add_mouse_double_click_handler(
            button=dpg.mvMouseButton_Left,
            callback=lambda *a: setattr(APP, "_dblclick", True))
        dpg.add_mouse_drag_handler(
            button=dpg.mvMouseButton_Left,
            callback=lambda *a: (trail_drag_tick(),
                                 _trail_editors_drag()))
        for key, name in ((dpg.mvKey_Z, "z"), (dpg.mvKey_Y, "y"),
                          (dpg.mvKey_S, "s"), (dpg.mvKey_2, "2"),
                          (dpg.mvKey_3, "3"), (dpg.mvKey_4, "4"),
                          (dpg.mvKey_5, "5"), (dpg.mvKey_Escape, "esc")):
            dpg.add_key_press_handler(
                key=key,
                callback=lambda *a, u=name: APP._keys.append(u))
        for _nk, _nm in (("Numpad2", "2"), ("Numpad3", "3"),
                         ("Numpad4", "4"), ("Numpad5", "5")):
            _kc = getattr(dpg, "mvKey_" + _nk, None)
            if _kc is not None:
                dpg.add_key_press_handler(
                    key=_kc,
                    callback=lambda *a, u=_nm: APP._keys.append(u))
    APP._keys = []
    bind_accent_buttons()


# ================= actions =================



@_safe_action
def choose(mode_id):
    m = MODE_BY_ID.get(mode_id, MODE_BY_ID["2d"])
    ptype, trail = m["ptype"], m["trail"]
    PS.debug_log("CHOOSE", m["id"])
    dpg.configure_item("chooser_win", show=False)
    APP._editor_open = True
    APP.trail = trail
    sync_web_viewport_trail_mode()
    APP.editor_mode = m["id"]
    if trail:
        ensure_trails_for_mode()
    set_type(ptype, commit=False)
    APP.mark_dirty()
    APP.history_commit()
    if trail:
        APP.set_status("Trails & Ribbons mode (" + ptype.upper() + ")",
                       MUTED)


def ensure_trails_for_mode():
    """Entering a Trails mode with trails disabled shows plain particles.

    Flip the block on (keeping every user value) so ribbons appear
    immediately; the sidebar checkbox stays the single source of truth.
    """
    try:
        em = APP.em if isinstance(APP.em, dict) else {}
        t = em.get("trails")
        if not isinstance(t, dict):
            t = PS.default_trails()
            em["trails"] = t
            APP.em = em
        if not PS.trails_active(t):
            t["enabled"] = True
            if int(t.get("maxPoints", 0) or 0) < 2:
                t["maxPoints"] = 32
        APP.sync_emitter_form()
    except Exception:
        pass


@_safe_action
def add_state():
    s = cur_state()
    APP.states.append(PS.default_state("intermediate", len(APP.states)))
    APP.sel_state = len(APP.states) - 1
    APP.sync_state_form()
    refresh_chips()
    APP.mark_dirty()
    APP.history_commit()


@_safe_action
def del_state():
    if len(APP.states) <= 2:
        show_msg("Notice", "birth + death required")
        return
    APP.states.pop(APP.sel_state)
    APP.sel_state = 0
    APP.sync_state_form()
    refresh_chips()
    APP.mark_dirty()
    APP.history_commit()


@_safe_action
def save_state():
    APP.sync_state_form()
    refresh_chips()
    APP.mark_dirty()
    APP.history_commit()


@_safe_action
def apply_template(name):
    tpl = PS.TEMPLATES[name]
    patch = tpl[APP.ptype]
    em = PS.default_emitter(APP.ptype)
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(em.get(k), dict):
            em[k].update(v)
        else:
            em[k] = v
    APP.em = em
    states_key = "states2d" if APP.ptype == "2d" else "states3d"
    if tpl.get(states_key):
        APP.states = copy.deepcopy(tpl[states_key])
        APP.sel_state = 0
    APP.sync_all()
    APP.mark_dirty()
    APP.history_commit()


@_safe_action
def do_new():
    APP.filepath = None
    APP.filename = "Default"
    APP.em = PS.default_emitter(APP.ptype)
    APP.states = [PS.default_state("birth", 0), PS.default_state("death", 1)]
    APP.sel_state = 0
    APP.sync_all()
    APP.mark_dirty()
    APP.history_commit()


def _apply_loaded_effect(eff, path):
    try:
        eff, _warns = PS.migrate_effect(eff)
    except ValueError as e:
        show_msg("Error", str(e))
        return
    APP.filepath = path
    APP.filename = os.path.splitext(os.path.basename(path))[0]
    APP.ptype = eff.get("type", "2d")
    if APP.ptype not in ("2d", "3d"):
        APP.ptype = "2d"
    APP.trail = PS.trails_active((eff.get("emitter") or {}).get("trails"))
    sync_web_viewport_trail_mode()
    if APP.trail:
        APP.editor_mode = "trail3d" if APP.ptype == "3d" else "trail2d"
    set_type(APP.ptype, commit=False)
    APP.states = eff.get("states", APP.states)
    APP.sel_state = 0
    APP.em = eff.get("emitter", PS.default_emitter("2d"))
    if getattr(APP, "trail", False) and not PS.trails_active(
            (APP.em or {}).get("trails")):
        ensure_trails_for_mode()
    APP.sync_all()
    APP.mark_dirty()
    APP.history_commit()
    if _warns:
        APP.set_status("Migrated: " + " | ".join(_warns)[:200], WARN)


@_safe_action
def load_trail_preset(name):
    """Load a bundled trail preset file (presets/ beside the app root)."""
    p = os.path.join(PS.app_base_dir(), "presets", name + ".json")
    with open(p, encoding="utf-8") as f:
        eff = json.load(f)
    _apply_loaded_effect(eff, p)


def dialog_pick(app_data):
    """Extract a picked file path from a DPG file-dialog payload.

    Key names vary across DPG versions and selections may arrive as a
    dict or a list, so accept every known shape. Returns "" when nothing
    usable was delivered (e.g. the dialog was cancelled).
    """
    try:
        if not isinstance(app_data, dict):
            return ""
        sels = app_data.get("selections") or {}
        if isinstance(sels, dict):
            for v in sels.values():
                if v:
                    return str(v)
        elif isinstance(sels, (list, tuple)):
            for v in sels:
                if v:
                    return str(v)
        for k in ("file_path_name", "file_path", "path", "file"):
            v = app_data.get(k)
            if v:
                return str(v)
        fn = app_data.get("file_name") or app_data.get("filename")
        cp = app_data.get("current_path") or app_data.get("current_dir")
        if fn and cp:
            return os.path.join(str(cp), str(fn))
        return ""
    except Exception:
        return ""


def do_open():
    p, err = _native_effect_path("open")
    if err:
        show_msg("Error", err)
        return
    if not p:
        return  # user cancelled the OS picker
    try:
        _load_path(p)
    except Exception as e:
        show_msg("Error", str(e))


def _load_path(p):
    """Open + migrate + apply an effect file. Raises on failure."""
    with open(p, encoding="utf-8") as f:
        eff = json.load(f)
    _apply_loaded_effect(eff, p)


@_safe_action
def open_chosen(sender=None, app_data=None, *r):
    try:
        PS.debug_log("DLG-OPEN",
                     str(sorted((app_data or {}).keys()))[:200])
        p = dialog_pick(app_data)
        if not p:
            return
        _load_path(p)
    except Exception as e:
        show_msg("Error", str(e))


def gather():
    APP.filename = (dpg.get_value("filename_input") or "").strip() or "Default"
    eff = APP.current_effect()
    errs = PS.validate_effect(eff)
    APP.set_status("OK — ready" if not errs else " | ".join(errs),
                   OK if not errs else WARN)
    return eff


@_safe_action
def do_save():
    if not APP.filepath:
        do_save_as()
        return
    eff = gather()
    try:
        with open(APP.filepath, "w", encoding="utf-8") as f:
            json.dump(eff, f, indent=2, ensure_ascii=False)
        APP.set_status("Saved", OK)
    except OSError as e:
        show_msg("Error", str(e))


@_safe_action
def do_save_as():
    p, err = _native_effect_path("save")
    if err:
        show_msg("Error", err)
        return
    if not p:
        return  # user cancelled the OS picker
    try:
        p = _write_path(p)
    except Exception as e:
        show_msg("Error", str(e))
        return
    show_msg("Done", f"Exported:\n{p}\n\nAdd it in GDevelop as a JSON "
                     "resource into ParticleJSON.")


def _write_path(p):
    """Validate + write the effect JSON. Raises on failure. Shared by the
    OS picker and the legacy DPG dialog fallback."""
    if not p.lower().endswith(".json"):
        p += ".json"
    eff = gather()
    with open(p, "w", encoding="utf-8") as f:
        json.dump(eff, f, indent=2, ensure_ascii=False)
    APP.filepath = p
    return p


@_safe_action
def save_chosen(sender=None, app_data=None, *r):
    try:
        PS.debug_log("DLG-SAVE",
                     str(sorted((app_data or {}).keys()))[:200])
        p = dialog_pick(app_data)
        if not p:
            return
        p = _write_path(p)
        show_msg("Done", f"Exported:\n{p}\n\nAdd it in GDevelop as a JSON "
                         "resource into ParticleJSON.")
    except Exception as e:
        show_msg("Error", str(e))


@_safe_action
def pick_material_texture():
    path, err = _native_pick("image")
    if err:
        show_msg("Error", err)
        return
    if not path:
        return
    em_set(("material", "texture"), path)
    _set("em_tex", path)
    APP.mark_dirty()


@_safe_action
def pick_trail_texture(key="texture"):
    path, err = _native_pick("image")
    if err:
        show_msg("Error", err)
        return
    if not path:
        return
    em_set(("trails", key), path)
    try:
        dpg.set_value(trail_tag(key), path)
    except Exception:
        pass
    APP.mark_dirty()
    rebake_trails_lut()


@_safe_action
def upload_custom_model():
    kind = "model" if APP.ptype == "3d" else "image"
    path, err = _native_pick(kind)
    if err:
        show_msg("Error", err)
        return
    if not path:
        return  # user cancelled the OS picker
    _custom_chosen(path, kind)


def _native_pick(kind):
    """OS-native file picker (tkinter): returns (path, error).
    Synchronous plain path string — no DPG payload quirks. ("", "") means
    the user cancelled; ("", message) means the picker itself failed.
    """
    try:
        import tkinter as tk
        from tkinter import filedialog
        if kind == "model":
            title = "Pick 3D model"
            fts = [("3D models", "*.glb *.gltf *.obj"), ("All files", "*.*")]
        else:
            title = "Pick image"
            fts = [("Images", "*.png *.jpg *.jpeg *.gif *.bmp *.svg"),
                   ("All files", "*.*")]
        root = tk.Tk()
        try:
            root.withdraw()
            try:
                root.attributes("-topmost", True)
            except Exception:
                pass
            path = filedialog.askopenfilename(title=title, filetypes=fts)
        finally:
            try:
                root.destroy()
            except Exception:
                pass
        return (path or "", "")
    except Exception as e:
        PS.debug_log("NATIVE-DLG-EXC", str(e)[:200])
        return ("", f"Could not open file picker:\n{e}")


def _native_effect_path(mode):
    """OS-native open/save dialog for effect JSON files.

    The Dear PyGui file dialog delivers empty payloads on this setup
    (see DLG-SAVE [] in the debug log), so Save/Export/Open bypass it
    exactly like model/image picking already does. Returns (path, error);
    ("", "") means the user cancelled.
    """
    try:
        import tkinter as tk
        from tkinter import filedialog
        start = os.path.dirname(APP.filepath) \
            if getattr(APP, "filepath", None) else os.getcwd()
        root = tk.Tk()
        try:
            root.withdraw()
            try:
                root.attributes("-topmost", True)
            except Exception:
                pass
            if mode == "save":
                initial = (getattr(APP, "filename", "") or "Default").strip() \
                    or "Default"
                path = filedialog.asksaveasfilename(
                    title="Export effect JSON",
                    defaultextension=".json",
                    filetypes=[("JSON", "*.json"), ("All files", "*.*")],
                    initialdir=start, initialfile=f"{initial}.json")
            else:
                path = filedialog.askopenfilename(
                    title="Open effect JSON",
                    filetypes=[("JSON", "*.json"), ("All files", "*.*")],
                    initialdir=start)
        finally:
            try:
                root.destroy()
            except Exception:
                pass
        return (path or "", "")
    except Exception as e:
        PS.debug_log("NATIVE-EFFECT-EXC", str(e)[:200])
        return ("", f"Could not open file picker:\n{e}")


def _validate_custom_node(s):
    """Fall back to whole file when the picked node holds no mesh.

    Bone-only nodes (robot Head/foot.R) resolve to zero triangles, which
    renders as the placeholder forever. Returns True when the selection
    is usable; otherwise clears the node (+stale ref) and warns.
    """
    try:
        cm = s.get("customModel") or {}
        node = str(cm.get("node") or "")
        if not node:
            return True
        path = cm.get("path") or ""
        if not path or not os.path.isfile(path):
            path = _find_model_file(cm.get("file") or "")
        if not path:
            return True
        tris, _, _ = mesh_cache.load_mesh(path, node)
        if tris:
            return True
        cm["node"] = ""
        fname = cm.get("file") or ""
        stem = os.path.splitext(fname)[0] if fname else ""
        if stem and (s.get("modelRefs") or [""])[0] not in ("", stem):
            s["modelRefs"] = [stem]
        rebuild_node_combo(list(cm.get("nodes") or []), keep="")
        refresh_custom_row()
        APP.set_status(f"Node '{node}' has no mesh — whole file shown",
                       WARN)
        APP.mark_dirty()
        return False
    except Exception:
        return True


def _custom_chosen(path, kind):
    if not path:
        return
    fname = os.path.basename(path)
    nodes = PS.model_nodes_from_file(path) if kind == "model" else []
    s = cur_state()
    if s is None:
        return
    node = dpg.get_value("st_node") if kind == "model" else ""
    if node == "(whole file)":
        node = ""
    s["customModel"] = {"file": fname, "path": path, "node": node,
                        "kind": kind, "nodes": list(nodes)}
    if fname:
        ref = node or os.path.splitext(fname)[0]
        if kind == "model":
            s["modelRefs"] = [ref]
        else:
            s["customShapeRefs"] = [fname]
    APP.sync_state_form()
    APP.mark_dirty()
    APP.history_commit()
    extra = f" ({len(nodes)} nodes)" if kind == "model" else ""
    APP.set_status(f"Model loaded: {fname}{extra}", OK)
    if kind == "model":
        _validate_custom_node(s)  # stale/bone node -> whole file + warning


@_safe_action
def clear_custom_model():
    s = cur_state()
    if s is None:
        return
    s.pop("customModel", None)
    s.pop("modelRefs", None)
    APP.sync_state_form()
    APP.mark_dirty()
    APP.history_commit()


# ================= fast browser preview (reuses PS server) =================
_preview_server = None
_preview_port = 0


@_safe_action
def open_fast_preview():
    global _preview_server, _preview_port
    eff = gather()
    blobs = PS.model_blobs_for_states(APP.states)
    if blobs:
        eff["modelsData"] = blobs
    base = PS.app_base_dir()
    pv_dir = os.path.join(base, "preview")
    try:
        os.makedirs(pv_dir, exist_ok=True)
        with open(os.path.join(pv_dir, "last_effect.json"), "w",
                  encoding="utf-8") as f:
            json.dump(eff, f, ensure_ascii=False)
    except OSError as e:
        show_msg("Error", f"Cannot write preview file:\n{e}")
        return
    if _preview_server is None:
        handler = partial(PS._QuietHTTPHandler, directory=base)
        try:
            srv = PS._PreviewHTTPServer(("127.0.0.1", 0), handler)
        except OSError as e:
            show_msg("Error", f"Cannot start preview server: {e}")
            return
        _preview_port = srv.server_address[1]
        _preview_server = srv
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{_preview_port}/preview/preview.html"
    try:
        with open(os.path.join(pv_dir, "preview.html"), encoding="utf-8") as f:
            tpl = f.read()
        with open(os.path.join(pv_dir, "live_bundle.js"), encoding="utf-8") as f:
            bundle = f.read()
        boot = json.dumps(eff, ensure_ascii=False).replace("</", "<\\/")
        page = tpl.replace('<script type="module" src="./main.js"></script>',
                           "<script type=\"module\">\n" + bundle +
                           "\n</script>", 1)
        page = page.replace('<script id="boot-effect" type="application/json">'
                            "</script>",
                            '<script id="boot-effect" type="application/json">'
                            + boot + "</script>", 1)
        if page == tpl or "__previewBooted" not in page:
            raise ValueError("template markers missing")
        with open(os.path.join(pv_dir, "live_effect.html"), "w",
                  encoding="utf-8") as f:
            f.write(page)
        url = f"http://127.0.0.1:{_preview_port}/preview/live_effect.html"
    except Exception:
        pass
    try:
        import urllib.request as _url
        opener = _url.build_opener(_url.ProxyHandler({}))
        with opener.open(url, timeout=5) as _r:
            if getattr(_r, "status", 200) != 200:
                raise OSError(f"HTTP {getattr(_r, 'status', '?')}")
    except Exception as e:
        show_msg("Error", f"Preview server not responding:\n{e}")
        return
    APP._live_push_on = True
    webbrowser.open(url)


# ================= mouse + frame loop =================
def handle_keys():
    keys = list(APP._keys)
    APP._keys.clear()
    ctrl = _ctrl_down()
    for k in keys:
        if k == "z" and ctrl:
            APP.undo() if not _shift_down() else APP.redo()
        elif k == "y" and ctrl:
            APP.redo()
        elif k == "s" and ctrl:
            do_save()
        elif k in ("2", "3", "4", "5") and dpg.is_item_shown("chooser_win"):
            choose(MODE_BY_KEY[k]["id"])
        elif k == "esc" and HAS_TPL_UI:
            TTU.close_popup()




def frame():
    try:
        _drain_viewport_events()
        handle_keys()
        _trail_editors_release_poll()
        now = time.time()
        try:
            edit_button_down = dpg.is_mouse_button_down(dpg.mvMouseButton_Left)
        except Exception:
            edit_button_down = False
        if getattr(APP, "_need_commit", False) and not edit_button_down \
                and now - APP._last_edit > 0.12 and not APP._restoring:
            APP._need_commit = False
            APP.history_commit()
        flush_web_viewport_patches(now=now)
        auto = os.environ.get("LEMPO_AUTO")
        if auto in MODE_BY_ID and dpg.is_item_shown("chooser_win"):
            choose(auto)
    except Exception:
        PS.debug_log("IMG-FRAME-EXC",
                     traceback.format_exc().replace("\n", " | ")[:1000])


def main():
    PS.debug_log("boot-imgui", BUILD_ID)
    dpg.create_context()
    dpg.create_viewport(title=f"Lempo Particle Editor v{APP_VERSION} [{BUILD_ID}]",
                        width=1280, height=800)
    _pos = os.environ.get("LEMPO_WINPOS", "")
    try:
        _x, _y = (int(v) for v in _pos.split(","))
        dpg.set_viewport_pos([_x, _y])
    except Exception:
        pass
    try:
        ico = os.path.join(PS.app_base_dir(), "assets", "lempo.ico")
        if os.path.isfile(ico):
            dpg.set_viewport_small_icon(ico)
            dpg.set_viewport_large_icon(ico)
    except Exception:
        pass
    apply_theme()
    load_fonts()
    trail_ui_state(load=True)
    init_tpl_ctx()
    if HAS_TPL_UI:
        _n_tpl, _ms_tpl = TTU.startup()
        PS.debug_log("TPL-STARTUP", "templates=%d" % _n_tpl,
                     "%.1fms" % _ms_tpl)
    build_ui()
    APP.sync_all()
    APP.history_commit()
    dpg.setup_dearpygui()
    dpg.show_viewport()
    APP._t_start = time.time()
    start_web_viewport()
    smoke = 0
    if "--smoke" in sys.argv:
        try:
            smoke = int(sys.argv[sys.argv.index("--smoke") + 1])
        except (ValueError, IndexError):
            smoke = 60
    n = 0
    try:
        while dpg.is_dearpygui_running():
            frame()
            dpg.render_dearpygui_frame()
            n += 1
            if smoke and n >= smoke and APP._viewport_ready:
                print(f"SMOKE-OK frames={n} viewport=ready")
                break
    finally:
        stop_web_viewport()
        dpg.destroy_context()


if __name__ == "__main__":
    if "--viewport-host" in sys.argv:
        from viewport_host import run_viewport_host
        raise SystemExit(run_viewport_host())
    main()

