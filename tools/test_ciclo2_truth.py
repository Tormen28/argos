#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests ciclo 2 (auditoria): F2 record PATH, F3 parse-error MCP, F4 pid guard."""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import argos_editor  # noqa: E402
import argos_record  # noqa: E402


class Ciclo2TruthTest(unittest.TestCase):
    def test_f4_looks_like_godot(self):
        # El propio proceso de test es python, no godot.
        self.assertFalse(argos_editor._looks_like_godot(os.getpid()))

    def test_f2_godot_exists(self):
        self.assertFalse(argos_record._godot_exists("/no/existe/godot-xyz"))
        bare = "godot"
        expected = pathlib.Path(bare).exists() or bool(shutil.which(bare))
        self.assertEqual(argos_record._godot_exists(bare), expected)
        real = shutil.which("godot") or os.path.expanduser("~/.local/bin/godot")
        if os.path.isfile(real):
            self.assertTrue(argos_record._godot_exists(real))

    def test_f3_parse_error_responds(self):
        mcp = HERE / "argos_mcp.py"
        line1 = '{"jsonrpc":"2.0","id":7,"method":"tools/list"'  # malformado
        line2 = '{"jsonrpc":"2.0","id":8,"method":"ping"}'
        r = subprocess.run(
            [sys.executable, str(mcp)],
            input=line1 + "\n" + line2 + "\n",
            capture_output=True, text=True, timeout=25,
            env={**os.environ, "ARGOS_PROJECT": ""},
        )
        outs = [json.loads(x) for x in (r.stdout or "").strip().splitlines() if x.strip()]
        errs = [o for o in outs if o.get("id") == 7 and (o.get("error") or {}).get("code") == -32700]
        pings = [o for o in outs if o.get("id") == 8 and "result" in o]
        self.assertEqual(len(errs), 1, outs)
        self.assertEqual(len(pings), 1, outs)


if __name__ == "__main__":
    unittest.main(verbosity=2)
