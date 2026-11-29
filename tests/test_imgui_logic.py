# Headless logic test for the web-viewport editor (no window needed).
import bootstrap  # tests/ sys.path setup (repo root + editor/)
import dearpygui.dearpygui as dpg

dpg.create_context()
import particle_studio as PS
import studio_imgui as S

app = S.App()
eff = app.current_effect()
errs = PS.validate_effect(eff)
assert not errs, errs
assert eff["type"] == "2d" and len(eff["states"]) == 2
assert not hasattr(app, "sim")

app.history_commit()
app.em["flow"] = 999
app.history_commit()
app.undo()
assert app.em["flow"] == 40, app.em["flow"]
app.redo()
assert app.em["flow"] == 999, app.em["flow"]

app.emitter_pos = [1.0, 2.0, 3.0]
app.history_commit()
app.emitter_pos = [4.0, 5.0, 6.0]
app.history_commit()
app.undo()
assert app.emitter_pos == [1.0, 2.0, 3.0], app.emitter_pos
print("HEADLESS-LOGIC-OK")
dpg.destroy_context()
