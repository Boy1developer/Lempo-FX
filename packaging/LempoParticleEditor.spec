# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for Lempo Particle Editor (Dear PyGui edition).
# Layout: this file lives in packaging/; every path below is anchored at
# the repo root so the build works no matter the invoking CWD.
# (PyInstaller execs the spec without __file__; it provides SPECPATH.)
# Cross-platform web-viewport build; the retired DPG raster/GL preview is not packaged.
import os as _os

_SPEC_DIR = SPECPATH  # directory containing this spec file
_ROOT = _os.path.dirname(_SPEC_DIR)

def _data(src, dst=None):
    return (_os.path.join(_ROOT, src), dst or src)


a = Analysis(
    [_os.path.join(_ROOT, 'editor', 'studio_imgui.py')],
    pathex=[_ROOT],
    binaries=[],
    datas=[_data('preview'), _data('assets'), _data('presets'), _data('node_modules/three/build/three.module.js', 'node_modules/three/build'), _data('node_modules/pixi.js/dist/pixi.mjs', 'node_modules/pixi.js/dist')],
    hiddenimports=['dearpygui',
                   'particle_studio', 'trail_widgets', 'trail_templates_ui',
                   'trail_render', 'viewport_host', 'webview'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['glfw', 'particle_core', 'render'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='LempoParticleEditor',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=[_os.path.join(_ROOT, 'assets', 'lempo.ico')] if _os.name == 'nt' else [],
)
