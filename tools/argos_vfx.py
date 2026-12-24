#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""argos_vfx.py — pack de emisores GPUParticles3D calibrados (Godot 4.8).

Dos comandos, ambos escriben un builder GDScript temporal y lo corren
headless (PackedScene + ResourceSaver generan las escenas: nunca .tscn
a mano):

  emit -> guarda res://vfx/<preset>.tscn: escena autocontenida con un
          GPUParticles3D 'Vfx_<preset>' + ParticleProcessMaterial +
          draw_pass_1 = QuadMesh con StandardMaterial3D billboard unshaded.
  demo -> guarda res://vfx_demo.tscn: los 6 emisores separados sobre un
          suelo standard + sol + labels, para captura QA con ARGOS.
          En demo los one_shot se loopean (one_shot=false, resto intacto)
          para que una captura siempre pille el burst.

Presets (calibrados; los numeros viven solo aqui y en
skills/argos/references/vfx.md):
  impact   explosión one-shot cálida (explosiveness 1.0, spread 180).
  pickup   destello breve + partículas ascendentes doradas.
  smoke    humo gris en loop, gravity leve (buoyancy) + turbulencia (anem).
  fire     llamas naranja/rojo, emisión alta, spread chico, vida corta.
  dust     polvo escaso y lento en un área amplia.
  sparkle  brillos suaves que nacen y mueren.

Uso:
  python3 argos_vfx.py <proj> emit --preset impact [--out res://vfx/impact.tscn]
  python3 argos_vfx.py <proj> demo [--out res://vfx_demo.tscn]

QA: abre la demo con ARGOS (windowed) y captura A/B tras editar presets
(ver references/vfx.md). Los colores están en sRGB y el builder los
convierte a linear (pow 2.2) — lección 4.8.
"""
import argparse
import json
import os
import pathlib
import subprocess
import sys

PRESET_ORDER = ["impact", "pickup", "smoke", "fire", "dust", "sparkle"]

PRESETS = {
    "impact": {
        "label": "Explosión one-shot cálida",
        "amount": 40, "lifetime": 0.55, "one_shot": True,
        "explosiveness": 1.0,
        "direction": [0.0, 1.0, 0.0], "spread": 180.0,
        "velocity_min": 4.0, "velocity_max": 9.0,
        "gravity": [0.0, -9.8, 0.0], "damping": [1.0, 3.0],
        "scale_min": 0.6, "scale_max": 1.1,
        "scale_curve": [[0.0, 1.0], [1.0, 0.15]],
        "ramp": [[0.0, [1.0, 0.95, 0.82], 1.0],
                 [0.25, [1.0, 0.62, 0.22], 1.0],
                 [1.0, [0.75, 0.22, 0.05], 0.0]],
        "emission": {"shape": "sphere", "radius": 0.15},
        "draw_size": 0.35, "blend": "add", "local_coords": False,
    },
    "pickup": {
        "label": "Destello pickup (chispas ascendentes)",
        "amount": 18, "lifetime": 0.4, "one_shot": True,
        "explosiveness": 0.95,
        "direction": [0.0, 1.0, 0.0], "spread": 35.0,
        "velocity_min": 2.2, "velocity_max": 4.2,
        "gravity": [0.0, -3.0, 0.0],
        "scale_min": 0.3, "scale_max": 0.8,
        "scale_curve": [[0.0, 1.0], [1.0, 0.1]],
        "ramp": [[0.0, [1.0, 0.90, 0.35], 1.0],
                 [0.4, [1.0, 0.85, 0.25], 1.0],
                 [1.0, [1.0, 0.80, 0.15], 0.0]],
        "emission": {"shape": "sphere", "radius": 0.1},
        "draw_size": 0.16, "blend": "add", "local_coords": False,
    },
    "smoke": {
        "label": "Humo gris en loop (buoyancy leve + anemómetro)",
        "amount": 26, "lifetime": 2.4, "one_shot": False,
        "explosiveness": 0.1,
        "direction": [0.0, 1.0, 0.0], "spread": 12.0,
        "velocity_min": 0.7, "velocity_max": 1.3,
        "gravity": [0.0, 0.35, 0.0],
        "turbulence": {"strength": 1.0, "scale": 2.0},
        "scale_min": 0.5, "scale_max": 1.1,
        "scale_curve": [[0.0, 0.35], [1.0, 1.0]],
        "ramp": [[0.0, [0.32, 0.32, 0.34], 0.0],
                 [0.12, [0.45, 0.45, 0.48], 0.55],
                 [1.0, [0.62, 0.62, 0.66], 0.0]],
        "emission": {"shape": "box", "extents": [0.25, 0.05, 0.25]},
        "draw_size": 0.5, "blend": "alpha", "local_coords": True,
    },
    "fire": {
        "label": "Fuego naranja/rojo en loop (emisión alta, vida corta)",
        "amount": 64, "lifetime": 0.45, "one_shot": False,
        "explosiveness": 0.2,
        "direction": [0.0, 1.0, 0.0], "spread": 8.0,
        "velocity_min": 1.8, "velocity_max": 3.4,
        "gravity": [0.0, 1.6, 0.0],
        "scale_min": 0.4, "scale_max": 0.95,
        "scale_curve": [[0.0, 1.0], [1.0, 0.2]],
        "ramp": [[0.0, [1.0, 0.55, 0.15], 1.0],
                 [0.35, [1.0, 0.30, 0.06], 0.9],
                 [1.0, [0.55, 0.08, 0.02], 0.0]],
        "emission": {"shape": "box", "extents": [0.12, 0.02, 0.12]},
        "draw_size": 0.24, "blend": "add", "local_coords": True,
    },
    "dust": {
        "label": "Polvo escaso y lento (área amplia)",
        "amount": 10, "lifetime": 3.6, "one_shot": False,
        "explosiveness": 0.0,
        "direction": [0.7, 0.25, 0.2], "spread": 45.0,
        "velocity_min": 0.15, "velocity_max": 0.4,
        "gravity": [0.0, -0.08, 0.0],
        "scale_min": 0.12, "scale_max": 0.35,
        "scale_curve": [[0.0, 0.3], [0.4, 1.0], [1.0, 0.6]],
        "ramp": [[0.0, [0.72, 0.66, 0.55], 0.0],
                 [0.2, [0.75, 0.70, 0.60], 0.30],
                 [1.0, [0.80, 0.75, 0.65], 0.0]],
        "emission": {"shape": "box", "extents": [1.6, 0.12, 1.6]},
        "draw_size": 0.12, "blend": "alpha", "local_coords": True,
    },
    "sparkle": {
        "label": "Destellos suaves (brillo crepuscular)",
        "amount": 22, "lifetime": 1.4, "one_shot": False,
        "explosiveness": 0.15,
        "direction": [0.0, 1.0, 0.0], "spread": 60.0,
        "velocity_min": 0.4, "velocity_max": 1.1,
        "gravity": [0.0, -0.9, 0.0],
        "scale_min": 0.10, "scale_max": 0.28,
        "scale_curve": [[0.0, 0.2], [0.2, 1.0], [1.0, 0.0]],
        "ramp": [[0.0, [1.0, 0.96, 0.78], 0.0],
                 [0.2, [1.0, 0.95, 0.70], 1.0],
                 [0.8, [1.0, 0.90, 0.55], 0.9],
                 [1.0, [1.0, 0.85, 0.40], 0.0]],
        "emission": {"shape": "sphere", "radius": 0.7},
        "draw_size": 0.09, "blend": "add", "local_coords": True,
    },
}

BUILDER = r'''extends SceneTree
# Builder ARGOS_VFX (generado por tools/argos_vfx.py).
# Construye GPUParticles3D calibrados (emit) o la demo con los 6 emisores
# y guarda escenas autocontenidas via PackedScene/ResourceSaver.

func _init() -> void:
	var cfg: Dictionary = JSON.parse_string(FileAccess.get_file_as_string("res://.argos_vfx_cfg.json"))
	var out: Dictionary = {"mode": cfg["mode"]}
	var node: Node
	if cfg["mode"] == "emit":
		node = _build_particles(cfg["preset"], "Vfx_" + String(cfg["preset_name"]), false)
	else:
		node = _build_demo(cfg)
	var ps := PackedScene.new()
	var perr: int = ps.pack(node)
	if perr != OK:
		print("ARGOS_VFX ", JSON.stringify({"ok": false, "error": "pack_failed", "code": perr}))
		quit(1)
		return
	var serr: int = ResourceSaver.save(ps, cfg["out"])
	out["ok"] = (serr == OK)
	out["code"] = serr
	out["out"] = cfg["out"]
	out["preset"] = String(cfg["preset_name"]) if cfg["mode"] == "emit" else "demo"
	print("ARGOS_VFX ", JSON.stringify(out))
	quit(0 if out["ok"] else 1)


func _col(v: Variant, alpha: float = 1.0) -> Color:
	# Presets en sRGB (lo que el ojo espera en el PNG); Godot usa colores
	# como energía LINEAL. Sin pow 2.2 los presets salen lavados (lección 4.8).
	var a: Array = v
	return Color(pow(float(a[0]), 2.2), pow(float(a[1]), 2.2), pow(float(a[2]), 2.2), alpha)


func _ramp_tex(p: Dictionary) -> GradientTexture1D:
	var g := Gradient.new()
	var offs := PackedFloat32Array()
	var cols := PackedColorArray()
	for pt in p["ramp"]:
		offs.append(float(pt[0]))
		cols.append(_col(pt[1], float(pt[2])))
	g.offsets = offs
	g.colors = cols
	var t := GradientTexture1D.new()
	t.gradient = g
	return t


func _curve_tex(points: Array) -> CurveTexture:
	var c := Curve.new()
	for pt in points:
		c.add_point(Vector2(float(pt[0]), float(pt[1])))
	var t := CurveTexture.new()
	t.curve = c
	return t


func _draw_quad(p: Dictionary) -> QuadMesh:
	var m := StandardMaterial3D.new()
	m.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	m.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	# Sin vertex_color_use_as_albedo el COLOR del process material
	# (color_ramp) nunca llega al quad: partículas blancas fijas.
	m.vertex_color_use_as_albedo = true
	m.billboard_mode = BaseMaterial3D.BILLBOARD_PARTICLES
	if p["blend"] == "add":
		m.blend_mode = BaseMaterial3D.BLEND_MODE_ADD
	var q := QuadMesh.new()
	q.size = Vector2(float(p["draw_size"]), float(p["draw_size"]))
	q.material = m
	return q


func _build_particles(p: Dictionary, node_name: String, loop_one_shot: bool) -> GPUParticles3D:
	var q: Dictionary = p.duplicate()
	if loop_one_shot:
		# Solo en demo: loopear los one_shot para que la captura pille el burst.
		q["one_shot"] = false
	var n := GPUParticles3D.new()
	n.name = node_name
	n.amount = int(q["amount"])
	n.lifetime = float(q["lifetime"])
	n.one_shot = bool(q["one_shot"])
	n.explosiveness = float(q["explosiveness"])
	n.local_coords = bool(q["local_coords"])
	n.emitting = true
	var mat := ParticleProcessMaterial.new()
	var d: Array = q["direction"]
	mat.direction = Vector3(float(d[0]), float(d[1]), float(d[2]))
	mat.spread = float(q["spread"])
	mat.initial_velocity_min = float(q["velocity_min"])
	mat.initial_velocity_max = float(q["velocity_max"])
	var gv: Array = q["gravity"]
	mat.gravity = Vector3(float(gv[0]), float(gv[1]), float(gv[2]))
	mat.scale_min = float(q["scale_min"])
	mat.scale_max = float(q["scale_max"])
	# scale_curve SIEMPRE asignada junto a scale_min/max: el escalado de la
	# vida se aplica sobre la curva (sin ella varias 4.x no escalan nada).
	mat.scale_curve = _curve_tex(q["scale_curve"])
	mat.color_ramp = _ramp_tex(q)
	var em: Dictionary = q["emission"]
	if em["shape"] == "sphere":
		mat.emission_shape = ParticleProcessMaterial.EMISSION_SHAPE_SPHERE
		mat.emission_sphere_radius = float(em["radius"])
	else:
		mat.emission_shape = ParticleProcessMaterial.EMISSION_SHAPE_BOX
		var ex: Array = em["extents"]
		mat.emission_box_extents = Vector3(float(ex[0]), float(ex[1]), float(ex[2]))
	if q.has("damping"):
		mat.damping_min = float(q["damping"][0])
		mat.damping_max = float(q["damping"][1])
	if q.has("turbulence"):
		mat.turbulence_enabled = true
		mat.turbulence_noise_strength = float(q["turbulence"]["strength"])
		mat.turbulence_noise_scale = float(q["turbulence"]["scale"])
	n.process_material = mat
	n.draw_pass_1 = _draw_quad(q)
	# AABB generosa calculada del preset: la default recorta partículas
	# en vuelo y el efecto "desaparece" a mitad (pitfall clásico).
	var reach := float(q["velocity_max"]) * float(q["lifetime"]) + 1.5 * float(q["draw_size"])
	var drop: float = abs(float(gv[1])) * float(q["lifetime"]) * float(q["lifetime"]) * 0.5
	var em_r := 0.0
	if em["shape"] == "sphere":
		em_r = float(em["radius"])
	else:
		var ex2: Array = em["extents"]
		em_r = max(float(ex2[0]), max(float(ex2[1]), float(ex2[2])))
	# Nota GDScript: max() devuelve Variant y ':=' inferiría Variant
	# (warning tratado como error en 4.8); clamp manual en float puro.
	var he := reach + drop + em_r + 1.0
	if he < 2.0:
		he = 2.0
	n.visibility_aabb = AABB(Vector3(-he, -he, -he), Vector3(2.0 * he, 2.0 * he, 2.0 * he))
	return n


func _own(n: Node, root: Node) -> void:
	for c in n.get_children(false):
		c.owner = root
		_own(c, root)


func _label(txt: String, pos: Vector3, tint: Color) -> Label3D:
	var l := Label3D.new()
	l.name = "Label_" + txt
	l.text = txt
	l.font_size = 48
	l.pixel_size = 0.01
	l.modulate = tint
	# SpriteBase3D.billboard es un enum BaseMaterial3D.BillboardMode, no bool.
	l.billboard = BaseMaterial3D.BILLBOARD_ENABLED
	l.no_depth_test = true
	l.position = pos
	return l


func _build_demo(cfg: Dictionary) -> Node3D:
	var root := Node3D.new()
	root.name = "VfxDemo"

	var floor_m := MeshInstance3D.new()
	floor_m.name = "Floor"
	var bm := BoxMesh.new()
	bm.size = Vector3(60, 0.4, 60)
	var fmat := StandardMaterial3D.new()
	fmat.albedo_color = _col([0.38, 0.36, 0.33])
	fmat.roughness = 0.9
	bm.material = fmat
	floor_m.mesh = bm
	floor_m.position = Vector3(0, -0.2, 0)
	root.add_child(floor_m)

	var sun := DirectionalLight3D.new()
	sun.name = "Sun"
	sun.light_energy = 1.3
	sun.light_color = _col([1.0, 0.96, 0.9])
	sun.rotation_degrees = Vector3(-48, -30, 0)
	root.add_child(sun)

	var order: Array = cfg["order"]
	var i := 0
	for preset_name in order:
		var x := (float(i) - float(order.size() - 1) * 0.5) * 3.4
		var p: Dictionary = cfg["presets"][preset_name]
		var v := _build_particles(p, "Vfx_" + String(preset_name), true)
		v.position = Vector3(x, 0.25, 0)
		root.add_child(v)
		root.add_child(_label(String(preset_name), Vector3(x, 1.8, 0), _col(p["ramp"][0][1])))
		i += 1

	var cam := Camera3D.new()
	cam.name = "Camera"
	cam.position = Vector3(0, 4.8, 14.0)
	root.add_child(cam)
	cam.look_at(Vector3(0, 0.9, 0), Vector3.UP)

	_own(root, root)
	return root
'''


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


def _make_cfg(mode: str, preset_name: str, out: str) -> dict:
    cfg = {"mode": mode, "out": out}
    if mode == "emit":
        cfg["preset_name"] = preset_name
        cfg["preset"] = PRESETS[preset_name]
    else:
        cfg["order"] = list(PRESET_ORDER)
        cfg["presets"] = PRESETS
    return cfg


def run(project: str, mode: str, preset_name: str, out: str,
        godot: str = "", timeout_s: int = 120) -> int:
    proj = pathlib.Path(project).resolve()
    if not (proj / "project.godot").exists():
        print(json.dumps({"ok": False, "error": "no_project", "detail": str(proj)}))
        return 1
    if not (out.startswith("res://") and out.endswith(".tscn")):
        print(json.dumps({"ok": False, "error": "bad_out", "detail": out,
                          "hint": "usa res://... .tscn"}))
        return 1
    cfg = _make_cfg(mode, preset_name, out)
    rel = out[len("res://"):]
    base = os.path.dirname(rel)
    if base:
        (proj / base).mkdir(parents=True, exist_ok=True)
    (proj / ".argos_vfx_cfg.json").write_text(json.dumps(cfg), encoding="utf-8")
    builder_rel = ".argos_vfx_build.gd"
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
    except FileNotFoundError:
        print(json.dumps({"ok": False, "error": "no_godot", "detail": cmd[0]}))
        _cleanup(proj, builder_rel, keep=True)
        return 1

    result = None
    for line in (proc.stdout or "").splitlines():
        if line.startswith("ARGOS_VFX "):
            try:
                result = json.loads(line[len("ARGOS_VFX "):])
            except ValueError:
                pass
    ok = bool(result and result.get("ok")) and proc.returncode == 0
    if result is None:
        result = {"ok": False, "error": "no_builder_output",
                  "returncode": proc.returncode,
                  "stderr_tail": (proc.stderr or "")[-600:],
                  "stdout_tail": (proc.stdout or "")[-600:]}
    result["ok"] = ok
    result["preset"] = preset_name if mode == "emit" else "demo"
    result["preset_label"] = (PRESETS[preset_name]["label"] if mode == "emit"
                              else "Demo: 6 emisores sobre suelo standard")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    _cleanup(proj, builder_rel, keep=not ok)
    return 0 if ok else 1


def _cleanup(proj: pathlib.Path, builder_rel: str, keep: bool) -> None:
    if keep:
        return
    for rel in (builder_rel, ".argos_vfx_cfg.json"):
        try:
            (proj / rel).unlink()
        except OSError:
            pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("project")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("emit")
    sp.add_argument("--preset", default="impact", choices=list(PRESET_ORDER))
    sp.add_argument("--out")
    sp.add_argument("--godot", default="")
    sp.add_argument("--timeout", type=int, default=120)
    sp = sub.add_parser("demo")
    sp.add_argument("--out")
    sp.add_argument("--godot", default="")
    sp.add_argument("--timeout", type=int, default=120)
    args = ap.parse_args(argv)
    if args.cmd == "emit":
        out = args.out or ("res://vfx/%s.tscn" % args.preset)
        return run(args.project, "emit", args.preset, out, args.godot,
                   args.timeout)
    out = args.out or "res://vfx_demo.tscn"
    return run(args.project, "demo", "", out, args.godot, args.timeout)


if __name__ == "__main__":
    sys.exit(main())
