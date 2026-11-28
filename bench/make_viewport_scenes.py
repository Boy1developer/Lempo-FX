"""Emit representative browser-viewport benchmark effects from editor templates."""
import copy
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "editor"))
import particle_studio as PS

scenes = []
for template_name in ("Explosion", "Fire", "Rain", "Snow"):
    template = PS.TEMPLATES[template_name]
    for mode in ("2d", "3d"):
        emitter = PS.default_emitter(mode)
        for key, value in template[mode].items():
            if isinstance(value, dict) and isinstance(emitter.get(key), dict):
                emitter[key].update(copy.deepcopy(value))
            else:
                emitter[key] = copy.deepcopy(value)
        emitter["seed"] = 20261128
        state_key = "states2d" if mode == "2d" else "states3d"
        states = copy.deepcopy(template.get(state_key) or [
            PS.default_state("birth", 0), PS.default_state("death", 1),
        ])
        scenes.append({"name": template_name, "mode": mode,
                       "effect": {"version": PS.VERSION, "type": mode, "emitter": emitter, "states": states}})

heavy = copy.deepcopy(scenes[5])
heavy["name"] = "Heavy trails and fields"
heavy["effect"]["emitter"].update({"flow": 1200, "maxParticles": 2000, "seed": 8675309})
heavy["effect"]["emitter"]["trails"].update({"enabled": True, "hideParticle": False, "maxPoints": 32})
heavy["effect"]["emitter"]["fields"].update({
    "turbulence": {"amount": 2.5, "scale": 0.04, "speed": 1.0},
    "vortex": {"strength": 4.0},
    "attractor": {"x": 0, "y": -20, "z": 0, "strength": 4, "radius": 300},
})
scenes.append(heavy)
print(json.dumps(scenes))
