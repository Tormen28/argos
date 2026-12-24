#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_save.py — unittest puro para tools/argos_save.py.

Sin Godot (salvo smoke opcional): valida lo que se rompe fácil —
  - el registro de [autoload] en project.godot no rompe el archivo
    (con sección existente, sin sección, sin NINGUNA sección, ya
    registrado, sección al final del archivo),
  - idempotencia: registrar/install dos veces no duplica ni altera,
  - la plantilla gd contiene la API pedida por modo (autosave solo
    en modo autosave, const ENCRYPTED acorde, clave embebida).

Smoke opcional con Godot real (install + probe en proyecto temporal):
  ARGOS_SAVE_SMOKE=1 python3 tools/test_save.py -v
"""
import json
import os
import pathlib
import shutil
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import argos_save  # noqa: E402

BASE_MINIMAL = 'config_version=5\n\n[application]\n\nconfig/name="T"\n'
BASE_WITH_SECTION = (
    'config_version=5\n\n[application]\n\nconfig/name="T"\n\n'
    '[autoload]\n\nOldSave="*res://old.gd"\n\n'
    '[display]\n\nwindow/size/viewport_width=1152\n'
)


def _register(text):
    return argos_save.register_autoload(
        text, argos_save.AUTOLOAD_NAME, argos_save.SCRIPT_RES)


class RegisterAutoload(unittest.TestCase):
    """La cirugía de project.godot no debe romper nada (con/sin sección)."""

    def test_adds_to_existing_autoload_section(self):
        new, already = _register(BASE_WITH_SECTION)
        self.assertFalse(already)
        self.assertIn('ArgosSave="*res://autoload/argos_save.gd"', new)
        self.assertIn('OldSave="*res://old.gd"', new)
        self.assertEqual(new.count("ArgosSave="), 1)
        # orden de secciones intacto y la clave quedó DENTRO de [autoload]
        self.assertLess(new.index("[application]"), new.index("[autoload]"))
        self.assertLess(new.index("[autoload]"), new.index("[display]"))
        body = new.split("[autoload]", 1)[1].split("[display]", 1)[0]
        self.assertIn("ArgosSave=", body)
        self.assertIn("OldSave=", body)
        # el resto de secciones sigue igual
        self.assertIn("window/size/viewport_width=1152", new)
        self.assertTrue(new.endswith("\n"))

    def test_creates_section_when_missing(self):
        new, already = _register(BASE_MINIMAL)
        self.assertFalse(already)
        self.assertIn("[autoload]", new)
        self.assertLess(new.index("[application]"), new.index("[autoload]"))
        body = new.split("[autoload]", 1)[1]
        # forma parseable por Godot: header, línea en blanco, clave
        self.assertRegex(body, r"\n\nArgosSave=")
        self.assertTrue(new.endswith('ArgosSave="*res://autoload/argos_save.gd"\n'))
        self.assertEqual(new.count("ArgosSave="), 1)

    def test_creates_section_in_file_without_any_section(self):
        new, already = _register("config_version=5\n")
        self.assertFalse(already)
        self.assertIn("\n[autoload]\n", new)
        self.assertTrue(new.endswith('ArgosSave="*res://autoload/argos_save.gd"\n'))
        self.assertEqual(new.count("ArgosSave="), 1)

    def test_autoload_section_last_in_file(self):
        text = 'config_version=5\n\n[autoload]\n\nOldSave="*res://old.gd"\n'
        new, already = _register(text)
        self.assertFalse(already)
        self.assertEqual(new.count("ArgosSave="), 1)
        self.assertLess(new.index("OldSave="), new.index("ArgosSave="))
        self.assertTrue(new.endswith('ArgosSave="*res://autoload/argos_save.gd"\n'))

    def test_existing_entry_left_untouched_even_with_other_value(self):
        text = 'config_version=5\n\n[autoload]\n\nArgosSave="*res://other.gd"\n'
        new, already = _register(text)
        self.assertTrue(already)
        self.assertEqual(text, new)
        self.assertEqual(new.count("ArgosSave="), 1)

    def test_register_twice_is_idempotent(self):
        new1, already1 = _register(BASE_MINIMAL)
        self.assertFalse(already1)
        new2, already2 = _register(new1)
        self.assertTrue(already2)
        self.assertEqual(new1, new2)
        self.assertEqual(new2.count("ArgosSave="), 1)


class AutoloadTemplate(unittest.TestCase):
    """La plantilla gd contiene la API pedida, y solo ahí lo extra."""

    def _gd(self, mode, encrypted):
        return argos_save.autoload_gd(mode, encrypted)

    def test_core_api_in_every_mode(self):
        markers = (
            "extends Node",
            "func save_slot(slot: int, data: Dictionary) -> bool:",
            "func load_slot(slot: int) -> Dictionary:",
            "func has_slot(slot: int) -> bool:",
            "func delete_slot(slot: int) -> bool:",
            "func list_slots() -> Array[int]:",
            "func save_settings(data: Dictionary) -> bool:",
            "func load_settings() -> Dictionary:",
            "const SAVE_VERSION := 1",
            'const SAVE_DIR := "user://argos_save/"',
            '"slot_%d.cfg" % slot',
            "OFUSCACIÓN, NO SEGURIDAD",
            "const _PASSPHRASE :=",
        )
        for mode in argos_save.MODES:
            for enc in (False, True):
                gd = self._gd(mode, enc)
                for m in markers:
                    self.assertIn(m, gd, "%s/%s: falta %r" % (mode, enc, m))
                self.assertIn('const MODE := "%s"' % mode, gd)
                self.assertIn("const ENCRYPTED := %s" %
                              ("true" if enc else "false"), gd)
                self.assertIn("argos-save-v1-" + mode, gd)

    def test_autosave_api_only_in_autosave_mode(self):
        auto = self._gd("autosave", False)
        self.assertIn("func autosave(data: Dictionary, slot: int = 0) -> bool:",
                      auto)
        self.assertIn("signal autosaved(slot: int)", auto)
        self.assertIn("autosaved.emit(slot)", auto)
        for other in ("slots", "settings"):
            gd = self._gd(other, False)
            self.assertNotIn("func autosave(", gd)
            self.assertNotIn("signal autosaved", gd)

    def test_encrypted_uses_configfile_pass_api(self):
        for mode in argos_save.MODES:
            gd = self._gd(mode, True)
            self.assertIn("save_encrypted_pass", gd)
            self.assertIn("load_encrypted_pass", gd)

    def test_probe_template(self):
        gd = argos_save.probe_gd()
        for m in ("extends SceneTree", "ARGOS_SAVE_PROBE ",
                  "save_slot(", "load_slot(", "delete_slot(",
                  'preload("res://autoload/argos_save.gd")'):
            self.assertIn(m, gd)


class Install(unittest.TestCase):
    """install() crea el archivo, registra, y dos pasadas no duplican."""

    def _mkproj(self, text=BASE_MINIMAL):
        td = tempfile.mkdtemp(prefix="argos_save_test_")
        self.addCleanup(shutil.rmtree, td, ignore_errors=True)
        proj = pathlib.Path(td)
        (proj / "project.godot").write_text(text, encoding="utf-8")
        return proj

    def test_install_creates_and_registers(self):
        proj = self._mkproj()
        out, rc = argos_save.install(proj, "slots", False)
        self.assertEqual(rc, 0)
        self.assertEqual(
            set(out),
            {"ok", "autoload", "script", "mode", "encrypted", "registered"})
        self.assertTrue(out["ok"])
        self.assertTrue(out["registered"])
        self.assertEqual(out["autoload"], "ArgosSave")
        self.assertEqual(out["script"], "res://autoload/argos_save.gd")
        self.assertEqual(out["mode"], "slots")
        self.assertFalse(out["encrypted"])
        gd = proj / "autoload" / "argos_save.gd"
        self.assertTrue(gd.is_file())
        pg = (proj / "project.godot").read_text(encoding="utf-8")
        self.assertIn('ArgosSave="*res://autoload/argos_save.gd"', pg)
        self.assertEqual(pg.count("ArgosSave="), 1)

    def test_install_twice_project_godot_identical(self):
        proj = self._mkproj()
        argos_save.install(proj, "slots", False)
        pg = proj / "project.godot"
        first = pg.read_bytes()
        out, rc = argos_save.install(proj, "slots", False)
        self.assertEqual(rc, 0)
        self.assertTrue(out["registered"])
        self.assertEqual(first, pg.read_bytes())

    def test_install_registers_in_project_with_existing_autoloads(self):
        proj = self._mkproj(BASE_WITH_SECTION)
        argos_save.install(proj, "autosave", True)
        pg = (proj / "project.godot").read_text(encoding="utf-8")
        self.assertEqual(pg.count("ArgosSave="), 1)
        self.assertIn('OldSave="*res://old.gd"', pg)
        gd = (proj / "autoload" / "argos_save.gd").read_text(encoding="utf-8")
        self.assertIn("signal autosaved(slot: int)", gd)
        self.assertIn("const ENCRYPTED := true", gd)

    def test_install_missing_project_fails_loud(self):
        out, rc = argos_save.install(pathlib.Path(tempfile.gettempdir()) /
                                     "argos_save_no_such_proj_xyz", "slots", False)
        self.assertEqual(rc, 1)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error"], "no_project")


@unittest.skipUnless(os.environ.get("ARGOS_SAVE_SMOKE") == "1",
                     "smoke con godot real: ARGOS_SAVE_SMOKE=1")
class GodotProbeSmoke(unittest.TestCase):
    """Smoke opcional: install + probe headless para cada modo."""

    def test_install_and_probe_all_modes(self):
        combos = [("slots", False), ("autosave", True), ("settings", False)]
        for mode, encrypted in combos:
            with self.subTest(mode=mode, encrypted=encrypted):
                td = tempfile.mkdtemp(prefix="argos_save_smoke_")
                try:
                    proj = pathlib.Path(td)
                    (proj / "project.godot").write_text(
                        'config_version=5\n\n[application]\n\n'
                        'config/name="ArgosSaveSmoke%d"\n' % int(encrypted),
                        encoding="utf-8")
                    out, rc = argos_save.install(proj, mode, encrypted)
                    self.assertEqual(rc, 0, json.dumps(out))
                    res, prc = argos_save.probe(proj)
                    self.assertEqual(prc, 0, json.dumps(res))
                    self.assertTrue(res.get("ok"))
                    self.assertEqual(res.get("mode"), mode)
                    self.assertEqual(bool(res.get("encrypted")), encrypted)
                    # el probe limpia su script temporal
                    self.assertFalse((proj / ".argos_save_probe.gd").exists())
                finally:
                    shutil.rmtree(td, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
