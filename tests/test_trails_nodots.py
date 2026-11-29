# Trail templates preserve the ribbons-only export policy for both modes.
import glob
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "editor"))
import particle_core as C
import particle_studio as PS
import trail_templates_ui as TTU

schema = [{"key": f["key"], "type": f["type"],
           "min": f.get("min", 0), "max": f.get("max", 1),
           "items": list(f.get("items", []))} for f in PS.TRAIL_SCHEMA]
assert C.templates_init(schema, tempfile.gettempdir()) == 79

files = sorted(glob.glob(os.path.join(
    ROOT, "assets", "presets", "trails", "*", "*.json")))
assert len(files) == 27, len(files)
ids = []
for p in files:
    tid = os.path.splitext(os.path.basename(p))[0]
    with open(p, encoding="utf-8") as f:
        data = json.load(f)
    assert data.get("settings", {}).get("hideParticle") is True, tid
    assert C.templates_register(tid, data, False) is None, tid
    ids.append(tid)
    for mode in ("2d", "3d"):
        merged, _changed = C.templates_apply(
            tid, mode, PS.default_trails(), PS.default_trails())
        assert merged.get("hideParticle") is True, (tid, mode)
        assert merged.get("enabled") is True, (tid, mode)

new = dict(PS.default_trails())
new["hideParticle"] = False
fixed, changed = TTU._force_ribbons_only(new, [])
assert fixed["hideParticle"] is True and "hideParticle" in changed
fixed, changed = TTU._force_ribbons_only(dict(PS.default_trails()), [])
assert fixed["hideParticle"] is True and changed == []
print("TRAILS-NODOTS-OK (%d templates x 2 modes)" % len(ids))
