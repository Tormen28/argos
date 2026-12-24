#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_tests.py — unittest del pack argos_tests (scaffold + parser + exit honesto).

Hermetico: NO invoca godot. La salida del runner se simula con texto fijo
(incluida la trampa del exit 0 de godot --headless) y cmd_run se prueba con
run_godot mockeado. La validacion real con godot 4.8 headless es el procedure
del pack: scratch pack-tests-proj → scaffold → run verde → romper a proposito
→ run rojo (ok:false) → restaurar.

Ejecutar (stdlib puro):
  python tools/test_tests.py
"""
import contextlib
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import argos_tests  # noqa: E402


# ------------------------------ helpers -------------------------------------

def _main_quiet(argv):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return argos_tests.main(argv)


def _make_project(root) -> pathlib.Path:
    proj = pathlib.Path(root) / "proj"
    proj.mkdir(parents=True, exist_ok=True)
    (proj / "project.godot").write_text("config_version=5\n", encoding="utf-8")
    return proj


# ------------------------- salida simulada del runner ----------------------

GREEN_RAW = (
    "Godot Engine v4.8.stable.official\n"
    "PASS test_smoke.gd.test_aritmetica\n"
    "PASS test_smoke.gd.test_string_format\n"
    "PASS test_smoke.gd.test_array_sort\n"
    'ARGOS_TESTS {"ok":true,"total":3,"passed":3,"failed":0,"failures":[]}\n'
)

RED_RAW = (
    "PASS test_smoke.gd.test_aritmetica\n"
    "FAIL test_smoke.gd.test_string_format (no retorno true: assert o error runtime)\n"
    'ARGOS_TESTS {"ok":false,"total":2,"passed":1,"failed":1,'
    '"failures":["test_smoke.gd.test_string_format (no retorno true: assert o error runtime)"]}\n'
)

# TRAMPA: godot exit 0 pese al FAIL — el resumen (no el exit) manda.
TRAP_RAW = (
    "\x1b[31mSCRIPT ERROR: Assertion failed: 2 + 2 debe dar 4\x1b[0m\n"
    "   at: test_roto (res://tests/test_roto.gd:5)\n"
    "PASS test_smoke.gd.test_ok\n"
    'ARGOS_TESTS {"ok":false,"total":1,"passed":1,"failed":0,"failures":[]}\n'
)


class ParseTests(unittest.TestCase):
    def test_json_verde_manda(self):
        r = argos_tests.parse_output(GREEN_RAW)
        self.assertTrue(r["ok"])
        self.assertEqual((r["total"], r["passed"], r["failed"]), (3, 3, 0))
        self.assertEqual(r["failures"], [])

    def test_json_rojo_con_failures(self):
        r = argos_tests.parse_output(RED_RAW)
        self.assertFalse(r["ok"])
        self.assertEqual(r["failed"], 1)
        self.assertEqual(len(r["failures"]), 1)
        self.assertIn("test_string_format", r["failures"][0])

    def test_json_gana_con_ruido_ansi_y_stderr(self):
        r = argos_tests.parse_output(TRAP_RAW)
        self.assertFalse(r["ok"])  # el JSON dice rojo aunque haya 1 PASS y 0 FAIL
        self.assertEqual(r["total"], 1)

    def test_fallback_solo_lineas(self):
        r = argos_tests.parse_output("PASS a.gd.test_a\nFAIL b.gd.test_b (motivo)\n")
        self.assertFalse(r["ok"])
        self.assertEqual((r["total"], r["passed"], r["failed"]), (2, 1, 1))
        self.assertEqual(r["failures"], ["FAIL b.gd.test_b (motivo)"])

    def test_salida_vacia_es_roja(self):
        r = argos_tests.parse_output("")
        self.assertFalse(r["ok"])
        self.assertTrue(r["failures"])
        self.assertIn("sin resumen", r["failures"][0])

    def test_json_roto_cae_a_lineas(self):
        r = argos_tests.parse_output("ARGOS_TESTS {esto no es json}\nPASS a.gd.test_a\n")
        self.assertTrue(r["ok"])
        self.assertEqual((r["total"], r["passed"]), (1, 1))


class VerdictTests(unittest.TestCase):
    @staticmethod
    def _summary(ok, total, passed=0, failed=0, failures=None):
        return {"ok": ok, "total": total, "passed": passed, "failed": failed,
                "failures": failures or []}

    def test_trampa_exit0_con_rojo(self):
        r = argos_tests.verdict(self._summary(False, 2, 1, 1, ["x"]), godot_exit=0)
        self.assertFalse(r["ok"])  # godot dijo 0; el resumen manda

    def test_verde_coherente(self):
        r = argos_tests.verdict(self._summary(True, 3, 3), godot_exit=0)
        self.assertTrue(r["ok"])

    def test_falso_verde_0_tests(self):
        r = argos_tests.verdict(self._summary(True, 0), godot_exit=0)
        self.assertFalse(r["ok"])
        self.assertIn("falso verde", r["failures"][-1])

    def test_resumen_verde_con_exit_rojo(self):
        r = argos_tests.verdict(self._summary(True, 2, 2), godot_exit=1)
        self.assertFalse(r["ok"])
        self.assertIn("godot exit 1", r["failures"][-1])

    def test_rojo_con_exit_rojo_sin_nota_extra(self):
        r = argos_tests.verdict(self._summary(False, 1, 0, 1, ["f"]), godot_exit=1)
        self.assertFalse(r["ok"])
        self.assertEqual(r["failures"], ["f"])


class ScaffoldTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.proj = _make_project(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_crea_estructura(self):
        rc = _main_quiet(["scaffold", str(self.proj)])
        self.assertEqual(rc, 0)
        runner = (self.proj / "tests" / "run_tests.gd").read_text(encoding="utf-8")
        smoke = (self.proj / "tests" / "test_smoke.gd").read_text(encoding="utf-8")
        self.assertIn("extends SceneTree", runner)
        self.assertIn("func _initialize", runner)
        self.assertIn("ARGOS_TESTS", runner)
        self.assertIn("quit(0 if ok else 1)", runner)
        self.assertIn(".match(", runner)                # discovery por patron
        self.assertIn("get_script_method_list", runner)  # solo funciones test_*
        self.assertIn("extends RefCounted", smoke)
        self.assertIn("-> bool", smoke)
        self.assertIn("assert(", smoke)
        self.assertTrue(smoke.rstrip().endswith("return true"))
        self.assertTrue((self.proj / "tests" / "README.md").exists())

    def test_idempotente_sin_force_no_pisa(self):
        _main_quiet(["scaffold", str(self.proj)])
        smoke = self.proj / "tests" / "test_smoke.gd"
        smoke.write_text("# TOCADO A MANO\n", encoding="utf-8")
        _main_quiet(["scaffold", str(self.proj)])
        self.assertEqual(smoke.read_text(encoding="utf-8"), "# TOCADO A MANO\n")

    def test_force_pisa(self):
        _main_quiet(["scaffold", str(self.proj)])
        smoke = self.proj / "tests" / "test_smoke.gd"
        smoke.write_text("# TOCADO A MANO\n", encoding="utf-8")
        _main_quiet(["scaffold", str(self.proj), "--force"])
        self.assertEqual(smoke.read_text(encoding="utf-8"), argos_tests.SMOKE_GD)

    def test_rechaza_dir_sin_project_godot(self):
        other = pathlib.Path(self._tmp.name) / "nope"
        other.mkdir()
        with self.assertRaises(SystemExit) as cm:
            _main_quiet(["scaffold", str(other)])
        self.assertEqual(cm.exception.code, 2)


class RunCommandTests(unittest.TestCase):
    """cmd_run con run_godot mockeado: valida invocacion, JSON y exit honesto."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.proj = _make_project(self._tmp.name)
        _main_quiet(["scaffold", str(self.proj)])
        self._orig = argos_tests.run_godot

    def tearDown(self):
        argos_tests.run_godot = self._orig
        self._tmp.cleanup()

    def _mock(self, raw, rc):
        captured = {}

        def fake(cmd, timeout, env=None):
            captured["cmd"], captured["timeout"], captured["env"] = cmd, timeout, env
            return raw, rc

        argos_tests.run_godot = fake
        return captured

    def _run(self, argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            rc = argos_tests.main(argv)
        return rc, json.loads(out.getvalue().strip().splitlines()[-1])

    def test_verde_exit0(self):
        cap = self._mock(GREEN_RAW, 0)
        rc, data = self._run(["run", str(self.proj), "--pattern", "test_extra.gd"])
        self.assertEqual(rc, 0)
        self.assertTrue(data["ok"])
        self.assertGreaterEqual(data["passed"], 1)
        self.assertEqual(set(data), {"ok", "total", "passed", "failed", "failures"})
        # invocacion: --script al runner, patron como user arg y env
        self.assertIn("res://tests/run_tests.gd", cap["cmd"])
        self.assertIn("--headless", cap["cmd"])
        self.assertEqual(cap["cmd"][cap["cmd"].index("--pattern") + 1], "test_extra.gd")
        self.assertEqual(cap["env"]["ARGOS_TESTS_PATTERN"], "test_extra.gd")
        self.assertEqual(cap["timeout"], argos_tests.DEFAULT_TIMEOUT)

    def test_trampa_exit0_devuelve_rojo(self):
        self._mock(TRAP_RAW, 0)
        rc, data = self._run(["run", str(self.proj)])
        self.assertEqual(rc, 1)
        self.assertFalse(data["ok"])  # godot exit 0 NO lava el rojo del resumen

    def test_timeout_es_rojo(self):
        def hang(cmd, timeout, env=None):
            raise subprocess.TimeoutExpired(cmd, timeout)

        argos_tests.run_godot = hang
        rc, data = self._run(["run", str(self.proj), "--timeout", "5"])
        self.assertEqual(rc, 1)
        self.assertFalse(data["ok"])
        self.assertIn("timeout", data["failures"][0])

    def test_sin_runner_es_error_de_uso(self):
        proj2 = _make_project(pathlib.Path(self._tmp.name) / "otro")
        with self.assertRaises(SystemExit) as cm:
            _main_quiet(["run", str(proj2)])
        self.assertEqual(cm.exception.code, 2)

    def test_sin_project_godot_es_error_de_uso(self):
        empty = pathlib.Path(self._tmp.name) / "vacio"
        empty.mkdir()
        with self.assertRaises(SystemExit) as cm:
            _main_quiet(["run", str(empty)])
        self.assertEqual(cm.exception.code, 2)


class ArgparseTests(unittest.TestCase):
    def test_help_lista_subcomandos(self):
        out = io.StringIO()
        with self.assertRaises(SystemExit) as cm:
            with contextlib.redirect_stdout(out):
                argos_tests.main(["--help"])
        self.assertEqual(cm.exception.code, 0)
        for word in ("scaffold", "run"):
            self.assertIn(word, out.getvalue())

    def test_help_de_run_expone_sus_flags(self):
        out = io.StringIO()
        with self.assertRaises(SystemExit) as cm:
            with contextlib.redirect_stdout(out):
                argos_tests.main(["run", "--help"])
        self.assertEqual(cm.exception.code, 0)
        for word in ("--pattern", "--timeout", "project"):
            self.assertIn(word, out.getvalue())

    def test_sin_subcomando_es_error(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                argos_tests.main([])
        self.assertEqual(cm.exception.code, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
