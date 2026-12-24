#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_juice.py — tests del pack tools/argos_juice.py (unittest puro).

Sin godot: tabla de fx (dur>0 y dentro de los rangos de gameqa §7-8),
texto GDScript generado (class_name, los 8 `static func`, API Tween 4.x,
sin APIs de Tween 3) y argparse (rechaza subcomando inválido y --fx
inválido con exit 2).

Con godot (smoke OPCIONAL, skipTest si no hay binario: ARGOS_GODOT,
~/.local/bin/godot o PATH): install + demo reales en un proyecto
temporal, verificados con --check-only.

Ejecutar:
  python3 -m unittest test_juice           # desde tools/
  python3 -m unittest tools/test_juice.py  # desde la raíz del repo
"""
import contextlib
import io
import json
import math
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import argos_juice as aj  # noqa: E402


# Bandas de gameqa §7-8 que cada default debe respetar (leve/fuerte).
GAMEQA_RANGES = {
    "pop": (0.10, 0.30),      # ~mitad del apex 0.36 s (§7)
    "hit": (0.075, 0.09),     # banda fuerte del hit-stop (§8)
    "pickup": (0.15, 0.45),   # arco corto de recogida (§9)
    "land": (0.15, 0.30),     # squash + rebote en 2 fases (§7)
    "shake": (0.10, 0.35),    # 2-3 latidos de trauma
    "flash": (0.05, 0.20),    # tinte legible, no cegador (§5)
    "fade": (0.10, 0.60),     # salida estándar de UI
    "hitstop": (0.04, 0.05),  # leve (§8: NUNCA sumar)
}


def _first_json_block(text: str) -> dict:
    """Extrae el primer bloque JSON {...} de la salida (impresa con indent)."""
    depth = 0
    buf = []
    started = False
    for ln in text.splitlines():
        if not started and ln.lstrip().startswith("{"):
            started = True
        if not started:
            continue
        buf.append(ln)
        depth += ln.count("{") - ln.count("}")
        if depth == 0:
            break
    return json.loads("\n".join(buf))


def _find_godot() -> str:
    for cand in (os.environ.get("ARGOS_GODOT", ""),
                 os.path.expanduser("~/.local/bin/godot")):
        if cand and pathlib.Path(cand).is_file() and os.access(cand, os.X_OK):
            return cand
    return shutil.which("godot") or ""


class TestPresetsTabla(unittest.TestCase):
    """FUNCTIONS es el contrato: duraciones calibradas y citadas a gameqa."""

    def setUp(self):
        self.fx = aj.FUNCTIONS

    def test_estan_los_8_fx(self):
        self.assertEqual(
            set(self.fx),
            {"pop", "hit", "pickup", "land", "shake", "flash", "fade",
             "hitstop"})

    def test_dur_positiva_y_en_rango_gameqa(self):
        for name, meta in self.fx.items():
            self.assertIn(name, GAMEQA_RANGES, "fx sin banda declarada")
            lo, hi = GAMEQA_RANGES[name]
            self.assertGreater(meta["dur"], 0.0, name)
            self.assertGreaterEqual(meta["dur"], lo, name)
            self.assertLessEqual(meta["dur"], hi, name)

    def test_numeros_extra(self):
        self.assertEqual(self.fx["pop"]["escala"], 1.12)
        self.assertEqual(self.fx["shake"]["strength"], 6.0)

    def test_cada_fx_cita_gameqa(self):
        for name, meta in self.fx.items():
            self.assertIn("gameqa", meta, name)
            self.assertTrue(str(meta["gameqa"]).strip(), name)

    def test_demo_fx_es_subconjunto_valido(self):
        self.assertEqual(aj.DEMO_CYCLE, ["pop", "hit", "pickup", "shake"])
        for fx in aj.DEMO_FX + aj.DEMO_CYCLE:
            self.assertIn(fx, self.fx)
        self.assertNotIn("hitstop", aj.DEMO_FX,
                         "hitstop se dispara junto a hit, no solo")


class TestGDScriptGenerado(unittest.TestCase):
    """El .gd escrito por install: firma, API Tween 4.x y lecciones 4.8."""

    def setUp(self):
        self.lib = aj.GD_LIB
        self.driver = aj.DEMO_DRIVER_TMPL

    def test_class_name_y_extends(self):
        self.assertIn("class_name ArgosJuice", self.lib)
        self.assertIn("extends RefCounted", self.lib)

    def test_los_8_static_func(self):
        for name in aj.FUNCTIONS:
            self.assertIn("static func %s(" % name, self.lib, name)
        self.assertGreaterEqual(self.lib.count("static func"), 11,
                                "8 fx + helpers _Kind")

    def test_defaults_de_la_tabla_aparecen_en_el_texto(self):
        for name, meta in aj.FUNCTIONS.items():
            self.assertIn(str(meta["dur"]), self.lib, name)
        self.assertIn("1.12", self.lib)
        self.assertIn("6.0", self.lib)

    def test_api_tween_4x(self):
        self.assertIn("create_tween()", self.lib)
        self.assertIn("Tween.TRANS_BACK", self.lib)
        self.assertIn("set_parallel", self.lib)
        self.assertIn("Engine.time_scale", self.lib)
        self.assertIn("create_timer(", self.lib)
        self.assertIn("ignore_time_scale", self.lib)
        self.assertIn("is_instance_valid", self.lib)

    def test_sin_api_tween_3(self):
        # El nodo Tween de Godot 3 NO existe en 4.x (lección verificada).
        self.assertNotIn("interpolate_property", self.lib)
        self.assertNotIn("TweenNode", self.lib)
        self.assertNotIn(".start()", self.lib)

    def test_hitstop_no_se_apila(self):
        self.assertIn("static var _hitstop_until_msec", self.lib)
        self.assertIn("nunca sumar", self.lib.lower())

    def test_color_flash_srgb_a_linear(self):
        # Lección 4.8: colores autorados en sRGB -> linear (pow 2.2).
        lin = tuple(round(math.pow(c, 2.2), 3) for c in aj.FLASH_SRGB)
        self.assertEqual(lin, (1.0, 0.793, 0.531))
        for v in lin:
            self.assertIn("%.3f" % v, self.lib)
        self.assertIn("sRGB", self.lib)

    def test_driver_preload_no_cache_global(self):
        # En headless sin .godot/ no hay cache de class_name: preload directo.
        self.assertIn('preload("res://scripts/argos_juice.gd")', self.driver)
        self.assertIn("set_loops()", self.driver)
        self.assertIn("__STEPS__", aj.DEMO_DRIVER_TMPL)

    def test_driver_tiene_rama_por_fx(self):
        rendered = aj.DEMO_DRIVER_TMPL.replace(
            "__STEPS__", json.dumps(aj.DEMO_CYCLE))
        for fx in aj.DEMO_FX:
            self.assertIn('"%s"' % fx, rendered, fx)
        self.assertIn("hitstop(get_tree())", rendered)


class TestCLI(unittest.TestCase):
    """argparse: proyecto obligatorio, subcomandos y --fx con choices."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="juice_cli_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_rechaza_subcomando_invalido(self):
        with self.assertRaises(SystemExit) as cm:
            aj.main([str(self.tmp), "no_es_un_fx"])
        self.assertEqual(cm.exception.code, 2)

    def test_rechaza_fx_invalido(self):
        with self.assertRaises(SystemExit) as cm:
            aj.main([str(self.tmp), "demo", "--fx", "nope"])
        self.assertEqual(cm.exception.code, 2)

    def test_proyecto_inexistente_fail_loud(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = aj.main([str(self.tmp / "missing"), "install"])
        self.assertEqual(code, 1)
        data = _first_json_block(buf.getvalue())
        self.assertFalse(data["ok"])
        self.assertEqual(data["error"], "no_project")


@unittest.skipUnless(_find_godot(), "godot no disponible (smoke skip)")
class TestSmokeGodot(unittest.TestCase):
    """Smoke opcional: flujo real install/demo contra godot headless."""

    GODOT = _find_godot()

    def setUp(self):
        self.proj = pathlib.Path(tempfile.mkdtemp(prefix="juice_smoke_"))
        (self.proj / "project.godot").write_text(
            'config_version=5\n\n[application]\n\nconfig/name="JuiceSmoke"\n',
            encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.proj, ignore_errors=True)

    def _main(self, *cli):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = aj.main([str(self.proj), *cli])
        return code, _first_json_block(buf.getvalue())

    def test_install_compila(self):
        code, data = self._main("install", "--godot", self.GODOT)
        self.assertEqual(code, 0, data)
        self.assertTrue(data["ok"], data)
        self.assertEqual(data["out"], "res://scripts/argos_juice.gd")
        self.assertIn("pop", data["functions"])
        self.assertTrue((self.proj / "scripts" / "argos_juice.gd").exists())
        # verificación directa, la misma que corre argos_check.py
        r = subprocess.run(
            [self.GODOT, "--headless", "--path", str(self.proj),
             "--check-only", "-s", "res://scripts/argos_juice.gd"],
            capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, (r.stdout or "") + (r.stderr or ""))

    def test_demo_construye_escena(self):
        code, data = self._main("demo", "--godot", self.GODOT)
        self.assertEqual(code, 0, data)
        self.assertTrue(data["ok"], data)
        self.assertTrue((self.proj / "juice_demo.tscn").exists())
        self.assertEqual(data["fx"], ["pop", "hit", "pickup", "shake"])
        # el builder temporal se limpia (patrón argos_lighting)
        self.assertFalse((self.proj / ".argos_juice_build.gd").exists())
        self.assertFalse((self.proj / ".argos_juice_cfg.json").exists())


if __name__ == "__main__":
    unittest.main()
