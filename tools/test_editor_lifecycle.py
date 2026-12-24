#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Editor start/stop is not Windows-only: alive/stop use os.kill off Windows."""
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import argos_editor  # noqa: E402


class EditorLifecycleTest(unittest.TestCase):
    def test_default_godot_is_cross_platform(self):
        binary = argos_editor.default_godot_executable()
        if os.name == "nt":
            self.assertTrue(binary.lower().endswith(".exe"))
        else:
            # Linux: "~/.local/bin/godot" si existe y es ejecutable; si no "godot"
            local = os.path.expanduser("~/.local/bin/godot")
            if os.path.isfile(local) and os.access(local, os.X_OK):
                self.assertEqual(binary, local)
            else:
                self.assertEqual(binary, "godot")

    def test_dead_pid_is_not_alive(self):
        self.assertFalse(argos_editor._alive(0))
        self.assertFalse(argos_editor._alive(-1))
        self.assertFalse(argos_editor._alive(True))  # bool must not count as 1
        self.assertFalse(argos_editor._alive(2 ** 30))

    def test_stop_recorded_pid(self):
        proj = pathlib.Path(tempfile.mkdtemp(prefix="argos_editor_"))
        base = proj / ".argos"
        base.mkdir()
        kwargs = {}
        if os.name != "nt":
            kwargs["start_new_session"] = True
        # F4 (auditoria ciclo 2): stop solo mata si el pid "parece Godot".
        # El argv lleva "godot" para modelar el cmdline de un editor real.
        proc = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)", "godot"],
            **kwargs,
        )
        (base / "editor.pid").write_text(str(proc.pid), encoding="utf-8")
        try:
            self.assertTrue(argos_editor._alive(proc.pid))
            rc = argos_editor.cmd_stop(type("A", (), {"project": str(proj)})())
            self.assertEqual(rc, 0)
            proc.wait(timeout=5)
            self.assertFalse(argos_editor._alive(proc.pid))
            self.assertFalse((base / "editor.pid").exists())
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
            shutil.rmtree(proj, ignore_errors=True)

    def test_stop_does_not_kill_foreign_pid(self):
        """F4: un editor.pid reciclado (proceso que no es Godot) no se mata."""
        proj = pathlib.Path(tempfile.mkdtemp(prefix="argos_foreign_"))
        base = proj / ".argos"
        base.mkdir()
        kwargs = {}
        if os.name != "nt":
            kwargs["start_new_session"] = True
        proc = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            **kwargs,
        )
        (base / "editor.pid").write_text(str(proc.pid), encoding="utf-8")
        try:
            self.assertTrue(argos_editor._alive(proc.pid))
            rc = argos_editor.cmd_stop(type("A", (), {"project": str(proj)})())
            self.assertEqual(rc, 0)
            time.sleep(0.3)
            self.assertTrue(argos_editor._alive(proc.pid))  # NO se mató
            self.assertFalse((base / "editor.pid").exists())  # pid file sí se limpió
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
            shutil.rmtree(proj, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
