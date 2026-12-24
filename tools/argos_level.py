#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""argos_level.py — pack de blockouts de NIVEL para proyectos Godot 4.8.

Un comando (builder GDScript temporal corrido headless; ResourceSaver genera
la escena: nunca .tscn a mano):

  blockout -> res://levels/<preset>.tscn con Node3D raiz +
              StaticBody3D + CollisionShape3D(BoxShape3D) +
              MeshInstance3D(BoxMesh + StandardMaterial3D) + Node3D 'Spawn'.

  platforms : 12 plataformas + meta elevada + suelo base. Huecos y saltos
              DERIVADOS del feel (gameqa.md §7), no a ojo: cada hueco
              respeta el presupuesto balistico max_gap_for_step(escalon).
  arena     : recinto ~30x30, muros 3 m, 3 coberturas (tops <= 1.2 = altura
              de salto), 2 rampas bajas (BoxMesh rotado), centro libre.
  corridor  : pasillo 4 m ancho x 40 m (4 segmentos con codos), techo
              abierto, pilares con tope calido en cada codo.

Feel (gameqa.md §7): apex 0.36 s, velocidad ~6 m/s
  -> alcance de salto = 6*2*0.36 = 4.32 m (hueco global capped a 4.0)
  -> altura de salto ~1.2 m; escalon comodo <= 1.0 m
  -> un salto que sube +1.0 m solo aclara ~3.0 m: hueco y escalon van
     ACOPLADOS (85% del presupuesto absorbe coyote 0.1 / buffer 0.13).

Uso:
  python3 argos_level.py <proj> blockout --preset platforms|arena|corridor \
      [--out res://levels/<preset>.tscn] [--godot RUTA] [--timeout 120]

Salida: JSON {ok, out, preset, measurements:{gap_max, step_max}, counts}.
QA: abrir con ARGOS (windowed) + capture-scene; play-test con el jugador
real si existe (ver skills/argos/references/level.md).
"""
import argparse
import json
import math
import os
import pathlib
import subprocess
import sys

# ---------------------------------------------------------------- feel --
FEEL = {
    "speed": 6.0,                    # m/s del jugador (gameqa.md §7)
    "apex": 0.36,                     # s hasta el punto mas alto del salto
    "jump_reach": 6.0 * 2 * 0.36,     # 4.32 m a igual altura
    "jump_height": 1.2,               # m
    "gap_cap": 4.0,                   # margen de seguridad bajo 4.32
    "gap_margin": 0.85,               # 85% del presupuesto balistico/salto
    "step_max": 1.0,                  # escalon comodo
    "platform_min": 1.5,              # lado minimo de plataforma
    "coyote": 0.1, "buffer": 0.13,
}

# Albedos en sRGB (lo que el ojo espera en el PNG); el builder convierte a
# linear (pow 2.2) — leccion 4.8.
MATERIALS = {
    "floor":    {"albedo": [0.38, 0.36, 0.34], "roughness": 0.95},
    "platform": {"albedo": [0.45, 0.43, 0.40], "roughness": 0.90},
    "edge":     {"albedo": [0.95, 0.45, 0.15], "roughness": 0.60},
    "wall":     {"albedo": [0.30, 0.29, 0.28], "roughness": 0.90},
    "cover":    {"albedo": [0.42, 0.40, 0.38], "roughness": 0.85},
    "ramp":     {"albedo": [0.80, 0.42, 0.16], "roughness": 0.70},
    "goal":     {"albedo": [0.95, 0.55, 0.12], "roughness": 0.50,
                 "emission": [1.0, 0.45, 0.10], "emission_energy": 0.8},
}


def max_gap_for_step(step: float) -> float:
    """Hueco maximo (m) para un salto que sube `step` metros.

    Balistica del feel: g = 2*altura/apex^2, vy = g*apex, vx = velocidad.
    El salto aclara si la trayectoria sigue >= step al llegar al borde de
    la plataforma destino: t = (vy + sqrt(vy^2 - 2*g*step)) / g, hueco =
    vx*t. step 0 -> 4.32 m; +0.8 -> 3.41; +1.0 -> 3.04; step > 1.2 -> 0.
    """
    g = 2.0 * FEEL["jump_height"] / (FEEL["apex"] ** 2)
    vy = g * FEEL["apex"]
    disc = vy * vy - 2.0 * g * step
    if disc <= 0.0:
        return 0.0
    return FEEL["speed"] * (vy + math.sqrt(disc)) / g


# ------------------------------------------------------------ geometry --
_PLATFORM_TOPS = [0.5, 1.5, 0.9, 1.9, 2.9, 2.3, 3.3, 4.1, 3.5, 4.3, 3.7, 4.5]
_PLATFORM_LENS = [3.0, 2.6, 2.8, 3.2, 2.4, 3.0, 2.6, 2.8, 3.2, 2.4, 3.0, 2.8]
_PLATFORM_WIDTHS = [3.0, 2.6, 3.4, 2.8, 3.0, 2.6, 3.2, 2.8, 3.0, 2.6, 3.2, 2.8]
_GAP_FACTORS = [1.0, 0.9, 0.95, 1.0, 0.85, 1.0, 0.9, 0.8, 1.0, 0.9, 0.95, 1.0]
_PLAT_THICK = 0.6
_GOAL_TOP, _GOAL_LEN, _GOAL_W = 5.3, 3.6, 3.4


def build_platforms_spec() -> dict:
    """12 plataformas + meta elevada; huecos = min(cap, 85% del presupuesto
    balistico del escalon correspondiente, redondeado a 0.1 hacia abajo)."""
    boxes, runs, gaps, steps = [], [], [], []
    x_end, prev_top = -_PLATFORM_LENS[0] / 2.0, None
    for i, top in enumerate(_PLATFORM_TOPS):
        if prev_top is None:
            x0, gap, step = x_end, 0.0, 0.0
        else:
            step = top - prev_top
            budget = min(FEEL["gap_cap"], FEEL["gap_margin"] * max_gap_for_step(step))
            gap = math.floor(budget * _GAP_FACTORS[i - 1] * 10.0) / 10.0
            x0 = x_end + gap
        x1 = x0 + _PLATFORM_LENS[i]
        w = _PLATFORM_WIDTHS[i]
        boxes.append({"name": "Platform%02d" % i,
                      "pos": [(x0 + x1) / 2.0, top - _PLAT_THICK / 2.0, 0.0],
                      "size": [_PLATFORM_LENS[i], _PLAT_THICK, w],
                      "mat": "platform"})
        # borde calido en ambos cantos de salto: telegrafia donde saltar.
        for edge_name, ex in (("Lead", x0 + 0.09), ("Trail", x1 - 0.09)):
            boxes.append({"name": "Edge%02d%s" % (i, edge_name),
                          "pos": [ex, top + 0.04, 0.0],
                          "size": [0.18, 0.08, w], "mat": "edge"})
        runs.append((x0, x1, top))
        gaps.append(gap)
        steps.append(step)
        x_end, prev_top = x1, top

    goal_step = _GOAL_TOP - _PLATFORM_TOPS[-1]
    budget = min(FEEL["gap_cap"], FEEL["gap_margin"] * max_gap_for_step(goal_step))
    goal_gap = math.floor(budget * _GAP_FACTORS[-1] * 10.0) / 10.0
    gx0, gx1 = x_end + goal_gap, x_end + goal_gap + _GOAL_LEN
    boxes.append({"name": "Goal",
                  "pos": [(gx0 + gx1) / 2.0, _GOAL_TOP - _PLAT_THICK / 2.0, 0.0],
                  "size": [_GOAL_LEN, _PLAT_THICK, _GOAL_W], "mat": "goal"})
    boxes.append({"name": "GoalMark",
                  "pos": [(gx0 + gx1) / 2.0, _GOAL_TOP + 0.7, 0.0],
                  "size": [0.18, 1.4, 0.18], "mat": "goal"})
    runs.append((gx0, gx1, _GOAL_TOP))
    gaps.append(goal_gap)
    steps.append(goal_step)

    f0, f1 = -3.0, gx1 + 3.0          # suelo base: caidas recuperables
    boxes.insert(0, {"name": "Floor",
                     "pos": [(f0 + f1) / 2.0, -0.2, 0.0],
                     "size": [f1 - f0, 0.4, 12.0], "mat": "floor"})
    return {
        "root_name": "Platforms",
        "spawn": [0.0, round(_PLATFORM_TOPS[0] + 0.5, 2), 0.0],
        "boxes": boxes,
        "measurements": {"gap_max": round(max(gaps[1:]), 2),
                         "step_max": round(max(steps[1:]), 2)},
        "counts": {"platforms": len(_PLATFORM_TOPS), "goal": 1,
                   "boxes": len(boxes)},
    }


def build_arena_spec() -> dict:
    """Recinto 30x30, muros 3 m, 3 coberturas (tops <= altura de salto),
    2 rampas bajas (BoxMesh rotado sobre el StaticBody), centro libre."""
    boxes = [
        {"name": "Floor", "pos": [0.0, -0.2, 0.0], "size": [30.0, 0.4, 30.0],
         "mat": "floor"},
        {"name": "WallN", "pos": [0.0, 1.5, -15.25], "size": [31.0, 3.0, 0.5],
         "mat": "wall"},
        {"name": "WallS", "pos": [0.0, 1.5, 15.25], "size": [31.0, 3.0, 0.5],
         "mat": "wall"},
        {"name": "WallW", "pos": [-15.25, 1.5, 0.0], "size": [0.5, 3.0, 30.0],
         "mat": "wall"},
        {"name": "WallE", "pos": [15.25, 1.5, 0.0], "size": [0.5, 3.0, 30.0],
         "mat": "wall"},
        {"name": "CoverA", "pos": [-6.0, 0.5, -4.0], "size": [2.0, 1.0, 1.2],
         "mat": "cover"},
        {"name": "CoverB", "pos": [6.0, 0.6, 3.0], "size": [2.2, 1.2, 1.6],
         "mat": "cover"},
        {"name": "CoverC", "pos": [0.0, 0.5, 7.0], "size": [2.4, 1.0, 1.0],
         "mat": "cover"},
        # rampas: rot en el StaticBody3D -> colision sigue a la malla
        {"name": "RampA", "pos": [2.9, 0.47, 3.0], "size": [4.0, 0.3, 1.8],
         "rot": [0.0, 0.0, 17.0], "mat": "ramp"},
        {"name": "RampB", "pos": [-6.0, 0.35, -1.6], "size": [1.8, 0.3, 4.0],
         "rot": [15.0, 0.0, 0.0], "mat": "ramp"},
    ]
    return {
        "root_name": "Arena",
        "spawn": [0.0, 1.0, 0.0],
        "boxes": boxes,
        "measurements": {"gap_max": 0.0, "step_max": 1.2},
        "counts": {"covers": 3, "ramps": 2, "boxes": len(boxes)},
    }


def build_corridor_spec() -> dict:
    """Pasillo 4 m de ancho, 4 segmentos (total ~40 m), 3 codos, techo
    abierto, pilar con tope calido en cada codo."""
    boxes = [
        {"name": "FloorA", "pos": [5.0, -0.2, 0.0], "size": [10.0, 0.4, 4.0],
         "mat": "floor"},
        {"name": "FloorB", "pos": [8.0, -0.2, 7.0], "size": [4.0, 0.4, 10.0],
         "mat": "floor"},
        {"name": "FloorC", "pos": [15.0, -0.2, 10.0], "size": [10.0, 0.4, 4.0],
         "mat": "floor"},
        {"name": "FloorD", "pos": [18.0, -0.2, 17.0], "size": [4.0, 0.4, 10.0],
         "mat": "floor"},
        {"name": "WallA1", "pos": [4.875, 1.5, -2.25],
         "size": [10.75, 3.0, 0.5], "mat": "wall"},
        {"name": "WallA2", "pos": [2.75, 1.5, 2.25],
         "size": [6.5, 3.0, 0.5], "mat": "wall"},
        {"name": "WallStart", "pos": [-0.25, 1.5, 0.0],
         "size": [0.5, 3.0, 4.5], "mat": "wall"},
        {"name": "WallB1", "pos": [5.75, 1.5, 7.0], "size": [0.5, 3.0, 10.0],
         "mat": "wall"},
        {"name": "WallB2", "pos": [10.25, 1.5, 3.0], "size": [0.5, 3.0, 10.0],
         "mat": "wall"},
        {"name": "WallB3", "pos": [8.0, 1.5, 12.25], "size": [4.0, 3.0, 0.5],
         "mat": "wall"},
        {"name": "WallC1", "pos": [15.0, 1.5, 7.75], "size": [10.0, 3.0, 0.5],
         "mat": "wall"},
        {"name": "WallC2", "pos": [13.0, 1.5, 12.25], "size": [6.0, 3.0, 0.5],
         "mat": "wall"},
        {"name": "WallD1", "pos": [15.75, 1.5, 17.0], "size": [0.5, 3.0, 10.0],
         "mat": "wall"},
        {"name": "WallEast", "pos": [20.25, 1.5, 15.0],
         "size": [0.5, 3.0, 14.0], "mat": "wall"},
        {"name": "WallEnd", "pos": [18.0, 1.5, 22.25],
         "size": [4.5, 3.0, 0.5], "mat": "wall"},
        {"name": "PillarA", "pos": [6.0, 1.5, 2.0], "size": [0.7, 3.0, 0.7],
         "mat": "wall"},
        {"name": "PillarB", "pos": [10.0, 1.5, 8.0], "size": [0.7, 3.0, 0.7],
         "mat": "wall"},
        {"name": "PillarC", "pos": [16.0, 1.5, 12.0], "size": [0.7, 3.0, 0.7],
         "mat": "wall"},
        {"name": "PillarTopA", "pos": [6.0, 3.04, 2.0],
         "size": [0.78, 0.08, 0.78], "mat": "edge"},
        {"name": "PillarTopB", "pos": [10.0, 3.04, 8.0],
         "size": [0.78, 0.08, 0.78], "mat": "edge"},
        {"name": "PillarTopC", "pos": [16.0, 3.04, 12.0],
         "size": [0.78, 0.08, 0.78], "mat": "edge"},
    ]
    return {
        "root_name": "Corridor",
        "spawn": [1.5, 1.0, 0.0],
        "boxes": boxes,
        "measurements": {"gap_max": 0.0, "step_max": 0.0},
        "counts": {"segments": 4, "pillars": 3, "boxes": len(boxes)},
    }


PRESETS = {
    "platforms": build_platforms_spec,
    "arena": build_arena_spec,
    "corridor": build_corridor_spec,
}

# ------------------------------------------------------------- builder --
BUILDER = r'''extends SceneTree
# Builder ARGOS_LEVEL (generado por tools/argos_level.py).
# Construye el blockout con nodos clasicos (StaticBody3D +
# CollisionShape3D + MeshInstance3D/BoxMesh + StandardMaterial3D) y salva
# con ResourceSaver: nunca .tscn a mano. La rotacion va en el
# StaticBody3D, no en la malla: colision == malla (siempre).

func _init() -> void:
	var cfg: Dictionary = JSON.parse_string(FileAccess.get_file_as_string("res://.argos_level_cfg.json"))
	var root := _build(cfg)
	var ps := PackedScene.new()
	var perr := ps.pack(root)
	if perr != OK:
		print("ARGOS_LEVEL ", JSON.stringify({"ok": false, "error": "pack_failed", "code": perr}))
		quit(1)
		return
	var out_path: String = cfg["out"]
	var folder: String = out_path.get_base_dir()
	if folder != "res://" and not DirAccess.dir_exists_absolute(folder):
		DirAccess.make_dir_recursive_absolute(folder)
	var serr := ResourceSaver.save(ps, out_path)
	var out: Dictionary = {"ok": serr == OK, "out": out_path,
		"preset": cfg["preset"], "measurements": cfg["measurements"]}
	print("ARGOS_LEVEL ", JSON.stringify(out))
	quit(0 if out["ok"] else 1)


func _col(v) -> Color:
	# Leccion 4.8: albedos autorados en sRGB; Godot evalua color como
	# energia LINEAL. Sin pow 2.2 los materiales lavan.
	var a: Array = v
	return Color(pow(a[0], 2.2), pow(a[1], 2.2), pow(a[2], 2.2))


func _mat(spec: Dictionary) -> StandardMaterial3D:
	var m := StandardMaterial3D.new()
	m.albedo_color = _col(spec["albedo"])
	m.roughness = float(spec.get("roughness", 0.9))
	m.metallic = float(spec.get("metallic", 0.0))
	if spec.get("emission", null) != null:
		m.emission_enabled = true
		m.emission = _col(spec["emission"])
		m.emission_energy_multiplier = float(spec.get("emission_energy", 0.8))
	return m


func _box(spec: Dictionary, mats: Dictionary) -> StaticBody3D:
	var body := StaticBody3D.new()
	body.name = String(spec["name"])
	var pos: Array = spec["pos"]
	body.position = Vector3(float(pos[0]), float(pos[1]), float(pos[2]))
	var rot: Array = spec.get("rot", [0.0, 0.0, 0.0])
	body.rotation_degrees = Vector3(float(rot[0]), float(rot[1]), float(rot[2]))
	var size: Array = spec["size"]
	var vsize := Vector3(float(size[0]), float(size[1]), float(size[2]))
	var cs := CollisionShape3D.new()
	cs.name = "Collision"
	var shape := BoxShape3D.new()
	shape.size = vsize
	cs.shape = shape
	body.add_child(cs)
	var mi := MeshInstance3D.new()
	mi.name = "Mesh"
	var bm := BoxMesh.new()
	bm.size = vsize
	bm.material = mats[spec["mat"]]
	mi.mesh = bm
	body.add_child(mi)
	return body


func _own(n: Node, root: Node) -> void:
	for c in n.get_children(false):
		c.owner = root
		_own(c, root)


func _build(cfg: Dictionary) -> Node3D:
	var root := Node3D.new()
	root.name = String(cfg["root_name"])
	var mats := {}
	for k in cfg["materials"]:
		mats[k] = _mat(cfg["materials"][k])
	for b in cfg["boxes"]:
		root.add_child(_box(b, mats))
	var spawn := Node3D.new()
	spawn.name = "Spawn"
	var sp: Array = cfg["spawn"]
	spawn.position = Vector3(float(sp[0]), float(sp[1]), float(sp[2]))
	root.add_child(spawn)
	_own(root, root)
	return root
'''


# ---------------------------------------------------------------- run --
def _godot_bin(explicit: str = "") -> str:
    if explicit:
        return explicit
    env = os.environ.get("ARGOS_GODOT", "")
    if env:
        return env
    local = os.path.expanduser("~/.local/bin/godot")
    if os.path.isfile(local) and os.access(local, os.X_OK):
        return local
    return "godot"


def run(project: str, preset: str, out: str, godot: str = "",
        timeout_s: int = 120) -> int:
    proj = pathlib.Path(project).expanduser().resolve()
    if not (proj / "project.godot").exists():
        print(json.dumps({"ok": False, "error": "no_project", "detail": str(proj)}))
        return 1
    if not (out.startswith("res://") and out.endswith(".tscn")):
        print(json.dumps({"ok": False, "error": "bad_out", "detail": out,
                          "hint": "usa res://levels/<preset>.tscn"}))
        return 1
    spec = PRESETS[preset]()
    cfg = {
        "preset": preset,
        "root_name": spec["root_name"],
        "out": out,
        "materials": MATERIALS,
        "boxes": spec["boxes"],
        "spawn": spec["spawn"],
        "measurements": spec["measurements"],
    }
    (proj / ".argos_level_cfg.json").write_text(json.dumps(cfg),
                                                encoding="utf-8")
    builder_rel = ".argos_level_build.gd"
    (proj / builder_rel).write_text(BUILDER, encoding="utf-8")

    cmd = [_godot_bin(godot), "--headless", "--path", str(proj),
           "--script", "res://" + builder_rel]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout_s)
    except subprocess.TimeoutExpired:
        print(json.dumps({"ok": False, "error": "timeout", "cmd": cmd[:2]}))
        _cleanup(proj, builder_rel, keep=True)
        return 1

    result = None
    for line in (proc.stdout or "").splitlines():
        if line.startswith("ARGOS_LEVEL "):
            try:
                result = json.loads(line[len("ARGOS_LEVEL "):])
            except ValueError:
                pass
    ok = bool(result and result.get("ok")) and proc.returncode == 0
    if result is None:
        result = {"ok": False, "error": "no_builder_output",
                  "returncode": proc.returncode,
                  "stderr_tail": (proc.stderr or "")[-600:],
                  "stdout_tail": (proc.stdout or "")[-600:]}
    result["ok"] = ok
    result["counts"] = spec["counts"]
    print(json.dumps(result, ensure_ascii=False, indent=2))
    _cleanup(proj, builder_rel, keep=not ok)
    return 0 if ok else 1


def _cleanup(proj: pathlib.Path, builder_rel: str, keep: bool) -> None:
    if keep:
        return
    for rel in (builder_rel, ".argos_level_cfg.json"):
        try:
            (proj / rel).unlink()
        except OSError:
            pass


# --------------------------------------------------------------- cli --
def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("project")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("blockout", help="escribe res://levels/<preset>.tscn")
    sp.add_argument("--preset", default="platforms", choices=sorted(PRESETS))
    sp.add_argument("--out")
    sp.add_argument("--godot", default="")
    sp.add_argument("--timeout", type=int, default=120)
    return ap


def default_out(preset: str) -> str:
    return "res://levels/%s.tscn" % preset


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    out = args.out or default_out(args.preset)
    return run(args.project, args.preset, out, args.godot, args.timeout)


if __name__ == "__main__":
    sys.exit(main())
