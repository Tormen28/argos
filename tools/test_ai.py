#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_ai.py — unittest del pack argos_ai (tools/argos_ai.py).

Cubierto:
  - números calibrados gameqa §8: windup 0.45 s (chaser/melee), 0.9 s ranged
    (boss-like), y la tabla completa horneada en cada preset;
  - forma del .gd generado: enum de states (IDLE..RECOVER), _physics_process,
    señal hit_landed, grupo "player" (sin escena de jugador asumida),
    sin await, sin NUL, sin tokens sin reemplazar, LOCK_TARGET por preset;
  - argparse: preset requerido, choices válidos, defaults de salida;
  - integración headless (solo si hay godot): genera los 3 presets + demo y
    corre runtime probes — hit_landed dispara de verdad, el windup medido cae
    en ~0.45 s, y los enemigos del demo patrullan en el suelo sin jugador.

Corre:  python3 tools/test_ai.py -v
Sin godot en PATH/~/.local/bin, la integración se salta (skip) y el resto corre.
"""
import contextlib
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import argos_ai  # noqa: E402


def _godot_bin() -> str:
    return argos_ai._godot_bin("")


def _godot_available() -> bool:
    g = _godot_bin()
    return bool(shutil.which(g)) or (os.path.isfile(g) and os.access(g, os.X_OK))


GODOT = _godot_bin()
HAVE_GODOT = _godot_available()

PROJECT_GODOT = 'config_version=5\n\n[application]\n\nconfig/name="PackAiTest"\n'

# Probe 1: enemigo melee + jugador falso en grupo "player" sobre suelo real.
# Espera: transiciones CHASE->WINDUP->ATTACK, hit_landed >= 1, windup medido
# dentro de [380, 750] ms (nominal 450 ms + 1-2 ticks de física).
RIG_PROBE = r'''extends SceneTree
var state_log: Array = []
var hits := 0

func _init() -> void:
	var rig := Node3D.new()
	self.root.add_child(rig)
	var fb := StaticBody3D.new()
	rig.add_child(fb)
	var cs := CollisionShape3D.new()
	var bs := BoxShape3D.new()
	bs.size = Vector3(40, 1, 40)
	cs.shape = bs
	cs.position = Vector3(0, -0.5, 0)
	fb.add_child(cs)
	var enemy: CharacterBody3D = (load("res://ai/enemy_melee.tscn") as PackedScene).instantiate()
	rig.add_child(enemy)
	enemy.position = Vector3(0, 1.0, 0)
	enemy.state_changed.connect(_on_state)
	enemy.hit_landed.connect(_on_hit)
	var player := CharacterBody3D.new()
	player.name = "FakePlayer"
	player.add_to_group("player")
	rig.add_child(player)
	player.position = Vector3(5.0, 1.0, 0)
	create_timer(3.0).timeout.connect(func(): _finish(enemy))

func _on_state(old_s: int, new_s: int) -> void:
	state_log.append({"old": old_s, "new": new_s, "ms": Time.get_ticks_msec()})

func _on_hit(_t: Node) -> void:
	hits += 1

func _finish(enemy: CharacterBody3D) -> void:
	var windup_ms: Array = []
	var i := 0
	while i < state_log.size():
		if state_log[i]["new"] == 3 and i + 1 < state_log.size() and state_log[i + 1]["new"] == 4:
			windup_ms.append(state_log[i + 1]["ms"] - state_log[i]["ms"])
		i += 1
	var ok := hits >= 1 and not windup_ms.is_empty()
	for w in windup_ms:
		if w < 380 or w > 750:
			ok = false
	var states_seen: Array = []
	for e in state_log:
		if not states_seen.has(e["new"]):
			states_seen.append(e["new"])
	print("PROBE_FSM ", JSON.stringify({"ok": ok, "hits": hits,
		"windup_ms": windup_ms, "states_seen": states_seen,
		"on_floor": enemy.is_on_floor()}))
	quit(0)
'''

# Probe 2: ai_demo.tscn SIN jugador — los dos enemigos deben quedar en
# PATROL (state 1), apoyados en el suelo (colisionable) y habiéndose movido.
DEMO_PROBE = r'''extends SceneTree
func _init() -> void:
	var demo := (load("res://ai_demo.tscn") as PackedScene).instantiate()
	self.root.add_child(demo)
	var d0 := {"melee": demo.get_node("EnemyMelee").global_position.x,
		"chaser": demo.get_node("EnemyChaser").global_position.x}
	create_timer(3.0).timeout.connect(func(): _finish(demo, d0))

func _finish(demo: Node, d0: Dictionary) -> void:
	var report := {}
	var ok := true
	for k in ["melee", "chaser"]:
		var e: CharacterBody3D = demo.get_node("Enemy" + k.capitalize())
		var moved := absf(e.global_position.x - float(d0[k])) > 0.5
		var grounded := e.is_on_floor()
		report[k] = {"state": e.state, "moved": moved, "grounded": grounded}
		ok = ok and moved and grounded and e.state == 1
	print("PROBE_DEMO ", JSON.stringify({"ok": ok, "report": report}))
	quit(0)
'''


class NumbersTest(unittest.TestCase):
    """Números gameqa §8 (combate legible) horneados en cada preset."""

    def _windup(self, preset):
        txt = argos_ai.gd_text(preset)
        m = re.search(r"@export var windup_s: float = ([0-9.]+)", txt)
        self.assertIsNotNone(m, "falta @export var windup_s en %s" % preset)
        return float(m.group(1))

    def test_normal_enemies_windup_045(self):
        for preset in ("chaser", "melee"):
            self.assertEqual(self._windup(preset), 0.45,
                             "%s debe usar windup mínimo 0.45 s" % preset)

    def test_ranged_windup_09_boss_like(self):
        self.assertEqual(self._windup("ranged"), 0.9)

    def test_numbers_table_baked_in_template(self):
        for preset, spec in argos_ai.PRESETS.items():
            txt = argos_ai.gd_text(preset)
            for key, val in spec["numbers"].items():
                pat = r"@export var %s: float = %s\b" % (
                    key, re.escape(repr(float(val))))
                self.assertRegex(
                    txt, pat,
                    "%s: export %s no coincide con la tabla" % (preset, key))

    def test_ranged_locks_target_position(self):
        self.assertIn("const LOCK_TARGET := true",
                      argos_ai.gd_text("ranged"))
        for preset in ("chaser", "melee"):
            self.assertIn("const LOCK_TARGET := false",
                          argos_ai.gd_text(preset))


class ScriptShapeTest(unittest.TestCase):
    """Forma del GDScript generado (sin correr nada)."""

    def test_states_enum(self):
        for preset in argos_ai.PRESETS:
            txt = argos_ai.gd_text(preset)
            self.assertIn("enum State", txt)
            self.assertIn("FSM states", txt)
            for st in ("IDLE", "PATROL", "CHASE", "WINDUP", "ATTACK",
                       "RECOVER"):
                self.assertIn(st, txt, "%s sin estado %s" % (preset, st))

    def test_physics_process(self):
        for preset in argos_ai.PRESETS:
            self.assertRegex(argos_ai.gd_text(preset),
                             r"func _physics_process\(delta")

    def test_hit_landed_signal(self):
        for preset in argos_ai.PRESETS:
            txt = argos_ai.gd_text(preset)
            self.assertIn("signal hit_landed(target: Node)", txt)
            self.assertIn("hit_landed.emit(target)", txt)

    def test_player_found_by_group_not_scene(self):
        for preset in argos_ai.PRESETS:
            txt = argos_ai.gd_text(preset)
            self.assertIn('get_first_node_in_group("player")', txt)

    def test_no_await_anywhere(self):
        # Regla del pack: timers = state_time acumulado en _physics_process.
        # La palabra puede aparecer en comentarios ("SIN await"), no en código.
        def strip_comments(txt):
            return "\n".join(ln.split("#", 1)[0] for ln in txt.splitlines())
        for preset in argos_ai.PRESETS:
            code = strip_comments(argos_ai.gd_text(preset))
            self.assertNotIn("await", code,
                             "%s usa await: el FSM debe correr con state_time"
                             % preset)

    def test_no_nul_byte(self):
        # char(0) es un compile error silencioso en Godot 4.8 (skill argos).
        for preset in argos_ai.PRESETS:
            self.assertNotIn("\x00", argos_ai.gd_text(preset))

    def test_no_leftover_tokens(self):
        for preset in argos_ai.PRESETS:
            self.assertNotIn("@@", argos_ai.gd_text(preset))

    def test_class_names_unique(self):
        names = [s["class_name"] for s in argos_ai.PRESETS.values()]
        self.assertEqual(len(names), len(set(names)),
                         "class_name duplicado: colisión al instalar 2 presets")


class ParserTest(unittest.TestCase):
    """CLI (argparse)."""

    def _parse(self, argv):
        return argos_ai.build_parser().parse_args(argv)

    def test_enemy_requires_preset(self):
        with self.assertRaises(SystemExit):
            self._parse(["proj", "enemy"])

    def test_enemy_rejects_bad_preset(self):
        with self.assertRaises(SystemExit):
            self._parse(["proj", "enemy", "--preset", "boss"])

    def test_enemy_choices_and_default_out(self):
        for preset in ("chaser", "melee", "ranged"):
            args = self._parse(["proj", "enemy", "--preset", preset])
            self.assertEqual(args.cmd, "enemy")
            self.assertEqual(args.preset, preset)
            self.assertEqual(args.out, "res://ai/")

    def test_demo_defaults(self):
        args = self._parse(["proj", "demo"])
        self.assertEqual(args.cmd, "demo")
        self.assertEqual(args.out, "res://ai_demo.tscn")
        self.assertEqual(args.ai_dir, "res://ai/")


@unittest.skipUnless(HAVE_GODOT, "godot no disponible (ARGOS_GODOT)")
class GenerateTest(unittest.TestCase):
    """Integración headless: genera los 3 presets + demo y corré probes.

    setUpClass corre la generación una sola vez (~15 s con godot headless);
    los métodos solo leen disco y corren los runtime probes.
    """

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="argos_ai_test_")
        cls.proj = pathlib.Path(cls.tmp.name) / "proj"
        cls.proj.mkdir(parents=True)
        (cls.proj / "project.godot").write_text(PROJECT_GODOT)
        for preset in ("melee", "chaser", "ranged"):
            cls._run_cli(["enemy", "--preset", preset])
        cls._run_cli(["demo"])

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @classmethod
    def _run_cli(cls, argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = argos_ai.main([str(cls.proj)] + argv)
        if rc != 0:
            raise RuntimeError("argos_ai %s falló (rc=%d):\n%s"
                               % (" ".join(argv), rc, buf.getvalue()))
        return buf.getvalue()

    def test_gd_and_tscn_written(self):
        for preset, spec in argos_ai.PRESETS.items():
            gd = self.proj / ("ai/enemy_%s.gd" % preset)
            tscn = self.proj / ("ai/enemy_%s.tscn" % preset)
            self.assertTrue(gd.is_file(), "falta %s" % gd)
            self.assertTrue(tscn.is_file(), "falta %s" % tscn)
            self.assertEqual(gd.read_text(encoding="utf-8"),
                              argos_ai.gd_text(preset))
            txt = tscn.read_text(encoding="utf-8")
            self.assertIn('path="res://ai/enemy_%s.gd"' % preset, txt)
            self.assertIn(spec["root_name"], txt)
            self.assertIn("Collider", txt)
            self.assertIn("Telegraph", txt)
            self.assertIn('text = "!"', txt)

    def test_demo_written_with_collidable_floor(self):
        demo = self.proj / "ai_demo.tscn"
        self.assertTrue(demo.is_file(), "falta ai_demo.tscn")
        txt = demo.read_text(encoding="utf-8")
        self.assertIn("res://ai/enemy_melee.tscn", txt)
        self.assertIn("res://ai/enemy_chaser.tscn", txt)
        # El suelo debe ser StaticBody3D: sin collider los enemigos caen.
        self.assertIn('type="StaticBody3D"', txt)
        self.assertIn("Camera", txt)

    def test_demo_missing_scenes_fails_fast(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = pathlib.Path(tmp)
            (p / "project.godot").write_text(PROJECT_GODOT)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = argos_ai.main([str(p), "demo"])
            self.assertEqual(rc, 1)
            self.assertIn("missing_scenes", buf.getvalue())

    # --- runtime probes -------------------------------------------------

    def _run_probe(self, src, marker):
        probe = self.proj / ".probe_ai_test.gd"
        probe.write_text(src, encoding="utf-8")
        cmd = [GODOT, "--headless", "--path", str(self.proj),
               "--script", "res://.probe_ai_test.gd"]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True,
                                  timeout=120)
        finally:
            probe.unlink(missing_ok=True)
        data = None
        for line in (proc.stdout or "").splitlines():
            if line.startswith(marker):
                try:
                    data = json.loads(line[len(marker):])
                except ValueError:
                    pass
        self.assertIsNotNone(
            data, "probe sin salida (marker %s): %s"
            % (marker, (proc.stderr or "")[-400:]))
        return data

    def test_runtime_hit_and_windup_timing(self):
        data = self._run_probe(RIG_PROBE, "PROBE_FSM ")
        self.assertTrue(data["ok"], msg=json.dumps(data))
        self.assertGreaterEqual(data["hits"], 1, "hit_landed nunca disparó")
        self.assertTrue(data["on_floor"], "el enemigo nunca tocó el suelo")
        for w in data["windup_ms"]:
            self.assertGreaterEqual(w, 380, "windup más corto que 0.45 s")
            self.assertLessEqual(w, 750, "windup mucho más largo que 0.45 s")
        for needed in (2, 3, 4, 5):  # CHASE, WINDUP, ATTACK, RECOVER
            self.assertIn(needed, data["states_seen"],
                          "el FSM nunca visitó el estado %d" % needed)

    def test_runtime_demo_patrols_without_player(self):
        data = self._run_probe(DEMO_PROBE, "PROBE_DEMO ")
        self.assertTrue(data["ok"], msg=json.dumps(data))
        for k in ("melee", "chaser"):
            rep = data["report"][k]
            self.assertEqual(rep["state"], 1, "%s no quedó en PATROL" % k)
            self.assertTrue(rep["moved"], "%s no se movió" % k)
            self.assertTrue(rep["grounded"], "%s cayó al vacío" % k)


if __name__ == "__main__":
    unittest.main(verbosity=2)
