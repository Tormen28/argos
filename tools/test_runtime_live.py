#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_runtime_live.py — Tanda 3: runtime.errors + runtime.input.

Unit-tests (corren siempre, sin editor ni juego):
  - CLI: MAP con rt-errors/rt-input y make_message arma el payload correcto.
  - MCP: TOOLS incluye argos_runtime_errors/argos_runtime_input con schema
    y coherente con EXPECTED_TOOLS del selftest (35).
  - GDScript: firmas EXACTAS del Logger (4.8, verificadas contra ClassDB),
    gate dev-only, ring de 200, rutas disjuntas de input.
  - Ring buffer: espejo Python del contrato documentado de RingLog.gd
    (FIFO + tope CAP + filtro since_ms), con CAP extraido del .gd real.
    NOTA: es un espejo del CONTRATO, no ejecuta el GDScript; la verdad
    final del ring se valida en vivo (LiveRuntimeTest) contra el juego.

Live-tests (opt-in: solo corren con ARGOS_T3_LIVE=<dir del proyecto> y un
juego ARGOS en ejecucion; en el suite normal se SKIPpean solos):
  rt-ping / rt-errors (entries+kinds+clear+since_ms) / rt-input (down, up,
  tap evento, mouse, accion desconocida). Si el proyecto tiene el probe
  [T3] cargado, valida ademas que el input inyectado LLEGO al juego.

Uso live: arranca el juego headless en <proj>, luego
  ARGOS_T3_LIVE=<proj> python3 -m unittest tools.test_runtime_live -v
"""
import json
import os
import pathlib
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RUNTIME_GD = os.path.join(ROOT, "argos", "addons", "argos", "argos_runtime.gd")
SELFTEST = os.path.join(HERE, "argos_mcp_selftest.py")

sys.path.insert(0, HERE)
import argos_cli  # noqa: E402
import argos_mcp as m  # noqa: E402

LIVE_PROJECT = os.environ.get("ARGOS_T3_LIVE", "")


# --------------------------------------------------------------------------
# CLI: MAP + make_message
# --------------------------------------------------------------------------
class CliMapTest(unittest.TestCase):
    def test_map_has_new_runtime_commands(self):
        self.assertEqual(argos_cli.MAP.get("rt-errors"), "runtime.errors")
        self.assertEqual(argos_cli.MAP.get("rt-input"), "runtime.input")
        for legacy in ("rt-ping", "rt-info", "rt-capture"):
            self.assertIn(legacy, argos_cli.MAP)

    def test_make_message_rt_errors(self):
        msg = argos_cli.make_message("rt-errors", [])
        self.assertEqual(msg["action"], "runtime.errors")
        self.assertNotIn("clear", msg)
        msg = argos_cli.make_message("rt-errors", ["clear"])
        self.assertTrue(msg["clear"])
        msg = argos_cli.make_message("rt-errors", ["since_ms=123", "clear=false"])
        self.assertEqual(msg["since_ms"], 123)
        self.assertFalse(msg["clear"])

    def test_make_message_rt_input_kv(self):
        msg = argos_cli.make_message(
            "rt-input",
            ["action=ui_accept", "mode=tap", "event_as_action=true",
             "strength=0.5", "frames=3"],
        )
        # wire: action_name ('action' del sobre = nombre del RPC)
        self.assertEqual(msg["action"], "runtime.input")
        self.assertEqual(msg["action_name"], "ui_accept")
        self.assertEqual(msg["mode"], "tap")
        self.assertTrue(msg["event_as_action"])
        self.assertEqual(msg["strength"], 0.5)
        self.assertEqual(msg["frames"], 3)

    def test_make_message_rt_input_bare_action_and_mouse(self):
        msg = argos_cli.make_message("rt-input", ["ui_accept"])
        self.assertEqual(msg["action"], "runtime.input")
        self.assertEqual(msg["action_name"], "ui_accept")
        msg = argos_cli.make_message("rt-input", ["mode=mouse", "pos=10,20", "button=1"])
        self.assertEqual(msg["mode"], "mouse")
        self.assertEqual(msg["pos"], [10.0, 20.0])
        self.assertEqual(msg["button"], 1)
        with self.assertRaises(ValueError):
            argos_cli.make_message("rt-input", ["pos=10"])


# --------------------------------------------------------------------------
# MCP: TOOLS + coherencia con el selftest
# --------------------------------------------------------------------------
class McpToolsTest(unittest.TestCase):
    NEW = ("argos_runtime_errors", "argos_runtime_input")

    def test_tools_listed_with_schema(self):
        by_name = {t["name"]: t for t in m.TOOLS}
        for name in self.NEW:
            self.assertIn(name, by_name)
        err = by_name["argos_runtime_errors"]["inputSchema"]["properties"]
        self.assertIn("clear", err)
        self.assertIn("since_ms", err)
        inp = by_name["argos_runtime_input"]["inputSchema"]["properties"]
        self.assertEqual(inp["mode"]["enum"], ["down", "up", "tap", "mouse"])
        for prop in ("action", "event_as_action", "strength", "frames", "pos", "button"):
            self.assertIn(prop, inp)
        desc = by_name["argos_runtime_input"]["description"]
        self.assertIn("DEV-ONLY", desc)

    def test_new_tools_are_writers_not_readonly(self):
        for name in self.NEW:
            self.assertNotIn(name, m._READ_ONLY_TOOLS)
            by_name = {t["name"]: t for t in m.TOOLS}
            self.assertNotIn("readOnlyHint", by_name[name].get("annotations") or {})

    def test_expected_tools_count_consistent(self):
        self.assertEqual(len(m.TOOLS), 35)
        src = pathlib.Path(SELFTEST).read_text(encoding="utf-8")
        m_ = re.search(r"^EXPECTED_TOOLS\s*=\s*(\d+)", src, re.M)
        self.assertIsNotNone(m_)
        self.assertEqual(int(m_.group(1)), len(m.TOOLS))

    def test_mcp_tool_args_map_to_action(self):
        # El dispatch existe y derivan en las acciones WS correctas.
        src = pathlib.Path(os.path.join(HERE, "argos_mcp.py")).read_text(encoding="utf-8")
        self.assertIn('if name == "argos_runtime_errors":', src)
        self.assertIn('return _call_rt(project, "runtime.errors", **extra)', src)
        self.assertIn('if name == "argos_runtime_input":', src)
        self.assertIn('return _call_rt(project, "runtime.input", **extra)', src)


# --------------------------------------------------------------------------
# GDScript: contrato del runtime (firmas exactas 4.8 + gate dev-only)
# --------------------------------------------------------------------------
class RuntimeGdContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(RUNTIME_GD, encoding="utf-8") as f:
            cls.src = f.read()

    def test_logger_signatures_match_godot_48(self):
        # Firmas verificadas contra ClassDB de 4.8.stable.official:
        # Logger._log_message(message, error) /
        # Logger._log_error(function, file, line, code, rationale,
        #                   editor_notify, error_type, script_backtraces)
        self.assertIn("class RtLogger:", self.src)
        self.assertIn("extends Logger", self.src)
        self.assertIn("_log_message(message: String, error: bool)", self.src)
        self.assertIn(
            "_log_error(function: String, file: String, line: int, code: String, "
            "rationale: String, editor_notify: bool, error_type: int, script_backtraces: Array)",
            self.src,
        )

    def test_logger_only_registered_when_active(self):
        # OS.add_logger debe quedar DETRAS del gate debug/--argos (como _start_server).
        gate = self.src.index("if not active:")
        add = self.src.index("OS.add_logger(_logger)")
        self.assertGreater(add, gate)
        self.assertIn("OS.remove_logger(_logger)", self.src)

    def test_ring_pool_200_and_kinds(self):
        self.assertRegex(self.src, r"const CAP := 200")
        self.assertIn('"error" if error else "log"', self.src)
        self.assertIn("error_type == Logger.ERROR_TYPE_WARNING", self.src)
        self.assertIn('"kind"', self.src)

    def test_errors_action_params(self):
        self.assertIn('"runtime.errors":', self.src)
        self.assertIn('msg.get("since_ms", null)', self.src)
        self.assertIn('msg.get("clear", false)', self.src)
        self.assertIn('"entries": entries', self.src)
        self.assertIn('"count": entries.size()', self.src)

    def test_input_two_disjoint_routes(self):
        self.assertIn('"runtime.input":', self.src)
        self.assertIn("InputEventAction.new()", self.src)
        self.assertIn("Input.parse_input_event(ev)", self.src)
        self.assertIn("Input.action_press(action, strength)", self.src)
        self.assertIn("Input.action_release(action)", self.src)
        # tap espera frames entre down y up (patron de _capture).
        self.assertIn("await get_tree().process_frame", self.src)
        self.assertIn('clampi(int(msg.get("frames", 3)), 1, 60)', self.src)
        self.assertIn("InputMap.has_action(action)", self.src)
        self.assertIn("DEV-ONLY", self.src)

    def test_capture_untouched(self):
        # Tanda 3 no rompe lo existente: ping/info/capture siguen ahi.
        for action in ('"runtime.ping":', '"runtime.info":', '"runtime.capture":'):
            self.assertIn(action, self.src)
        self.assertIn("check_capture_request", self.src)


# --------------------------------------------------------------------------
# Ring buffer: espejo Python del contrato de RingLog.gd
# --------------------------------------------------------------------------
class _RingMirror:
    """Espejo 1:1 de la semantica documentada de RingLog (argos_runtime.gd)."""

    def __init__(self, cap):
        self.cap = cap
        self.buf = []

    def push(self, kind, text, ms):
        self.buf.append({"kind": kind, "text": text, "ms": ms})
        if len(self.buf) > self.cap:
            self.buf.pop(0)

    def entries(self, since_ms=-1):
        return [e for e in self.buf if since_ms < 0 or e["ms"] >= since_ms]

    def clear(self):
        self.buf = []

    def size(self):
        return len(self.buf)


class RingContractTest(unittest.TestCase):
    CAP = 200  # debe coincidir con el .gd (se comprueba abajo)

    def test_cap_matches_gd(self):
        with open(RUNTIME_GD, encoding="utf-8") as f:
            src = f.read()
        m_ = re.search(r"const CAP := (\d+)", src)
        self.assertIsNotNone(m_, "RingLog.gd debe declarar const CAP := N")
        self.assertEqual(int(m_.group(1)), self.CAP)

    def test_fifo_order_and_cap(self):
        ring = _RingMirror(self.CAP)
        for i in range(self.CAP + 5):
            ring.push("log", "m%d" % i, i)
        self.assertEqual(ring.size(), self.CAP)
        es = ring.entries()
        self.assertEqual([e["text"] for e in es[:2]], ["m5", "m6"])
        self.assertEqual(es[-1]["text"], "m%d" % (self.CAP + 4))
        # ms monotonico (orden cronologico).
        self.assertTrue(all(es[i]["ms"] <= es[i + 1]["ms"] for i in range(len(es) - 1)))

    def test_since_ms_filter_and_clear(self):
        ring = _RingMirror(self.CAP)
        ring.push("error", "old", 10)
        ring.push("error", "new", 20)
        self.assertEqual([e["text"] for e in ring.entries(since_ms=15)], ["new"])
        # since_ms=0/-1 devuelven TODO (0 no se trata como ausente).
        self.assertEqual(ring.entries(since_ms=0), ring.entries())
        self.assertEqual(ring.entries(since_ms=-1), ring.entries())
        snap = ring.entries()
        ring.clear()
        self.assertEqual(ring.size(), 0)
        self.assertEqual(len(snap), 2)  # drain: el snapshot sobrevive al clear


# --------------------------------------------------------------------------
# LIVE (opt-in): contra el juego corriendo en ARGOS_T3_LIVE
# --------------------------------------------------------------------------
@unittest.skipUnless(LIVE_PROJECT, "live: exporta ARGOS_T3_LIVE=<proyecto con juego corriendo>")
class LiveRuntimeTest(unittest.TestCase):
    TIMEOUT = 15

    @classmethod
    def setUpClass(cls):
        from websockets.sync.client import connect  # import tardio
        # staticmethod: si se asigna tal cual, self._connect(...) pasa `self`
        # como primer argumento y connect() rechaza el extra (TypeError).
        cls._connect = staticmethod(connect)
        base = os.path.join(LIVE_PROJECT, ".argos")
        with open(os.path.join(base, "token"), encoding="utf-8") as f:
            cls.token = f.read().strip()
        with open(os.path.join(base, "runtime_port"), encoding="utf-8") as f:
            cls.port = int(f.read().strip())

    def _rt(self, action, **params):
        msg = {"action": action, "id": 1, "token": self.token, **params}
        with self._connect(f"ws://127.0.0.1:{self.port}", open_timeout=5, close_timeout=2) as ws:
            ws.send(json.dumps(msg))
            return json.loads(ws.recv(timeout=self.TIMEOUT))

    def test_01_ping(self):
        r = self._rt("runtime.ping")
        self.assertTrue(r["ok"])
        self.assertTrue(r["result"]["pong"])

    def test_02_errors_stream_and_shape(self):
        r = self._rt("runtime.errors")
        self.assertTrue(r["ok"])
        res = r["result"]
        self.assertIsInstance(res["entries"], list)
        self.assertGreaterEqual(res["count"], 1)  # al menos el print de arranque
        for e in res["entries"]:
            self.assertIn(e["kind"], ("error", "warning", "log"))
            for k in ("text", "file", "ms"):
                self.assertIn(k, e)
            self.assertIsInstance(e["line"], int)

    def test_03_errors_clear_and_since(self):
        r = self._rt("runtime.errors", clear=True)
        self.assertTrue(r["ok"])
        self.assertEqual(r["result"]["buffered"], 0)  # drain: snapshot + vaciado
        r2 = self._rt("runtime.errors")
        self.assertEqual(r2["result"]["buffered"], 0)
        # since_ms con reloj futuro no devuelve nada.
        r3 = self._rt("runtime.errors", since_ms=10 ** 12)
        self.assertEqual(r3["result"]["count"], 0)

    def test_04_input_down_up_polled(self):
        for mode in ("down", "up"):
            r = self._rt("runtime.input", mode=mode, action_name="ui_accept")
            self.assertTrue(r["ok"], r)
            self.assertEqual(r["result"]["mode"], mode)
            self.assertEqual(r["result"]["action"], "ui_accept")
            self.assertEqual(r["result"]["frames_waited"], 0)
            self.assertFalse(r["result"]["event_as_action"])

    def test_05_input_tap_event_route(self):
        r = self._rt("runtime.input", mode="tap", action_name="ui_accept",
                     event_as_action=True, frames=3)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["result"]["frames_waited"], 3)
        self.assertTrue(r["result"]["event_as_action"])

    def test_06_input_mouse(self):
        r = self._rt("runtime.input", mode="mouse", pos=[100, 100])
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["result"]["mode"], "mouse")
        self.assertEqual(r["result"]["pos"], [100, 100])

    def test_07_input_rejects_bad(self):
        r = self._rt("runtime.input", mode="tap", action_name="accion_inexistente_t3")
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"], "unknown_action")
        r = self._rt("runtime.input", mode="brincar", action_name="ui_accept")
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"], "bad_mode")
        r = self._rt("runtime.input", mode="mouse")
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"], "bad_pos")

    def test_08_input_reached_the_game_if_probe(self):
        """Solo si el proyecto carga el probe [T3]: el input inyectado dejo
        rastro en la consola capturada (evidencia end-to-end)."""
        self._rt("runtime.errors", clear=True)
        self._rt("runtime.input", mode="down", action_name="ui_accept")
        self._rt("runtime.input", mode="up", action_name="ui_accept")
        self._rt("runtime.input", mode="tap", action_name="ui_accept",
                 event_as_action=True, frames=3)
        self._rt("runtime.input", mode="mouse", pos=[100, 100])
        es = self._rt("runtime.errors")["result"]["entries"]
        texts = " | ".join(e["text"] for e in es)
        self.assertIn("[T3] polled ui_accept=true", texts)
        self.assertIn("[T3] polled ui_accept=false", texts)
        self.assertIn("[T3] EVENTO ui_accept pressed=true", texts)
        self.assertIn("[T3] EVENTO mouse", texts)


if __name__ == "__main__":
    unittest.main()
