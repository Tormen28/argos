#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_ui.py — unittest puro (sin godot) para tools/argos_ui.py.

Cubre: tablas de presets (HUD/menú), sanidad del texto del builder
GDScript, consistencia del cfg JSON, argparse (preset inválido, out
inválido, sin subcomando) y error no_project. Smoke de godot SOLO si hay
binario disponible (se salta si no).

Corre (desde el repo o desde tools/):
  PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tools/test_ui.py
"""
import contextlib
import io
import json
import os
import pathlib
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import argos_ui  # noqa: E402

PROJECT_GODOT = 'config_version=5\n\n[application]\n\nconfig/name="T"\n'


def _godot_available():
    g = argos_ui._godot_bin("")
    return os.path.isfile(g) and os.access(g, os.X_OK)


class PresetTables(unittest.TestCase):
    """Las tablas de datos: forma y límites de legibilidad/encuadre."""

    def test_hud_presets_exact_keys(self):
        self.assertEqual(set(argos_ui.HUD_PRESETS), {"minimal", "hearts", "score"})

    def test_menu_presets_exact_keys(self):
        self.assertEqual(set(argos_ui.MENU_PRESETS), {"title", "pause"})

    def test_hud_labels_nonempty(self):
        for name, p in argos_ui.HUD_PRESETS.items():
            self.assertTrue(p["label"].strip(), name)

    def test_hud_legibility_and_fit(self):
        # font_size >= 24, outline 6-8, margen 24-32, nada cortado en
        # 1600x900 (los presets declaran w/h y el layout los respeta).
        for name, p in argos_ui.HUD_PRESETS.items():
            self.assertTrue(p["root"].startswith("HUD_"), name)
            self.assertTrue(24 <= p["margin"] <= 32, name)
            self.assertTrue(p["items"], name)
            for it in p["items"]:
                self.assertIn(it["type"], ("label", "symbol_label", "hearts_row"), name)
                self.assertGreaterEqual(it["font_size"], 24, name)
                self.assertIn(it["outline"], (6, 7, 8), name)
                self.assertIn(it["place"], ("top_left", "top_center"), name)
                self.assertLessEqual(it["w"] + 2 * p["margin"], 1600, name)
                self.assertLessEqual(it["h"] + p["margin"], 900, name)

    def test_hud_plain_labels_have_text(self):
        for name, p in argos_ui.HUD_PRESETS.items():
            for it in p["items"]:
                if it["type"] in ("label", "symbol_label"):
                    self.assertTrue(str(it["text"]).strip(), name)

    def test_hearts_row_shape(self):
        it = argos_ui.HUD_PRESETS["hearts"]["items"][0]
        self.assertEqual(it["type"], "hearts_row")
        self.assertEqual(it["count"], 5)
        self.assertEqual(it["full"], "♥")
        self.assertEqual(it["empty"], "♡")
        self.assertLessEqual(it["lives"], it["count"])
        self.assertTrue(str(it["text"]).strip())
        for k in ("full_color", "empty_color", "text_color"):
            self.assertEqual(len(it[k]), 3, k)

    def test_hud_colors_are_rgb_triples(self):
        for name, p in argos_ui.HUD_PRESETS.items():
            for it in p["items"]:
                for key in ("color", "full_color", "empty_color", "text_color"):
                    if key in it:
                        self.assertEqual(len(it[key]), 3, "%s.%s" % (name, key))

    def test_menu_legibility_and_fit(self):
        for name, p in argos_ui.MENU_PRESETS.items():
            self.assertTrue(p["root"].startswith("Menu_"), name)
            self.assertTrue(p["label"].strip(), name)
            self.assertGreaterEqual(p["title_size"], 40, name)
            self.assertGreaterEqual(p["btn_font"], 24, name)
            # Tamaño mínimo de botón exigido: 280x48.
            self.assertGreaterEqual(p["btn_w"], 280, name)
            self.assertGreaterEqual(p["btn_h"], 48, name)
            self.assertLessEqual(p["panel_w"], 1600, name)
            self.assertLessEqual(p["panel_h"], 900, name)
            # 2-4 botones, con título legible.
            self.assertTrue(2 <= len(p["buttons"]) <= 4, name)
            self.assertTrue(str(p["title_text"]).strip(), name)

    def test_menu_button_names_nodepath_safe(self):
        # Los focus neighbors usan NodePath("../Nombre"): sin espacios ni
        # acentos, y únicos entre hermanos.
        for name, p in argos_ui.MENU_PRESETS.items():
            bs = p["buttons"]
            self.assertEqual(len(bs), len(set(bs)), name)
            for b in bs:
                self.assertRegex(b, r"^[A-Za-z][A-Za-z0-9_]*$", "%s.%s" % (name, b))

    def test_menu_content_fits_panel(self):
        # title + separación 48 + botones (48 + separación 16) + márgenes
        # de StyleBox (36+36) deben caber en el panel declarado.
        for name, p in argos_ui.MENU_PRESETS.items():
            content = p["title_size"] + 48 + len(p["buttons"]) * p["btn_h"] \
                + (len(p["buttons"]) - 1) * 16 + 72
            self.assertLessEqual(content, p["panel_h"], name)


class BuilderText(unittest.TestCase):
    """El builder GDScript se genera sin errores grotescos."""

    def test_no_nul_bytes(self):
        # char(0) es error de compilación en Godot 4.8.
        self.assertNotIn("\x00", argos_ui.BUILDER)

    def test_core_constructs(self):
        b = argos_ui.BUILDER
        self.assertTrue(b.startswith("extends SceneTree"))
        for needle in (
            "func _init()",
            'FileAccess.get_file_as_string("res://.argos_ui_cfg.json")',
            "PackedScene.new()",
            "ps.pack",
            "ResourceSaver.save",
            "ARGOS_UI ",
            "quit(0 if ok else 1)",
            "_own(root, root)",
            "outline_size",
            "font_outline_color",
            "SystemFont.new()",
            "MOUSE_FILTER_IGNORE",
            "MOUSE_FILTER_STOP",
            "focus_neighbor_top",
            "focus_neighbor_bottom",
            'NodePath(".")',
            "custom_minimum_size = Vector2(",
            "HORIZONTAL_ALIGNMENT_CENTER",
        ):
            self.assertIn(needle, b, needle)

    def test_tabs_only_indentation(self):
        # Mezclar tabs y espacios rompe GDScript: solo tabs a la izquierda.
        for line in argos_ui.BUILDER.splitlines():
            stripped = line.lstrip("\t")
            self.assertFalse(stripped.startswith(" "), "espacios de indent: %r" % line)

    def test_braces_balanced(self):
        b = argos_ui.BUILDER
        self.assertEqual(b.count("{"), b.count("}"))

    def test_builder_is_valid_utf8_text(self):
        argos_ui.BUILDER.encode("utf-8")


class CfgConsistency(unittest.TestCase):
    """El cfg JSON alimenta al builder: claves y datos deben cuadrar."""

    def test_assemble_hud(self):
        cfg = argos_ui._assemble("hud", "score", "res://ui/hud_score.tscn")
        self.assertEqual(cfg["mode"], "hud")
        self.assertEqual(cfg["preset_name"], "score")
        self.assertEqual(cfg["preset"], argos_ui.HUD_PRESETS["score"])
        self.assertEqual(cfg["out"], "res://ui/hud_score.tscn")

    def test_assemble_menu(self):
        cfg = argos_ui._assemble("menu", "pause", "res://ui/menu_pause.tscn")
        self.assertEqual(cfg["mode"], "menu")
        self.assertEqual(cfg["preset"], argos_ui.MENU_PRESETS["pause"])

    def test_assemble_demo(self):
        cfg = argos_ui._assemble("demo", "demo", "res://ui_demo.tscn")
        self.assertEqual(cfg["mode"], "demo")
        self.assertEqual(cfg["hud_score"], argos_ui.HUD_PRESETS["score"])
        self.assertEqual(cfg["menu_title"], argos_ui.MENU_PRESETS["title"])
        self.assertNotIn("preset", cfg)

    def test_cfg_json_roundtrip(self):
        # Todo el cfg debe serializarse a JSON plano para el builder.
        for mode, name in (("hud", "hearts"), ("menu", "title")):
            cfg = argos_ui._assemble(mode, name, "res://ui/x_%s.tscn" % name)
            self.assertEqual(json.loads(json.dumps(cfg)), cfg)


class CliTests(unittest.TestCase):
    """argparse y manejo de errores sin tocar godot."""

    def _run(self, argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = argos_ui.main(argv)
        return rc, buf.getvalue()

    def test_invalid_hud_preset_rejected(self):
        with self.assertRaises(SystemExit) as cm:
            argos_ui.main(["/tmp/none", "hud", "--preset", "bogus"])
        self.assertEqual(cm.exception.code, 2)

    def test_invalid_menu_preset_rejected(self):
        with self.assertRaises(SystemExit) as cm:
            argos_ui.main(["/tmp/none", "menu", "--preset", "nope"])
        self.assertEqual(cm.exception.code, 2)

    def test_missing_subcommand_rejected(self):
        with self.assertRaises(SystemExit) as cm:
            argos_ui.main(["/tmp/none"])
        self.assertEqual(cm.exception.code, 2)

    def test_no_project_reports_json_error(self):
        with tempfile.TemporaryDirectory() as td:
            rc, out = self._run([td, "hud", "--preset", "minimal"])
        self.assertEqual(rc, 1)
        data = json.loads(out)
        self.assertFalse(data["ok"])
        self.assertEqual(data["error"], "no_project")

    def test_bad_out_rejected_without_godot(self):
        with tempfile.TemporaryDirectory() as td:
            pathlib.Path(td, "project.godot").write_text(PROJECT_GODOT,
                                                         encoding="utf-8")
            rc, out = self._run([td, "hud", "--preset", "minimal",
                                  "--out", "res://ui/hud.txt"])
        self.assertEqual(rc, 1)
        data = json.loads(out)
        self.assertFalse(data["ok"])
        self.assertEqual(data["error"], "bad_out")

    def test_out_with_dotdot_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            pathlib.Path(td, "project.godot").write_text(PROJECT_GODOT,
                                                         encoding="utf-8")
            rc, out = self._run([td, "menu", "--preset", "title",
                                  "--out", "res://../x.tscn"])
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out)["error"], "bad_out")


@unittest.skipUnless(_godot_available(), "godot no disponible")
class GodotSmoke(unittest.TestCase):
    """Smoke REAL (opcional): builder headless + .tscn en disco."""

    def _build(self, argv_tail):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        proj = pathlib.Path(td.name)
        (proj / "project.godot").write_text(PROJECT_GODOT, encoding="utf-8")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = argos_ui.main([str(proj)] + argv_tail + ["--timeout", "240"])
        return proj, rc, buf.getvalue()

    def test_hud_minimal(self):
        proj, rc, out = self._build(["hud", "--preset", "minimal"])
        data = json.loads(out)
        self.assertEqual(rc, 0, out)
        self.assertTrue(data["ok"], data)
        self.assertEqual(data["preset"], "minimal")
        tscn = proj / "ui" / "hud_minimal.tscn"
        self.assertTrue(tscn.is_file())
        text = tscn.read_text(encoding="utf-8")
        self.assertIn('[node name="Marker" type="Label" parent="."', text)
        self.assertIn("unique_name_in_owner = true", text)
        # Limpieza de temporales del builder.
        self.assertFalse((proj / ".argos_ui_build.gd").exists())
        self.assertFalse((proj / ".argos_ui_cfg.json").exists())

    def test_hud_hearts_has_symbol_font(self):
        proj, rc, out = self._build(["hud", "--preset", "hearts"])
        data = json.loads(out)
        self.assertEqual(rc, 0, out)
        self.assertTrue(data["ok"], data)
        text = (proj / "ui" / "hud_hearts.tscn").read_text(encoding="utf-8")
        self.assertIn("SystemFont", text)
        self.assertIn("DejaVu Sans", text)
        # 5 hearts exactos: 'Heart\d' y no el HBox 'Hearts'.
        self.assertEqual(len(re.findall(r'\[node name="Heart\d" type="Label"', text)), 5)
        self.assertIn('[node name="LivesText" type="Label"', text)

    def test_menu_title_focus_neighbors(self):
        proj, rc, out = self._build(["menu", "--preset", "title"])
        data = json.loads(out)
        self.assertEqual(rc, 0, out)
        self.assertTrue(data["ok"], data)
        text = (proj / "ui" / "menu_title.tscn").read_text(encoding="utf-8")
        for btn in ("Jugar", "Opciones", "Salir"):
            self.assertIn('[node name="%s" type="Button"' % btn, text)
        self.assertIn('focus_neighbor_bottom = NodePath("../Opciones")', text)
        self.assertIn('focus_neighbor_left = NodePath(".")', text)
        self.assertIn("custom_minimum_size = Vector2(280, 48)", text)

    def test_demo_has_score_and_menu(self):
        proj, rc, out = self._build(["demo"])
        data = json.loads(out)
        self.assertEqual(rc, 0, out)
        self.assertTrue(data["ok"], data)
        text = (proj / "ui_demo.tscn").read_text(encoding="utf-8")
        self.assertIn('[node name="UI_Demo" type="CanvasLayer"', text)
        self.assertIn('[node name="Score" type="Label"', text)
        self.assertIn('[node name="Menu_title" type="Control"', text)


if __name__ == "__main__":
    unittest.main()
