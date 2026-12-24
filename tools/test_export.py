#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_export.py — unittest de argos_export (cfg merge + parseo + targets).

Corre: python3 tools/test_export.py  (o -v para detalle)

Cubre:
  - generación de export_presets.cfg desde cero (linux/web/windows)
  - añadir SIN pisar presets ajenos y SIN duplicar el propio (update in place)
  - parseo simple de secciones / campos (formato INI de Godot)
  - target inválido rechazado (argparse exit 2)
  - run: chequeos tempranos honestos (sin cfg / preset inexistente)
  - run: contrato real con godot (si falta, ok:false con exit+tail; si ok,
    artefacto existe con tamaño > 0) — solo si hay binario godot disponible.

No requiere plantillas de exportación: el caso "sin templates" se valida con
el contrato (ok:false + error_code), no con un export exitoso.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import argos_export as ax  # noqa: E402

HAVE_GODOT = bool(shutil.which(ax.GODOT))

FOREIGN_CFG = """[preset.0]

name="Mi Demo"
platform="Linux"
runnable=true
advanced_options=false
dedicated_server=false
custom_features="demo"
export_filter="all_resources"
export_path="build/linux/mi_demo.x86_64"
include_filter=""
exclude_filter=""

[preset.0.options]

custom_features="demo"
binary_format/embed_pck=false
"""


class ExportPresetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="argos_export_test_")
        self.addCleanup(tmp.cleanup)
        self.tmp = pathlib.Path(tmp.name)

    # ------------------------------------------------------------- helpers --

    def make_project(self, name: str = "Pack Test") -> pathlib.Path:
        d = self.tmp / "proj"
        d.mkdir()
        (d / "project.godot").write_text(
            "config_version=5\n\n[application]\n\n"
            f'config/name="{name}"\n'
            'run/main_scene="res://main.tscn"\n'
            'config/features=PackedStringArray("4.8")\n',
            encoding="utf-8")
        return d

    def run_cli(self, *argv):
        """Ejecuta ax.main(argv) capturando el JSON de stdout → (exit, data)."""
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = ax.main(list(argv))
        return rc, json.loads(buf.getvalue())

    def cfg_sections(self, proj: pathlib.Path):
        text = (proj / ax.CFG_NAME).read_text(encoding="utf-8")
        return ax.split_sections(text), ax.scan_presets(ax.split_sections(text)), text

    # ---------------------------------------------------------------- tests --

    def test_preset_from_scratch_linux(self):
        proj = self.make_project("Pack Test")
        rc, data = self.run_cli(str(proj), "preset", "--target", "linux")
        self.assertEqual(rc, 0)
        self.assertTrue(data["ok"])
        self.assertEqual(data["preset"], "Linux")
        # stem sanitizado: "Pack Test" -> "Pack_Test"
        self.assertEqual(data["export_path"], "build/linux/Pack_Test.x86_64")
        self.assertTrue((proj / ax.CFG_NAME).is_file())

        sections, presets, _ = self.cfg_sections(proj)
        self.assertEqual(len(presets), 1)
        self.assertEqual(presets[0]["name"], "Linux")
        self.assertEqual(presets[0]["platform"], "Linux")
        lines = sections[presets[0]["pos"]][1]
        self.assertEqual(ax.section_field(lines, "runnable"), "true")
        self.assertEqual(ax.section_field(lines, "export_filter"), "all_resources")
        self.assertEqual(ax.section_field(lines, "export_path"),
                         "build/linux/Pack_Test.x86_64")
        # options con embed_pck=true (artefacto único)
        opts = sections[ax.options_pos(sections, 0)][1]
        self.assertEqual(ax.section_field(opts, "binary_format/embed_pck"), "true")

    def test_preset_web_thread_support_off(self):
        proj = self.make_project()
        rc, data = self.run_cli(str(proj), "preset", "--target", "web")
        self.assertEqual(rc, 0)
        self.assertEqual(data["preset"], "Web")
        self.assertEqual(data["export_path"], "build/web/Pack_Test.html")
        sections, presets, _ = self.cfg_sections(proj)
        self.assertEqual(presets[0]["platform"], "Web")
        opts = sections[ax.options_pos(sections, 0)][1]
        # web simple: single-threaded, sin COOP/COEP
        self.assertEqual(ax.section_field(opts, "variant/thread_support"), "false")

    def test_preset_windows(self):
        proj = self.make_project()
        rc, data = self.run_cli(str(proj), "preset", "--target", "windows")
        self.assertEqual(rc, 0)
        self.assertEqual(data["preset"], "Windows Desktop")
        self.assertEqual(data["export_path"], "build/windows/Pack_Test.exe")
        sections, presets, _ = self.cfg_sections(proj)
        self.assertEqual(presets[0]["platform"], "Windows Desktop")

    def test_preset_adds_without_touching_foreign(self):
        proj = self.make_project()
        (proj / ax.CFG_NAME).write_text(FOREIGN_CFG, encoding="utf-8")

        rc, data = self.run_cli(str(proj), "preset", "--target", "linux")
        self.assertEqual(rc, 0)
        sections, presets, _ = self.cfg_sections(proj)
        self.assertEqual(len(presets), 2)

        # el ajeno queda INTACTO en su mismo índice y con sus campos
        foreign = presets[0]
        self.assertEqual(foreign["name"], "Mi Demo")
        self.assertEqual(foreign["index"], 0)
        foreign_opts = sections[ax.options_pos(sections, 0)][1]
        self.assertEqual(ax.section_field(foreign_opts, "binary_format/embed_pck"), "false")
        self.assertIn('custom_features="demo"', "\n".join(foreign_opts))

        # el nuestro se añade en el siguiente índice libre
        self.assertEqual(presets[1]["name"], "Linux")
        self.assertEqual(presets[1]["index"], 1)

    def test_preset_no_duplicate_and_updates_in_place(self):
        proj = self.make_project()
        rc1, d1 = self.run_cli(str(proj), "preset", "--target", "linux")
        rc2, d2 = self.run_cli(str(proj), "preset", "--target", "linux")
        self.assertTrue(d1["ok"] and d2["ok"])
        self.assertFalse(d1["updated"])
        self.assertTrue(d2["updated"])  # segunda vez = update, no duplica
        self.assertEqual(d1["index"], d2["index"])

        sections, presets, _ = self.cfg_sections(proj)
        self.assertEqual(len(presets), 1)
        self.assertEqual(ax.options_pos(sections, 0), 1)  # 0: preset, 1: options

        # añadir web no duplica linux
        self.run_cli(str(proj), "preset", "--target", "web")
        _, presets, _ = self.cfg_sections(proj)
        self.assertEqual([p["name"] for p in presets], ["Linux", "Web"])

    def test_parse_sections_and_fields(self):
        text = (
            "; comentario de preámbulo\n"
            "\n[preset.0]\n\n"
            'name="Linux"\n'
            "runnable=true\n"
            "binary_format/embed_pck=false\n"
            "\n[preset.0.options]\n\n"
            "variant/thread_support=false\n"
        )
        sections = ax.split_sections(text)
        headers = [h for h, _ in sections]
        self.assertEqual(headers, [None, "preset.0", "preset.0.options"])
        self.assertIn("; comentario de preámbulo", sections[0][1])
        self.assertEqual(ax.section_field(sections[1][1], "name"), "Linux")
        # valor sin comillas se devuelve tal cual
        self.assertEqual(ax.section_field(sections[1][1], "runnable"), "true")
        self.assertIsNone(ax.section_field(sections[2][1], "name"))

        self.assertEqual(ax.split_sections(""), [])

    def test_invalid_target_rejected(self):
        proj = self.make_project()
        proc = subprocess.run(
            [sys.executable, str(HERE / "argos_export.py"), str(proj),
             "preset", "--target", "macos"],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)  # argparse choices
        self.assertIn("invalid choice", proc.stderr)
        self.assertFalse((proj / ax.CFG_NAME).exists())  # no escribió nada

    def test_preset_requires_project_godot(self):
        empty = self.tmp / "empty"
        empty.mkdir()
        rc, data = self.run_cli(str(empty), "preset", "--target", "linux")
        self.assertEqual(rc, 1)
        self.assertFalse(data["ok"])
        self.assertEqual(data["error"], "no_project")

    def test_run_without_cfg_fails_early(self):
        proj = self.make_project()
        rc, data = self.run_cli(str(proj), "run", "--preset", "Linux")
        self.assertEqual(rc, 1)
        self.assertFalse(data["ok"])
        self.assertEqual(data["error"], "no_presets_cfg")

    def test_run_unknown_preset_fails_early(self):
        proj = self.make_project()
        self.run_cli(str(proj), "preset", "--target", "linux")
        rc, data = self.run_cli(str(proj), "run", "--preset", "No Existe")
        self.assertEqual(rc, 1)
        self.assertFalse(data["ok"])
        self.assertEqual(data["error"], "no_preset")
        self.assertIn("Linux", data["available"])

    def test_classify_failure_locale_invariant(self):
        # español (locale de esta máquina): ruta con export_templates/
        es = ("ERROR: Cannot export project with preset \"Linux\" due to "
              "configuration errors:\nNo se encontró una plantilla de exportación "
              "en la ruta:\n/home/x/.local/share/godot/export_templates/4.8.stable/"
              "linux_release.x86_64")
        self.assertEqual(ax.classify_failure(es)[0], "no_templates")
        # inglés clásico
        en = "ERROR: No export template found at the expected path."
        self.assertEqual(ax.classify_failure(en)[0], "no_templates")
        # wording real de godot 4.8 para preset inválido
        preset_err = "ERROR: Invalid export preset name: No Existe."
        self.assertEqual(ax.classify_failure(preset_err)[0], "no_preset")
        # fallo genérico: sin código específico
        self.assertEqual(ax.classify_failure("ERROR: boom"), (None, None))

    @unittest.skipUnless(HAVE_GODOT, "requiere binario godot")
    def test_run_honest_contract_with_godot(self):
        """Contrato: ok:false → exit+tail reales; ok:true → artefacto con tamaño.

        No asume plantillas instaladas: en esta máquina (4.8 sin templates) el
        export debe fallar con error_code="no_templates".
        """
        proj = self.make_project("Run Contract")
        rc, data = self.run_cli(str(proj), "preset", "--target", "linux")
        self.assertTrue(data["ok"])
        rc, data = self.run_cli(str(proj), "run", "--preset", "Linux",
                                "--timeout", "180")
        self.assertEqual(rc, 0 if data["ok"] else 1)
        if not data["ok"]:
            self.assertIn("exit", data)
            self.assertNotEqual(data["exit"], 0)
            self.assertTrue(data.get("tail"))
            self.assertIn(data.get("error_code", "godot_failed"),
                          ("no_templates", "godot_failed"))
        else:
            p = pathlib.Path(data["path"])
            self.assertTrue(p.is_file())
            self.assertGreater(data["size_bytes"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
