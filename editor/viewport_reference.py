"""Python viewport reference engine kept for parity and behavior tests.

The Dear PyGui application delegates live simulation to the web viewport;
this module is only a development reference for Python-side comparisons.
"""
import copy
import math
import random
import time

import particle_studio as PS

class SimEngine:
    """Particle sim ported from StudioApp (no Tkinter): pure-Python tracks
    morph + optional C++ core. Particle layout identical to the Tk edition:
    [x,y,vx,vy,age,c0,c1,s0,s1,life,z,vz,shape,tracks,dx,dy,dz,gx,gy,gz,
     sizeRatio,speedRatio]."""

    TK_MAX_DOTS = 800

    def __init__(self):
        self.parts = []
        self.accum = 0.0
        self.bursted = False
        self.last_t = time.time()
        self._cpp_eng = None
        self._cpp_key = None
        self._cpp_out = None
        self._last_sim_mode = None
        self._rand = random.Random()
        self._seed = 0
        self.trail_hist = {}
        self.emitter_trail = []
        self._trail_t = 0.0

    def seed_sim(self, seed):
        """Deterministic seed (0 = legacy unseeded behavior).

        Nonzero seeds make every spawn draw from a fresh private stream, so
        reloading the same effect replays identically in this renderer.
        """
        self._seed = int(seed or 0)
        if self._seed:
            self._rand.seed(self._seed)
        else:
            self._rand.seed()

    def reset(self):
        self.parts = []
        self.accum = 0.0
        self.bursted = False
        self.last_t = time.time()
        if self._cpp_eng is not None:
            try:
                self._cpp_eng.reset()
            except Exception:
                pass
        self._cpp_key = None
        self._cpp_out = None
        self._last_sim_mode = None
        self.trail_hist = {}
        self.emitter_trail = []
        self._trail_t = 0.0

    # ---- trails history (Python reference; ring-capped per source) ----
    TRAIL_JUMP = 150.0  # teleport cut: C++ index reuse looks like a jump

    @staticmethod
    def _trail_cfg(em):
        t = (em.get("trails") or {}) if isinstance(em, dict) else {}
        if not PS.trails_active(t):
            return None
        return t

    def _trail_push(self, key, x, y, z, now, cfg):
        """Push a trail point: Godot-style distance mode or legacy time.

        distance: fixed section count (maxPoints) spaced sectionLength
        apart in world units — constant trail length at any speed, no
        time expiry (the trail dies with its particle). sectionLength 0
        pushes every update (Trail2D-tick style FIFO).
        time: legacy lifetime/minTime gates (old files unchanged).
        """
        try:
            maxp = max(2, int(cfg.get("maxPoints", 32) or 32))
            life = max(0.05, float(cfg.get("lifetime", 1.0) or 0))
            md = max(0.0, float(cfg.get("minDist", 4.0) or 0))
            mt = max(0.0, float(cfg.get("minTime", 0.016) or 0))
            jit = max(0.0, min(1.0, float(cfg.get("lifetimeJitter",
                                                 0.0) or 0.0)))
            dist = str(cfg.get("emitMode", "time")) == "distance"
            seclen = max(0.0, float(cfg.get("sectionLength", 8.0) or 0.0))
        except (ValueError, TypeError):
            return
        if jit > 0.0 and key != "emitter":
            # deterministic per-trail scatter in [1-jit, 1] (0 = off)
            frac = (sum(map(ord, str(key))) % 1000) / 1000.0
            life = max(0.05, life * (1.0 - jit * frac))
        hist = self.trail_hist.get(key)
        if hist is None:
            hist = self.trail_hist[key] = []
        if dist and seclen > 0.0:
            # Godot sections: walk the anchor forward in exact seclen
            # steps (interpolated), so spacing never depends on speed or
            # frame rate. Bounded: at most 2*maxp pushes per update.
            if not hist:
                hist.append((x, y, z, now))
                return
            ax, ay, az, _lt = hist[-1]
            dx, dy, dz = x - ax, y - ay, z - az
            d2 = dx * dx + dy * dy + dz * dz
            if d2 > self.TRAIL_JUMP * self.TRAIL_JUMP:
                hist.clear()
                hist.append((x, y, z, now))
                return
            d = math.sqrt(d2)
            if d <= 0.0:
                return
            ux, uy, uz = dx / d, dy / d, dz / d
            n = min(int(d // seclen), maxp * 2)
            for _i in range(n):
                ax += ux * seclen
                ay += uy * seclen
                az += uz * seclen
                hist.append((ax, ay, az, now))
                while len(hist) > maxp:
                    hist.pop(0)
            return
        if hist:
            lx, ly, lz, lt = hist[-1]
            dx, dy, dz = x - lx, y - ly, z - lz
            d2 = dx * dx + dy * dy + dz * dz
            if d2 > self.TRAIL_JUMP * self.TRAIL_JUMP:
                hist.clear()
            elif dist:
                # sectionLength 0: every update (Trail2D-tick FIFO)
                pass
            else:
                if mt > 0.0 and (now - lt) < mt:
                    return
                if md > 0.0 and d2 < md * md:
                    return
        hist.append((x, y, z, now))
        while len(hist) > maxp:
            hist.pop(0)
        if not dist:
            while len(hist) > 1 and (now - hist[0][3]) > life:
                hist.pop(0)

    def update_trails(self, em, items, ex, ey, ez, dt):
        """Shared trail update for both sim paths.

        items: [(key, x, y, z)] in one consistent space (sim/screen for
        2D, world for 3D). Python path keys by id(p), C++ path by index.
        """
        tcfg = self._trail_cfg(em)
        if tcfg is None:
            if self.trail_hist:
                self.trail_hist = {}
            return
        self._trail_t += dt
        now = self._trail_t
        if str(tcfg.get("source", "particles")) == "emitter":
            self._trail_push("emitter", ex, ey, ez, now, tcfg)
            self.trail_hist = {"emitter": self.trail_hist.get("emitter", [])}
            return
        alive = set()
        for key, x, y, z in items:
            alive.add(key)
            self._trail_push(key, x, y, z, now, tcfg)
        for k in list(self.trail_hist.keys()):
            if k != "emitter" and k not in alive:
                del self.trail_hist[k]

    # ---- keyframe tracks (identical semantics to particle_studio) ----
    @staticmethod
    def _ease_fn(t, name):
        t = max(0.0, min(1.0, t))
        if name == "ease-in":
            return t * t
        if name == "ease-out":
            return t * (2 - t)
        if name == "ease-in-out":
            return 2 * t * t if t < 0.5 else -1 + (4 - 2 * t) * t
        return t

    @staticmethod
    def _build_tracks(states, ptype):
        tracks = []
        prev_shape = None
        ok_shapes = PS.SHAPES_3D if ptype == "3d" else PS.SHAPES_2D
        fallback = "sphere" if ptype == "3d" else "circle"
        for s in states:
            ap = s.get("appearance", {})
            mv = s.get("movement", {})
            shp = str(s.get("shape", "") or "").lower() or prev_shape
            shp = shp if shp in ok_shapes else fallback
            prev_shape = shp or fallback
            tracks.append({
                "dur": max(1e-6, float(s.get("duration", 0.5) or 0.5)),
                "shape": prev_shape,
                "size": float(ap.get("size", 8) or 0),
                "sizeMax": float(ap.get("sizeMax", ap.get("size", 8)) or 0),
                "color": ap.get("color", "#ffffff") or "#ffffff",
                "opacity": float(ap.get("opacity", 255)
                                 if ap.get("opacity") is not None else 255),
                "minSpd": float(mv.get("minSpeed", 0) or 0),
                "maxSpd": float(mv.get("maxSpeed", mv.get("minSpeed", 0)) or 0),
                "easing": s.get("easing", "linear") or "linear",
            })
        return tracks

    @classmethod
    def _locate(cls, tracks, age):
        segs = max(1, len(tracks) - 1)
        total = sum(tracks[k]["dur"] for k in range(segs))
        t = max(0.0, min(age, total)) if total > 0 else 0.0
        acc = 0.0
        for k in range(segs):
            d = tracks[k]["dur"]
            if t < acc + d or k == segs - 1:
                raw = 0.0 if d <= 0 else max(0.0, min(1.0, (t - acc) / d))
                return k, cls._ease_fn(raw, tracks[k]["easing"]), raw
            acc += d
        return segs - 1, 1.0, 1.0

    # Shape cross-fade window around the mid-segment flip point. Inside
    # (0.25, 0.75) of raw segment time the next keyframe's shape fades in
    # while the current one fades out (mirrors the C++ core, which reports
    # the same window per particle as (bseg, bt)).
    BLEND_LO = 0.25
    BLEND_HI = 0.75

    @staticmethod
    def blend_window(tracks, age):
        """(seg, t) morph companion, or (-1, 0.0) outside the window."""
        if len(tracks) < 2:
            return -1, 0.0
        k, _e, raw = SimEngine._locate(tracks, age)
        if SimEngine.BLEND_LO < raw < SimEngine.BLEND_HI:
            return k, ((raw - SimEngine.BLEND_LO)
                       / (SimEngine.BLEND_HI - SimEngine.BLEND_LO))
        return -1, 0.0

    @staticmethod
    def _lerp_color(c0, c1, t):
        a, b = hex_to_rgb(c0), hex_to_rgb(c1)
        return "#%02x%02x%02x" % (round(a[0] + (b[0] - a[0]) * t),
                                  round(a[1] + (b[1] - a[1]) * t),
                                  round(a[2] + (b[2] - a[2]) * t))

    @classmethod
    def sample_tracks(cls, tracks, age, sizeRatio, speedRatio):
        k, e, raw = cls._locate(tracks, age)
        a, b = tracks[k], tracks[min(k + 1, len(tracks) - 1)]
        smin = a["size"] + (b["size"] - a["size"]) * e
        smax = a["sizeMax"] + (b["sizeMax"] - a["sizeMax"]) * e
        mn = a["minSpd"] + (b["minSpd"] - a["minSpd"]) * e
        mx = a["maxSpd"] + (b["maxSpd"] - a["maxSpd"]) * e
        return {
            "size": smin + (smax - smin) * sizeRatio,
            "color": cls._lerp_color(a["color"], b["color"], e),
            "opacity": a["opacity"] + (b["opacity"] - a["opacity"]) * e,
            "speed": mn + (mx - mn) * speedRatio,
            "shape": b["shape"] if raw >= 0.5 else a["shape"],
        }

    @staticmethod
    def _cone_dir3(rand, bx, by, bz, spread_deg):
        n = math.sqrt(bx * bx + by * by + bz * bz) or 1.0
        bx, by, bz = bx / n, by / n, bz / n
        ux, uy, uz = (0.0, 1.0, 0.0) if abs(by) < 0.95 else (1.0, 0.0, 0.0)
        cx1, cy1, cz1 = (by * uz - bz * uy, bz * ux - bx * uz, bx * uy - by * ux)
        n1 = math.sqrt(cx1 * cx1 + cy1 * cy1 + cz1 * cz1) or 1.0
        ux, uy, uz = cx1 / n1, cy1 / n1, cz1 / n1
        vx, vy, vz = by * uz - bz * uy, bz * ux - bx * uz, bx * uy - by * ux
        a = rand.random() * math.pi * 2
        r = math.tan(math.radians(spread_deg / 2)) * math.sqrt(rand.random())
        dx = bx + (ux * math.cos(a) + vx * math.sin(a)) * r
        dy = by + (uy * math.cos(a) + vy * math.sin(a)) * r
        dz = bz + (uz * math.cos(a) + vz * math.sin(a)) * r
        n2 = math.sqrt(dx * dx + dy * dy + dz * dz) or 1.0
        return (dx / n2, dy / n2, dz / n2)

    def spawn(self, em, ptype, cx, cy, emitter_pos, tracks):
        cone = em.get("propagationCone", {})
        zone = em.get("emissionZone", {})
        is3d = "directionZ" in cone
        spread = cone.get("spread", 90)
        jitter = 0.9 + self._rand.random() * 0.2
        for tr in tracks:
            tr["dur"] *= jitter
        life = max(0.1, sum(tr["dur"] for tr in tracks[:-1]))
        sizeRatio, speedRatio = self._rand.random(), self._rand.random()
        head = self.sample_tracks(tracks, 0.0, sizeRatio, speedRatio)
        spd0 = head["speed"]
        if is3d:
            zshape = str(zone.get("shape", "sphere"))
            rot3 = math.radians(zone.get("rotationZ", zone.get("rotation", 0)) or 0)
            cr3, sr3 = math.cos(rot3), math.sin(rot3)
            if zshape == "sphere":
                th = self._rand.random() * math.pi * 2
                ph = math.acos(2 * self._rand.random() - 1)
                rr = (zone.get("radius", 10) or 10) * (self._rand.random() ** (1 / 3))
                sx = rr * math.sin(ph) * math.cos(th)
                sy = rr * math.cos(ph)
                sz = rr * math.sin(ph) * math.sin(th)
            elif zshape == "box":
                sx = (self._rand.random() - 0.5) * (zone.get("width", 100) or 100)
                sy = (self._rand.random() - 0.5) * (zone.get("height", 60) or 60)
                sz = (self._rand.random() - 0.5) * (zone.get("depth", 60) or 60)
                sx, sy = sx * cr3 - sy * sr3, sx * sr3 + sy * cr3
            elif zshape == "line":
                sx = (self._rand.random() - 0.5) * (zone.get("length", 100) or 100)
                sy, sz = 0.0, 0.0
                sx, sy = sx * cr3 - sy * sr3, sx * sr3 + sy * cr3
            else:
                sx, sy, sz = 0.0, 0.0, 0.0
            az = math.radians(cone.get("directionZ", 0))
            el = math.radians(cone.get("directionY", 0))
            base = (math.cos(el) * math.cos(az), math.sin(el),
                    math.cos(el) * math.sin(az))
            dx, dy, dz = self._cone_dir3(self._rand, base[0], base[1], base[2], spread)
            ex, ey, ez = emitter_pos
            if em.get("reverse"):
                dist = spd0 * life
                return [ex + sx + dx * dist, ey + sy + dy * dist,
                        -dx * spd0, -dy * spd0, 0.0, "", "", 0, 0, life,
                        ez + sz + dz * dist, -dz * spd0, head["shape"],
                        tracks, -dx, -dy, -dz, 0.0, 0.0, 0.0,
                        sizeRatio, speedRatio]
            return [ex + sx, ey + sy, dx * spd0, dy * spd0, 0.0, "", "", 0, 0,
                    life, ez + sz, dz * spd0, head["shape"],
                    tracks, dx, dy, dz, 0.0, 0.0, 0.0, sizeRatio, speedRatio]
        ang = math.radians(cone.get("direction", 0) +
                           self._rand.uniform(-spread / 2, spread / 2))
        zshape = str(zone.get("shape", "Circle")).lower()
        rot = math.radians(zone.get("rotation", 0) or 0)
        zmode = str(zone.get("mode", "Surface")).lower()
        lx, ly = 0.0, 0.0
        if zshape == "circle":
            rr = zone.get("radius", 50) or 50
            a = self._rand.random() * math.pi * 2
            if zmode == "edge":
                lx, ly = math.cos(a) * rr, math.sin(a) * rr
            else:
                r = math.sqrt(self._rand.random()) * rr
                lx, ly = math.cos(a) * r, math.sin(a) * r
        elif zshape == "rectangle":
            w, h = (zone.get("width", 100) or 100), (zone.get("height", 60) or 60)
            if zmode == "edge":
                per = 2 * (w + h)
                d = self._rand.random() * per
                if d < w:
                    lx, ly = d - w / 2, -h / 2
                elif d < w + h:
                    lx, ly = w / 2, (d - w) - h / 2
                elif d < 2 * w + h:
                    lx, ly = w / 2 - (d - w - h), h / 2
                else:
                    lx, ly = -w / 2, h / 2 - (d - 2 * w - h)
            else:
                lx, ly = (self._rand.random() - 0.5) * w, (self._rand.random() - 0.5) * h
        elif zshape == "line":
            lx = (self._rand.random() - 0.5) * (zone.get("length", 100) or 100)
        ox = lx * math.cos(rot) - ly * math.sin(rot)
        oy = lx * math.sin(rot) + ly * math.cos(rot)
        dx, dy = math.cos(ang), math.sin(ang)
        if em.get("reverse"):
            dist = spd0 * life
            return [cx + ox + dx * dist, cy + oy + dy * dist,
                    -dx * spd0, -dy * spd0, 0.0, "", "", 0, 0, life,
                    0.0, 0.0, head["shape"],
                    tracks, -dx, -dy, 0.0, 0.0, 0.0, 0.0,
                    sizeRatio, speedRatio]
        return [cx + ox, cy + oy, dx * spd0, dy * spd0, 0.0, "", "", 0, 0,
                life, 0.0, 0.0, head["shape"],
                tracks, dx, dy, 0.0, 0.0, 0.0, 0.0, sizeRatio, speedRatio]

    def step_py(self, em, ptype, cx, cy, emitter_pos, cam, tracks, dt, maxp):
        g = em.get("gravity", {})
        gx = g.get("y", 0) * dt * 0.4
        gy = g.get("x", 0) * dt * 0.4
        gz = g.get("z", 0) * dt * 0.4
        fld = em.get("fields")
        fld_on = PS.fields_active(fld)
        flat = (ptype != "3d")
        ex, ey, ez = emitter_pos
        col = (fld.get("collision") or {}) if isinstance(fld, dict) else {}
        try:
            planeY = col.get("planeY")
            planeY = float(planeY) if planeY is not None else None
        except (ValueError, TypeError):
            planeY = None
        bounce = float(col.get("bounce", 0.5) or 0.0)
        friction = float(col.get("friction", 0.1) or 0.0)
        plane_on = planeY is not None
        mode = em.get("mode", "Infinite")
        if mode != self._last_sim_mode:
            self._last_sim_mode = mode
            self.parts = []
            self.accum = 0.0
            self.bursted = False
        if mode == "Burst":
            if not self.bursted:
                for _ in range(min(maxp, 150)):
                    self.parts.append(
                        self.spawn(em, ptype, cx, cy, emitter_pos,
                                   copy.deepcopy(tracks)))
                self.bursted = True
        else:
            flow = float(em.get("flow", 40) or 40)
            self.accum += flow * dt
            while self.accum >= 1 and len(self.parts) < maxp:
                self.accum -= 1
                self.parts.append(
                    self.spawn(em, ptype, cx, cy, emitter_pos,
                               copy.deepcopy(tracks)))
        for p in self.parts:
            p[17] += gx
            p[18] += gy
            p[19] += gz
            if fld_on:
                ax, ay, az = PS.field_accel(p[0], p[1], p[10], p[4], fld,
                                            ex, ey, ez, flat)
                p[17] += ax * dt
                p[18] += ay * dt
                p[19] += az * dt
            smp = self.sample_tracks(p[13], p[4], p[20], p[21])
            p[2] = p[14] * smp["speed"] + p[17]
            p[3] = p[15] * smp["speed"] + p[18]
            p[11] = p[16] * smp["speed"] + p[19]
            p[0] += p[2] * dt
            p[1] += p[3] * dt
            p[10] += p[11] * dt
            p[4] += dt
            if plane_on and p[1] < planeY:
                # bounce via the gravity accumulator (velocities are rebuilt
                # from dir*speed each frame, so impulses must persist there)
                p[1] = planeY
                p[17] += p[2] * -friction
                p[18] += -p[3] * (1.0 + bounce)
                p[19] += p[11] * -friction
        if len(self.parts) > maxp or (self.parts and self.parts[0][4] >= self.parts[0][9]):
            self.parts = [p for p in self.parts if p[4] < p[9]][-maxp:]
        # 2D callers pass the WORLD emitter as (cx, cy); 3D uses emitter_pos
        eex, eey, eez = (cx, cy, 0.0) if flat else (ex, ey, ez)
        self.update_trails(em, [(id(p), p[0], p[1], p[10])
                                for p in self.parts], eex, eey, eez, dt)
        return len(self.parts)

    def step_cpp(self, eff, em, ptype, tracks, is3d, dt, scx, scy,
                 emitter_pos, cam, focal, cx, cy, gx, gy, gz, maxp, cache_key):
        """Advance the optional C++ core. Returns count or raises (caller
        falls back to pure-Python)."""
        if self._cpp_eng is None:
            self._cpp_eng = _CPP_MOD.Engine()
            self._cpp_eng.set_seed(random.randrange(1 << 30))
            self._cpp_key = None
        if cache_key != self._cpp_key:
            self._cpp_eng.configure(eff["emitter"], tracks, is3d)
            self._cpp_key = cache_key
        ex, ey, ez = emitter_pos
        out = self._cpp_eng.step(dt, scx, scy, ex, ey, ez, gx, gy, gz, maxp,
                                 cam["yaw"], cam["pitch"], cam["zoom"],
                                 cam["ox"], cam["oy"], focal, cx, cy)
        self._cpp_out = out
        try:
            n = len(out["x"])
            if is3d:
                items = [((0, i), out["wx"][i], out["wy"][i], out["z"][i])
                         for i in range(n)]
                self.update_trails(em, items, ex, ey, ez, dt)
            else:
                items = [((0, i), out["x"][i], out["y"][i], 0.0)
                         for i in range(n)]
                self.update_trails(em, items, scx, scy, 0.0, dt)
        except Exception:
            pass
        return len(out["x"])

