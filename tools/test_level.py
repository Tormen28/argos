#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_level.py — validaciones PURAS del pack de blockouts (argos_level.py).

Sin Godot (determinista y barato): dimensiones derivadas del feel
(hueco <= 4.3, escalon <= 1.0, plataforma >= 1.5, presupuesto balistico
por salto), invariantes de arena/corridor (centro libre, muros, pilares,
techo abierto), mediciones declaradas == recomputadas, y el CLI (argparse
rechaza preset invalido, rutas de error sin lanzar nada).

El smoke Godot (blockout end-to-end headless) corre solo si hay binario
disponible; se salta si no.

Ejecutar (desde ~/Proyectos/argos):
  PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tools/test_level.py
o desde tools/:
  PYTHONDONTWRITEBYTECODE=1 python3 -m unittest test_level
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

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import argos_level as lv  # noqa: E402

EPS = 1e-9


def _godot_bin() -> str:
    for cand in (os.environ.get("ARGOS_GODOT", ""),
                 os.path.expanduser("~/.local/bin/godot"),
                 shutil.which("godot") or ""):
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return ""


def _xz_dist(box: dict, px: float, pz: float) -> float:
    """Distancia xz del punto al AABB del box (sin rotar: conservador
    para rampas, que solo encogen su huella al proyectar)."""
    dx = abs(px - box["pos"][0]) - box["size"][0] / 2.0
    dz = abs(pz - box["pos"][2]) - box["size"][2] / 2.0
    if dx < 0.0 and dz < 0.0:
        return max(dx, dz)  # negativo: dentro
    return math.hypot(max(dx, 0.0), max(dz, 0.0))


def _runs(spec: dict) -> list:
    """[(x0, x1, top)] de plataformas + meta, ordenadas por avance."""
    plats = [b for b in spec["boxes"] if b["mat"] == "platform"]
    goal = [b for b in spec["boxes"] if b["name"] == "Goal"]
    out = []
    for b in plats + goal:
        out.append((b["pos"][0] - b["size"][0] / 2.0,
                    b["pos"][0] + b["size"][0] / 2.0,
                    b["pos"][1] + b["size"][1] / 2.0))
    return sorted(out)


class TestFeelDerived(unittest.TestCase):
    def test_alcance_derivado_del_apex(self):
        self.assertAlmostEqual(lv.FEEL["jump_reach"], 4.32, places=9)
        self.assertAlmostEqual(lv.FEEL["jump_reach"],
                               lv.FEEL["speed"] * 2 * lv.FEEL["apex"],
                               places=9)

    def test_presupuesto_plano_igual_al_alcance(self):
        self.assertAlmostEqual(lv.max_gap_for_step(0.0), 4.32, places=9)

    def test_presupuesto_encoge_con_el_escalon(self):
        flat = lv.max_gap_for_step(0.0)
        self.assertGreater(lv.max_gap_for_step(0.4), lv.max_gap_for_step(0.8))
        self.assertGreater(lv.max_gap_for_step(0.8), lv.max_gap_for_step(1.0))
        self.assertLess(lv.max_gap_for_step(1.0), flat)

    def test_escalon_inalcanzable_da_cero(self):
        self.assertEqual(lv.max_gap_for_step(1.25), 0.0)


class TestPlatformsSpec(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = lv.build_platforms_spec()
        cls.runs = _runs(cls.spec)

    def _jumps(self):
        r = self.runs
        return [(r[i + 1][0] - r[i][1], r[i + 1][2] - r[i][2])
                for i in range(len(r) - 1)]

    def test_entre_10_y_14_plataformas(self):
        plats = [b for b in self.spec["boxes"] if b["mat"] == "platform"]
        self.assertTrue(10 <= len(plats) <= 14, len(plats))

    def test_huecos_dentro_del_alcance(self):
        for gap, _step in self._jumps():
            self.assertGreater(gap, 0.0)
            self.assertLessEqual(gap, 4.3 + EPS, gap)

    def test_huecos_dentro_del_presupuesto_balistico(self):
        # acoplado: un salto que sube `step` solo aclara max_gap_for_step.
        for gap, step in self._jumps():
            budget = lv.max_gap_for_step(step)
            self.assertGreater(budget, 0.0, "escalon inalcanzable: %s" % step)
            self.assertLessEqual(gap, budget + EPS,
                                 (gap, step, budget))

    def test_escalon_maximo_1_0(self):
        self.assertLessEqual(self.spec["measurements"]["step_max"], 1.0 + EPS)
        for _gap, step in self._jumps():
            self.assertLessEqual(step, 1.0 + EPS, step)

    def test_plataformas_minimo_1_5(self):
        for b in self.spec["boxes"]:
            if b["mat"] == "platform":
                self.assertGreaterEqual(b["size"][0], 1.5 + EPS)
                self.assertGreaterEqual(b["size"][2], 1.5 + EPS)

    def test_measurements_coinciden_con_recomputo(self):
        jumps = self._jumps()
        self.assertAlmostEqual(self.spec["measurements"]["gap_max"],
                                max(g for g, _ in jumps), places=6)
        self.assertAlmostEqual(self.spec["measurements"]["step_max"],
                                max(s for _, s in jumps), places=6)

    def test_spawn_sobre_pad_inicial(self):
        x0, x1, top = self.runs[0]
        sx, sy, sz = self.spec["spawn"]
        self.assertTrue(x0 <= sx <= x1)
        self.assertAlmostEqual(sy, top + 0.5, places=6)
        self.assertAlmostEqual(sz, 0.0, places=6)

    def test_meta_al_final_y_elevada(self):
        goal_top = self.runs[-1][2]
        self.assertGreater(goal_top, max(r[2] for r in self.runs[:-1]))
        self.assertLessEqual(goal_top - self.runs[-2][2], 1.0 + EPS)

    def test_suelo_base_cubre_el_recorrido(self):
        floor = [b for b in self.spec["boxes"] if b["name"] == "Floor"][0]
        span = floor["pos"][0] * 2.0
        self.assertGreaterEqual(floor["size"][0] + EPS, self.runs[-1][1] -
                                self.runs[0][0])
        self.assertGreater(floor["size"][2], 8.0)  # margen lateral
        self.assertAlmostEqual(floor["pos"][1] + floor["size"][1] / 2.0,
                               0.0, places=6)  # top del suelo en y=0
        self.assertGreater(span, 0.0)

    def test_borde_calido_en_ambos_cantos(self):
        edges = [b for b in self.spec["boxes"] if b["mat"] == "edge"]
        plats = [b for b in self.spec["boxes"] if b["mat"] == "platform"]
        self.assertEqual(len(edges), 2 * len(plats))


class TestArenaSpec(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = lv.build_arena_spec()

    def test_recinto_30x30_muros_de_3m(self):
        walls = [b for b in self.spec["boxes"] if b["name"].startswith("Wall")]
        self.assertEqual(len(walls), 4)
        for w in walls:
            self.assertAlmostEqual(w["size"][1], 3.0, places=6)
            inner = abs(w["pos"][0] if w["size"][0] < 1.0 else w["pos"][2])
            self.assertAlmostEqual(inner - 0.25, 15.0, places=6)

    def test_centro_libre(self):
        for b in self.spec["boxes"]:
            if b["name"] != "Floor":
                self.assertGreater(_xz_dist(b, 0.0, 0.0), 1.5, b["name"])

    def test_3_coberturas_con_top_alcanzable(self):
        covers = [b for b in self.spec["boxes"] if b["mat"] == "cover"]
        self.assertEqual(len(covers), 3)
        for c in covers:
            self.assertLessEqual(c["pos"][1] + c["size"][1] / 2.0,
                                 lv.FEEL["jump_height"] + EPS, c["name"])

    def test_2_rampas_bajas(self):
        ramps = [b for b in self.spec["boxes"] if "rot" in b]
        self.assertEqual(len(ramps), 2)
        for r in ramps:
            angle = math.radians(max(abs(a) for a in r["rot"]))
            rise = max(r["size"][0], r["size"][2]) * math.sin(angle)
            self.assertLessEqual(rise, lv.FEEL["jump_height"] + EPS,
                                 r["name"])

    def test_step_max_igual_a_cobertura_mas_alta(self):
        covers = [b for b in self.spec["boxes"] if b["mat"] == "cover"]
        self.assertAlmostEqual(self.spec["measurements"]["step_max"],
                               max(c["pos"][1] + c["size"][1] / 2.0
                                   for c in covers), places=6)
        self.assertLessEqual(self.spec["measurements"]["step_max"],
                             lv.FEEL["jump_height"] + EPS)

    def test_spawn_en_centro(self):
        self.assertEqual(self.spec["spawn"], [0.0, 1.0, 0.0])


class TestCorridorSpec(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = lv.build_corridor_spec()

    def test_4_segmentos_de_ancho_4(self):
        floors = [b for b in self.spec["boxes"] if b["mat"] == "floor"]
        self.assertEqual(len(floors), 4)
        for f in floors:
            self.assertAlmostEqual(min(f["size"][0], f["size"][2]), 4.0,
                                   places=6, msg=f["name"])

    def test_largo_total_40(self):
        floors = [b for b in self.spec["boxes"] if b["mat"] == "floor"]
        total = sum(max(f["size"][0], f["size"][2]) for f in floors)
        self.assertAlmostEqual(total, 40.0, places=6)

    def test_pilares_en_los_codos(self):
        pillars = [b for b in self.spec["boxes"]
                   if b["size"][0] == 0.7 and b["size"][2] == 0.7]
        self.assertGreaterEqual(len(pillars), 3)
        for p in pillars:
            self.assertAlmostEqual(p["size"][1], 3.0, places=6)

    def test_techo_abierto(self):
        top = max(b["pos"][1] + b["size"][1] / 2.0 for b in self.spec["boxes"])
        self.assertLessEqual(top, 3.5)  # muros 3.0 + tope de pilar 3.08

    def test_spawn_dentro_del_inicio(self):
        first = [b for b in self.spec["boxes"] if b["name"] == "FloorA"][0]
        sx, sy, sz = self.spec["spawn"]
        x0 = first["pos"][0] - first["size"][0] / 2.0
        x1 = first["pos"][0] + first["size"][0] / 2.0
        self.assertTrue(x0 < sx < x1)
        self.assertAlmostEqual(sy, 1.0, places=6)
        self.assertLess(abs(sz), 2.0)

    def test_spawn_no_dentro_de_muro(self):
        sx, sz = self.spec["spawn"][0], self.spec["spawn"][2]
        for b in self.spec["boxes"]:
            if b["mat"] == "wall":
                self.assertGreater(_xz_dist(b, sx, sz), 0.0, b["name"])

    def test_muros_de_3m(self):
        walls = [b for b in self.spec["boxes"] if b["mat"] == "wall"
                 and b["size"][1] > 2.0]
        self.assertTrue(walls)
        for w in walls:
            self.assertAlmostEqual(w["size"][1], 3.0, places=6)


class TestCli(unittest.TestCase):
    def test_rechaza_preset_invalido(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as ctx:
                lv.build_parser().parse_args(
                    ["proy", "blockout", "--preset", "bogus"])
        self.assertEqual(ctx.exception.code, 2)

    def test_choices_son_los_tres_presets(self):
        group = lv.build_parser()._subparsers._group_actions
        sub_action = [a for a in group if isinstance(a.choices, dict)][0]
        block = sub_action.choices["blockout"]
        preset_action = [a for a in block._actions if a.dest == "preset"][0]
        self.assertEqual(set(preset_action.choices),
                         {"platforms", "arena", "corridor"})

    def test_out_por_defecto(self):
        self.assertEqual(lv.default_out("arena"), "res://levels/arena.tscn")
        self.assertEqual(lv.default_out("corridor"),
                         "res://levels/corridor.tscn")

    def test_proyecto_inexistente(self):
        with tempfile.TemporaryDirectory() as td:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = lv.run(str(td), "platforms", lv.default_out("platforms"))
            data = json.loads(buf.getvalue())
        self.assertEqual(rc, 1)
        self.assertFalse(data["ok"])
        self.assertEqual(data["error"], "no_project")

    def test_out_fuera_de_res(self):
        with tempfile.TemporaryDirectory() as td:
            proj = pathlib.Path(td) / "p"
            proj.mkdir()
            (proj / "project.godot").write_text("config_version=5\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = lv.run(str(proj), "arena", "levels/arena.tscn")
            data = json.loads(buf.getvalue())
        self.assertEqual(rc, 1)
        self.assertEqual(data["error"], "bad_out")


@unittest.skipUnless(_godot_bin(), "godot no disponible")
class TestSmokeGodot(unittest.TestCase):
    def test_blockout_end_to_end_headless(self):
        with tempfile.TemporaryDirectory() as td:
            proj = pathlib.Path(td) / "smokeproj"
            proj.mkdir()
            (proj / "project.godot").write_text(
                'config_version=5\n\n[application]\n\n'
                'config/name="PackLevel"\n', encoding="utf-8")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = lv.run(str(proj), "platforms",
                            lv.default_out("platforms"),
                            godot=_godot_bin(), timeout_s=120)
            data = json.loads(buf.getvalue())
            self.assertEqual(rc, 0, data)
            self.assertTrue(data["ok"], data)
            self.assertEqual(data["preset"], "platforms")
            self.assertLessEqual(data["measurements"]["gap_max"], 4.3)
            self.assertLessEqual(data["measurements"]["step_max"], 1.0)
            self.assertTrue((proj / "levels" / "platforms.tscn").exists())


if __name__ == "__main__":
    unittest.main()
