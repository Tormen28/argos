#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_shaders.py — unittest del pack argos_shaders.

Valida (sin Godot, texto puro + CLI):
  - cada shader dice 'shader_type spatial' y declara sus uniforms clave
  - llaves balanceadas (nunca profundidad negativa) en los 4 shaders
  - hints correctos: hint_range en floats de slider, source_color en vec4
  - PRESETS son exactamente los 4 del pack; demo_params son uniforms reales
  - sin nombres Godot 3 (SCREEN_TEXTURE, hint_color, WORLD_MATRIX)
  - argparse rechaza preset invalido (y falta de --preset en mat)
  - `mat` escribe el .gdshader en un proyecto temporal y emite JSON ok
"""
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import pathlib
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import argos_shaders  # noqa: E402

REQUIRED_UNIFORMS = {
    "hit_flash": ["flash_amount", "flash_color", "albedo_color", "roughness"],
    "outline": ["outline_color", "outline_width"],
    "dissolve": ["dissolve", "noise_scale", "edge_width", "edge_color",
                 "edge_emission"],
    "rim": ["rim_color", "rim_energy", "rim_power"],
}

GODOT3_TRAPS = ["SCREEN_TEXTURE", "hint_color", "WORLD_MATRIX",
                "hint_albedo", "NORMAL_MAP_DEPTH"]


def _shader(name):
    return argos_shaders.PRESETS[name]["shader"]


class TestShaderText(unittest.TestCase):
    def test_four_presets_exist(self):
        self.assertEqual(set(argos_shaders.PRESETS),
                         {"hit_flash", "outline", "dissolve", "rim"})

    def test_shader_type_spatial(self):
        for name, text in ((n, _shader(n)) for n in argos_shaders.PRESETS):
            with self.subTest(preset=name):
                self.assertIn("shader_type spatial;", text)

    def test_key_uniforms_present(self):
        for name, uniforms in REQUIRED_UNIFORMS.items():
            text = _shader(name)
            for u in uniforms:
                with self.subTest(preset=name, uniform=u):
                    self.assertRegex(text, r"uniform\s+\w+\s+%s\b" % u)

    def test_braces_balanced(self):
        for name in argos_shaders.PRESETS:
            text = _shader(name)
            with self.subTest(preset=name):
                depth = 0
                for ch in text:
                    if ch == "{":
                        depth += 1
                    elif ch == "}":
                        depth -= 1
                    self.assertGreaterEqual(
                        depth, 0, "llave '}' sin abrir en %s" % name)
                self.assertEqual(depth, 0, "llaves sin cerrar en %s" % name)

    def test_float_sliders_have_hint_range(self):
        for name, uniforms in REQUIRED_UNIFORMS.items():
            text = _shader(name)
            for u in uniforms:
                m = re.search(r"uniform\s+(\w+)\s+%s\b[^;]*;" % u, text)
                self.assertIsNotNone(m, "no se pudo parsear %s" % u)
                if m.group(1) != "float":
                    continue  # vec4 colores: cubiertos por source_color test
                with self.subTest(preset=name, uniform=u):
                    self.assertIn("hint_range", m.group(0), u)

    def test_color_uniforms_have_source_color(self):
        for name in argos_shaders.PRESETS:
            for m in re.finditer(r"uniform\s+vec4\s+(\w+)\s*:\s*([^;]*);",
                                 _shader(name)):
                with self.subTest(preset=name, uniform=m.group(1)):
                    self.assertIn("source_color", m.group(2))

    def test_defaults_present_and_usable(self):
        # Todo uniform declarado con '= <valor>' default (regex sobre 'uniform ...;').
        for name in argos_shaders.PRESETS:
            for m in re.finditer(r"^uniform\s+(?!sampler)[^;]+;", _shader(name),
                                 re.MULTILINE):
                with self.subTest(preset=name, line=m.group(0)):
                    self.assertRegex(m.group(0), r"=\s*[^=;]+")

    def test_no_godot3_names(self):
        for name in argos_shaders.PRESETS:
            text = _shader(name)
            for trap in GODOT3_TRAPS:
                with self.subTest(preset=name, trap=trap):
                    self.assertNotIn(trap, text)

    def test_outline_uses_cull_front_and_unshaded(self):
        text = _shader("outline")
        self.assertIn("cull_front", text)
        self.assertIn("unshaded", text)
        self.assertRegex(text, r"VERTEX\s*\+=\s*NORMAL")

    def test_dissolve_uses_alpha_discard(self):
        text = _shader("dissolve")
        self.assertIn("ALPHA_SCISSOR_THRESHOLD", text)
        self.assertIn("ALPHA =", text)
        self.assertRegex(text, r"float\s+noise3\s*\(")

    def test_demo_params_are_real_uniforms(self):
        for name, p in argos_shaders.PRESETS.items():
            for param in p["demo_params"]:
                with self.subTest(preset=name, param=param):
                    self.assertRegex(_shader(name),
                                      r"uniform\s+float\s+%s\b" % param)


class TestArgparse(unittest.TestCase):
    def test_mat_rejects_invalid_preset(self):
        with self.assertRaises(SystemExit) as cm:
            argos_shaders.main(["someproj", "mat", "--preset", "nope"])
        self.assertEqual(cm.exception.code, 2)

    def test_mat_requires_preset(self):
        with self.assertRaises(SystemExit) as cm:
            argos_shaders.main(["someproj", "mat"])
        self.assertEqual(cm.exception.code, 2)

    def test_demo_rejects_invalid_preset(self):
        with self.assertRaises(SystemExit) as cm:
            argos_shaders.main(["someproj", "demo", "--preset", "nope"])
        self.assertEqual(cm.exception.code, 2)

    def test_requires_subcommand(self):
        with self.assertRaises(SystemExit) as cm:
            argos_shaders.main(["someproj"])
        self.assertEqual(cm.exception.code, 2)


class TestMatWrite(unittest.TestCase):
    def _proj(self, tmp):
        proj = pathlib.Path(tmp) / "proj"
        (proj / "shaders").mkdir(parents=True)
        (proj / "project.godot").write_text(
            'config_version=5\n\n[application]\nconfig/name="T"\n')
        return proj

    def test_mat_writes_gdshader_and_json(self):
        for preset in argos_shaders.PRESETS:
            with tempfile.TemporaryDirectory() as tmp, \
                    contextlib.redirect_stdout(io.StringIO()) as buf:
                proj = self._proj(tmp)
                rc = argos_shaders.cmd_mat(
                    proj, preset, "res://shaders/")
                out = json.loads(buf.getvalue())
                with self.subTest(preset=preset):
                    self.assertEqual(rc, 0)
                    self.assertTrue(out["ok"])
                    self.assertEqual(out["preset"], preset)
                    fs = pathlib.Path(tmp) / "proj" / "shaders" / \
                        (preset + ".gdshader")
                    self.assertTrue(fs.is_file())
                    self.assertEqual(fs.read_text(encoding="utf-8"),
                                     _shader(preset))

    def test_mat_custom_out_dir(self):
        with tempfile.TemporaryDirectory() as tmp, \
                contextlib.redirect_stdout(io.StringIO()) as buf:
            proj = self._proj(tmp)
            rc = argos_shaders.cmd_mat(proj, "rim", "res://fx/")
            out = json.loads(buf.getvalue())
            self.assertEqual(rc, 0)
            self.assertTrue(out["ok"])
            self.assertEqual(out["out"], "res://fx/rim.gdshader")
            self.assertTrue((proj / "fx" / "rim.gdshader").is_file())

    def test_mat_rejects_project_without_godot_file(self):
        with tempfile.TemporaryDirectory() as tmp, \
                contextlib.redirect_stdout(io.StringIO()) as buf:
            rc = argos_shaders.cmd_mat(pathlib.Path(tmp), "rim",
                                       "res://shaders/")
            out = json.loads(buf.getvalue())
            self.assertEqual(rc, 1)
            self.assertFalse(out["ok"])
            self.assertEqual(out["error"], "no_project")

    def test_mat_rejects_brace_imbalance(self):
        orig = argos_shaders.PRESETS["rim"]["shader"]
        argos_shaders.PRESETS["rim"]["shader"] = "shader_type spatial;\nvoid f() {"  # noqa: E501
        try:
            with tempfile.TemporaryDirectory() as tmp, \
                    contextlib.redirect_stdout(io.StringIO()) as buf:
                proj = self._proj(tmp)
                rc = argos_shaders.cmd_mat(proj, "rim", "res://shaders/")
                out = json.loads(buf.getvalue())
                self.assertEqual(rc, 1)
                self.assertEqual(out["error"], "brace_imbalance")
        finally:
            argos_shaders.PRESETS["rim"]["shader"] = orig


if __name__ == "__main__":
    unittest.main(verbosity=2)
