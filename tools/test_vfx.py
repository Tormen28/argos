#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_vfx.py — unittest puro para tools/argos_vfx.py (godot opcional).

Sin godot: valida la tabla PRESETS (campos obligatorios, rangos >0,
coherencia de one_shot) y el generador de cfg/builder (JSON serializable,
sin trampas basicas de sintaxis GDScript: NUL/CRLF, indentacion, marcadores,
llaves balanceadas). Con godot disponible: smoke real (emit impact en un
proyecto temporal headless, ResourceSaver ok y limpieza de temporales).

Run:
  PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tools/test_vfx.py   # desde argos/
  PYTHONDONTWRITEBYTECODE=1 python3 -m unittest test_vfx.py        # desde argos/tools/
"""
import contextlib
import io
import json
import math
import os
import pathlib
import shutil
import sys
import tempfile
import unittest

try:
    import argos_vfx
except ImportError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import argos_vfx  # noqa: F811


REQUIRED_FIELDS = [
    "label", "amount", "lifetime", "one_shot", "explosiveness",
    "direction", "spread", "velocity_min", "velocity_max", "gravity",
    "scale_min", "scale_max", "scale_curve", "ramp", "emission",
    "draw_size", "blend", "local_coords",
]
BLEND_MODES = ("add", "alpha")


def _godot_bin():
    env = os.environ.get("ARGOS_GODOT", "")
    if env and os.path.isfile(env) and os.access(env, os.X_OK):
        return env
    local = os.path.expanduser("~/.local/bin/godot")
    if os.path.isfile(local) and os.access(local, os.X_OK):
        return local
    return shutil.which("godot")


GODOT = _godot_bin()


class PresetsTable(unittest.TestCase):
    def test_covers_the_six_presets(self):
        self.assertEqual(set(argos_vfx.PRESETS), set(argos_vfx.PRESET_ORDER))
        self.assertEqual(
            set(argos_vfx.PRESETS),
            {"impact", "pickup", "smoke", "fire", "dust", "sparkle"})

    def test_required_fields_present(self):
        for name, p in argos_vfx.PRESETS.items():
            missing = [f for f in REQUIRED_FIELDS if f not in p]
            self.assertEqual(missing, [], "preset %s" % name)

    def test_ranges_positive(self):
        for name, p in argos_vfx.PRESETS.items():
            self.assertIsInstance(p["amount"], int)
            self.assertGreaterEqual(p["amount"], 1, name)
            self.assertGreater(p["lifetime"], 0.0, name)
            self.assertGreater(p["velocity_min"], 0.0, name)
            self.assertGreaterEqual(p["velocity_max"], p["velocity_min"], name)
            self.assertGreater(p["scale_min"], 0.0, name)
            self.assertGreaterEqual(p["scale_max"], p["scale_min"], name)
            self.assertGreater(p["draw_size"], 0.0, name)
            for f in ("spread", "explosiveness"):
                self.assertGreaterEqual(p[f], 0.0, "%s.%s" % (name, f))
                self.assertLessEqual(p[f], 1.0 if f == "explosiveness" else 180.0,
                                     "%s.%s" % (name, f))
            d = p["direction"]
            self.assertEqual(len(d), 3, name)
            self.assertGreater(math.sqrt(sum(c * c for c in d)), 0.0, name)
            g = p["gravity"]
            self.assertEqual(len(g), 3, name)
            for c in g:
                self.assertTrue(math.isfinite(c), name)
            self.assertIsInstance(p["one_shot"], bool, name)

    def test_one_shot_coherence(self):
        # Bursts: one_shot + explosividad >= 0.9 + coords globales (la
        # escena se instancía en un punto del mundo). Loops: al revés.
        for name, p in argos_vfx.PRESETS.items():
            if p["one_shot"]:
                self.assertGreaterEqual(p["explosiveness"], 0.9, name)
                self.assertFalse(p["local_coords"], name)
            else:
                self.assertLessEqual(p["explosiveness"], 0.5, name)
                self.assertTrue(p["local_coords"], name)

    def test_color_ramp_shape(self):
        for name, p in argos_vfx.PRESETS.items():
            ramp = p["ramp"]
            self.assertGreaterEqual(len(ramp), 2, name)
            offs = [pt[0] for pt in ramp]
            self.assertEqual(offs[0], 0.0, name)
            self.assertEqual(offs[-1], 1.0, name)
            self.assertEqual(offs, sorted(offs), name)
            for pt in ramp:
                self.assertEqual(len(pt), 3, name)
                for c in pt[1]:
                    self.assertGreaterEqual(c, 0.0, name)
                    self.assertLessEqual(c, 1.0, name)
                self.assertGreaterEqual(pt[2], 0.0, name)
                self.assertLessEqual(pt[2], 1.0, name)

    def test_scale_curve_shape(self):
        for name, p in argos_vfx.PRESETS.items():
            curve = p["scale_curve"]
            self.assertGreaterEqual(len(curve), 2, name)
            offs = [pt[0] for pt in curve]
            self.assertEqual(offs[0], 0.0, name)
            self.assertEqual(offs[-1], 1.0, name)
            self.assertEqual(offs, sorted(offs), name)
            for pt in curve:
                self.assertGreaterEqual(pt[1], 0.0, name)
                self.assertLessEqual(pt[1], 1.0, name)

    def test_emission_shape(self):
        for name, p in argos_vfx.PRESETS.items():
            em = p["emission"]
            self.assertIn(em["shape"], ("sphere", "box"), name)
            if em["shape"] == "sphere":
                self.assertGreater(em["radius"], 0.0, name)
            else:
                self.assertEqual(len(em["extents"]), 3, name)
                for e in em["extents"]:
                    self.assertGreater(e, 0.0, name)

    def test_optional_fields(self):
        for name, p in argos_vfx.PRESETS.items():
            self.assertIn(p["blend"], BLEND_MODES, name)
            if "damping" in p:
                self.assertGreaterEqual(p["damping"][0], 0.0, name)
                self.assertGreaterEqual(p["damping"][1], p["damping"][0], name)
            if "turbulence" in p:
                self.assertGreater(p["turbulence"]["strength"], 0.0, name)
                self.assertGreater(p["turbulence"]["scale"], 0.0, name)

    def test_presets_are_json_serializable(self):
        blob = json.dumps(argos_vfx.PRESETS, ensure_ascii=False)
        self.assertEqual(json.loads(blob), argos_vfx.PRESETS)


class CfgBuilder(unittest.TestCase):
    def test_emit_cfg(self):
        cfg = argos_vfx._make_cfg("emit", "impact", "res://vfx/impact.tscn")
        self.assertEqual(cfg["mode"], "emit")
        self.assertEqual(cfg["preset_name"], "impact")
        self.assertIs(cfg["preset"], argos_vfx.PRESETS["impact"])
        self.assertEqual(cfg["out"], "res://vfx/impact.tscn")
        json.loads(json.dumps(cfg))  # serializable de ida

    def test_demo_cfg(self):
        cfg = argos_vfx._make_cfg("demo", "", "res://vfx_demo.tscn")
        self.assertEqual(cfg["mode"], "demo")
        self.assertEqual(cfg["order"], argos_vfx.PRESET_ORDER)
        self.assertEqual(len(cfg["order"]), 6)
        self.assertIs(cfg["presets"], argos_vfx.PRESETS)
        json.loads(json.dumps(cfg))

    def test_builder_no_nul_no_crlf(self):
        src = argos_vfx.BUILDER
        self.assertNotIn("\x00", src)  # char(0) = compile error en 4.8
        self.assertNotIn("\r", src)

    def test_builder_tab_indentation_only(self):
        for line in argos_vfx.BUILDER.splitlines():
            if line.startswith(" "):
                self.fail("indentacion con espacios: %r" % line[:40])

    def test_builder_required_markers(self):
        src = argos_vfx.BUILDER
        self.assertIn("extends SceneTree", src)
        self.assertIn("res://.argos_vfx_cfg.json", src)
        self.assertIn("ARGOS_VFX ", src)
        self.assertIn("ResourceSaver.save", src)
        self.assertIn("PackedScene.new()", src)

    def test_builder_balanced_braces_and_parens(self):
        src = argos_vfx.BUILDER
        self.assertEqual(src.count("{"), src.count("}"))
        self.assertEqual(src.count("("), src.count(")"))

    def test_builder_uses_only_verified_4_8_props(self):
        # Propiedades verificadas contra 4.8-stable con get_property_list()
        # (probe en scratch). Si el builder asigna algo fuera de esta lista,
        # es una API inventada.
        verified = {
            "GPUParticles3D": {"amount", "lifetime", "one_shot", "explosiveness",
                               "emitting", "local_coords", "process_material",
                               "draw_pass_1", "visibility_aabb"},
            "ParticleProcessMaterial": {"direction", "spread",
                                        "initial_velocity_min",
                                        "initial_velocity_max", "gravity",
                                        "damping_min", "damping_max",
                                        "scale_min", "scale_max",
                                        "scale_curve", "color_ramp",
                                        "emission_shape",
                                        "emission_sphere_radius",
                                        "emission_box_extents",
                                        "turbulence_enabled",
                                        "turbulence_noise_strength",
                                        "turbulence_noise_scale"},
        }
        for cls, props in verified.items():
            for prop in props:
                self.assertRegex(argos_vfx.BUILDER, r"\.%s\s*=" % prop,
                                 "%s.%s ausente" % (cls, prop))


@unittest.skipIf(GODOT is None, "godot no disponible (smoke omitido)")
class GodotSmoke(unittest.TestCase):
    def test_emit_impact_end_to_end(self):
        with tempfile.TemporaryDirectory(
                prefix="argos_vfx_smoke_",
                dir=os.environ.get("TMPDIR") or None) as td:
            proj = pathlib.Path(td)
            (proj / "project.godot").write_text(
                'config_version=5\n\n[application]\n\n'
                'config/name="PackVfxTest"\n', encoding="utf-8")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = argos_vfx.main([str(proj), "emit", "--preset", "impact",
                                     "--godot", GODOT, "--timeout", "90"])
            self.assertEqual(rc, 0, buf.getvalue())
            # La herramienta imprime UN documento JSON (indent=2, multilinea):
            # parsear el buffer completo, no linea a linea.
            text = buf.getvalue().strip()
            payload = None
            if text.startswith("{"):
                try:
                    payload = json.loads(text)
                except ValueError:
                    payload = None
            self.assertIsNotNone(payload, buf.getvalue())
            self.assertTrue(payload.get("ok"), payload)
            self.assertEqual(payload.get("preset"), "impact")
            self.assertTrue((proj / "vfx" / "impact.tscn").is_file())
            # limpieza: los temporales del builder no deben quedar
            self.assertFalse((proj / ".argos_vfx_cfg.json").exists())
            self.assertFalse((proj / ".argos_vfx_build.gd").exists())


if __name__ == "__main__":
    unittest.main()
