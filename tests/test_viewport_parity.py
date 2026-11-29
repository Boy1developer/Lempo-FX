"""Compare deterministic particle records across Python, C++, and the browser engine.

The controlled probe removes random inputs from the compared fields (point emitter,
zero cone spread, constant speed). It checks frame ordering and the shared record
subset available in all three APIs: position and shape; Python/TypeScript also expose age.
"""
import json
import math
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import bootstrap  # noqa: E402,F401
import particle_core as core  # noqa: E402
import particle_studio as PS  # noqa: E402
import studio_imgui as S
import viewport_reference as VR  # noqa: E402

DT = 1 / 60
STEPS = 60
states = [
    {"id": "birth", "role": "birth", "duration": 5, "shape": "circle", "easing": "linear",
     "appearance": {"size": 8, "sizeMax": 8, "color": "#ffffff", "opacity": 255},
     "movement": {"minSpeed": 30, "maxSpeed": 30}},
    {"id": "death", "role": "death", "duration": 5, "shape": "circle", "easing": "linear",
     "appearance": {"size": 8, "sizeMax": 8, "color": "#ffffff", "opacity": 255},
     "movement": {"minSpeed": 30, "maxSpeed": 30}},
]
emitter = PS.default_emitter("2d")
emitter.update({"flow": 60, "maxParticles": 300, "reservoir": 50, "mode": "Infinite", "seed": 12345,
                "gravity": {"x": 0, "y": 0, "z": 0},
                "emissionZone": {"shape": "Point", "radius": 0, "mode": "Surface"},
                "propagationCone": {"direction": 0, "spread": 0}})
effect = {"version": "1.2", "type": "2d", "emitter": emitter, "states": states}
tracks = VR.SimEngine._build_tracks(states, "2d")
camera = {"yaw": 0, "pitch": 0, "zoom": 1, "ox": 0, "oy": 0, "focal": 620}

python_engine = VR.SimEngine()
python_engine.seed_sim(12345)
cpp_engine = core.Engine()
cpp_engine.configure(emitter, tracks, False)
cpp_engine.set_seed(12345)
python_frames, cpp_frames = [], []
for _ in range(STEPS):
    python_engine.step_py(emitter, "2d", 0, 0, (0, 0, 0), camera, tracks, DT, 300)
    python_frames.append([
        {"position": p[:2], "age": p[4], "shape": PS.SHAPE_ORDER.index(p[12])}
        for p in python_engine.parts
    ])
    out = cpp_engine.step(DT, 0, 0, 0, 0, 0, 0, 0, 0, 300, 0, 0, 1, 0, 0, 620, 800, 600)
    cpp_frames.append([
        {"position": (out["x"][i], out["y"][i]), "shape": int(out["shape"][i])}
        for i in range(len(out["x"]))
    ])

with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as handle:
    json.dump(effect, handle)
    effect_path = handle.name
try:
    result = subprocess.run(["node", os.path.join(ROOT, "preview", "dump_viewport_records.mjs"), effect_path],
                           cwd=ROOT, check=True, capture_output=True, text=True)
finally:
    os.unlink(effect_path)
ts_frames = json.loads(result.stdout)

assert len(ts_frames) == len(python_frames) == len(cpp_frames) == STEPS
compared = 0
for frame_index, (py_frame, cpp_frame, ts_frame) in enumerate(zip(python_frames, cpp_frames, ts_frames)):
    assert py_frame and len(py_frame) == len(cpp_frame) == ts_frame["count"], f"count mismatch at frame {frame_index}"
    for index, (py, cpp, ts_position, ts_age, ts_shape) in enumerate(zip(
        py_frame, cpp_frame, zip(ts_frame["position"][::3], ts_frame["position"][1::3]),
        ts_frame["age"], ts_frame["shape"],
    )):
        for axis in range(2):
            assert math.isclose(py["position"][axis], cpp["position"][axis], abs_tol=1e-9), (frame_index, index, "Python/C++ position")
            assert math.isclose(py["position"][axis], ts_position[axis], abs_tol=1e-3), (frame_index, index, "Python/TS position")
        assert py["shape"] == cpp["shape"] == ts_shape, (frame_index, index, "shape")
        assert math.isclose(py["age"], ts_age, abs_tol=1e-5), (frame_index, index, "Python/TS age")
        compared += 1

print(f"Viewport particle records: {compared} particles match across Python/C++/TypeScript (60 frames)")
print("VIEWPORT-PARITY-OK")
