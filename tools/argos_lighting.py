#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""argos_lighting.py — kit de iluminación/sombras para proyectos Godot 4.8.

Dos comandos, ambos escriben un builder GDScript temporal y lo corren
headless (ResourceSaver genera los recursos: nunca .tres a mano):

  env     -> guarda un Environment (.tres) con un preset calibrado.
  lookdev -> guarda una escena lookdev (.tscn): guías oscura/blanca/espejo,
             suelo, sol preset + WorldEnvironment (y el .tres si aún no existe).

Presets (números medidos en sc-godot-rendering-lighting + ajuste 4.8):
  day      exterior diurno: AgX, sol 1.3, shadow_bias 0.05, blur 2.5.
  sunset   atardecer: cielo cálido, volumetric fog (anisotropy 0.7), glow 0.5.
  interior sala sellada: BG color, ambient bajo, SSAO light_affect 0.6,
           practical OmniLight3D cálido.
  night    noche: luna fría 0.25, ambient 0.15, glow 0.6.

Uso:
  python3 argos_lighting.py <proj> env --preset day [--out res://env_day.tres]
  python3 argos_lighting.py <proj> lookdev --preset sunset [--out res://lookdev.tscn]

QA: abre la escena con ARGOS (windowed) y captura con `capture-scene`;
mira el PNG: la esfera oscura debe mostrar forma, la blanca no clipping,
la espejo refleja el cielo (regla de las 3 guías).
"""
import argparse
import json
import os
import pathlib
import subprocess
import sys
import tempfile

PRESETS = {
    "day": {
        "label": "Exterior diurno",
        "sky": {"top": [0.37, 0.56, 0.78], "horizon": [0.78, 0.84, 0.87],
                "ground": [0.15, 0.13, 0.11], "sun": [1.00, 0.94, 0.84],
                "angle": 0.04, "energy": 1.0, "curve": 0.55},
        "bg": "sky",
        "ambient": {"mode": "bg", "energy": 0.25, "color": [1, 1, 1]},
        "tonemap": {"mode": "agx", "exposure": 1.0},
        "glow": {"enabled": True, "intensity": 0.22, "blend": "screen"},
        "fog": {"enabled": True, "density": 0.0004, "color": [0.75, 0.85, 0.95]},
        "volumetric": {"enabled": False},
        "ssao": {"enabled": True, "light_affect": 0.3},
        "sdfgi": False,
        "sun": {"energy": 1.9, "color": [1.0, 0.94, 0.84],
                "bias": 0.05, "normal_bias": 2.0, "blur": 0.9,
                "max_distance": 80.0, "blend_splits": True,
                "rotation": [-55.0, 35.0, 0.0]},
        "practical": None,
    },
    "sunset": {
        "label": "Atardecer",
        "sky": {"top": [0.22, 0.18, 0.38], "horizon": [0.98, 0.55, 0.25],
                "ground": [0.10, 0.08, 0.07], "sun": [1.00, 0.62, 0.35],
                "angle": 0.03, "energy": 1.0},
        "bg": "sky",
        "ambient": {"mode": "bg", "energy": 0.6, "color": [1, 1, 1]},
        "tonemap": {"mode": "agx", "exposure": 1.0},
        "glow": {"enabled": True, "intensity": 0.5, "blend": "screen"},
        "fog": {"enabled": True, "density": 0.004, "color": [0.95, 0.60, 0.38]},
        "volumetric": {"enabled": True, "density": 0.015, "anisotropy": 0.7},
        "ssao": {"enabled": True, "light_affect": 0.3},
        "sdfgi": False,
        "sun": {"energy": 0.9, "color": [1.0, 0.62, 0.35],
                "bias": 0.05, "normal_bias": 2.0, "blur": 2.5,
                "max_distance": 80.0, "blend_splits": True,
                "rotation": [-12.0, -25.0, 0.0]},
        "practical": None,
    },
    "interior": {
        "label": "Interior sellado",
        "sky": None,
        "bg": "color",
        "bg_color": [0.045, 0.045, 0.055],
        "ambient": {"mode": "color", "energy": 0.35, "color": [0.85, 0.82, 0.78]},
        "tonemap": {"mode": "agx", "exposure": 1.05},
        "glow": {"enabled": True, "intensity": 0.35, "blend": "screen"},
        "fog": {"enabled": False},
        "volumetric": {"enabled": False},
        "ssao": {"enabled": True, "light_affect": 0.6},
        "sdfgi": False,
        "sun": {"energy": 0.0, "color": [1, 1, 1],
                "bias": 0.05, "normal_bias": 2.0, "blur": 2.5,
                "max_distance": 40.0, "blend_splits": True,
                "rotation": [-45.0, 0.0, 0.0]},
        "practical": {"pos": [0.0, 4.0, 2.0], "energy": 6.0,
                      "color": [1.0, 0.80, 0.60], "range": 12.0},
    },
    "night": {
        "label": "Noche",
        "sky": {"top": [0.02, 0.03, 0.08], "horizon": [0.05, 0.07, 0.15],
                "ground": [0.02, 0.02, 0.03], "sun": [0.60, 0.70, 1.00],
                "angle": 0.04, "energy": 0.5},
        "bg": "sky",
        "ambient": {"mode": "bg", "energy": 0.15, "color": [0.6, 0.7, 1.0]},
        "tonemap": {"mode": "agx", "exposure": 1.1},
        "glow": {"enabled": True, "intensity": 0.6, "blend": "screen"},
        "fog": {"enabled": True, "density": 0.002, "color": [0.10, 0.14, 0.25]},
        "volumetric": {"enabled": False},
        "ssao": {"enabled": True, "light_affect": 0.4},
        "sdfgi": False,
        "sun": {"energy": 0.25, "color": [0.60, 0.70, 1.00],
                "bias": 0.05, "normal_bias": 2.0, "blur": 3.0,
                "max_distance": 60.0, "blend_splits": True,
                "rotation": [-45.0, -60.0, 0.0]},
        "practical": {"pos": [0.0, 4.5, 3.0], "energy": 4.0,
                      "color": [1.0, 0.85, 0.65], "range": 14.0},
    },
}

BUILDER = r'''extends SceneTree
# Builder ARGOS_LIGHTING (generado por tools/argos_lighting.py).
# Construye Environment (+Sky) y/o la escena lookdev y guarda con
# ResourceSaver. Nada de .tres a mano.

func _init() -> void:
	var cfg: Dictionary = JSON.parse_string(FileAccess.get_file_as_string("res://.argos_lighting_cfg.json"))
	var env := _build_env(cfg["preset"])
	var out: Dictionary = {"mode": cfg["mode"], "preset": cfg["preset_name"]}
	if cfg.get("save_env", false):
		var e := ResourceSaver.save(env, cfg["env_out"])
		out["env_saved"] = (e == OK)
		out["env_code"] = e
		out["env_out"] = cfg["env_out"]
	if cfg["mode"] == "lookdev":
		var root := _build_lookdev(env, cfg["preset"])
		var ps := PackedScene.new()
		var perr := ps.pack(root)
		if perr != OK:
			print("ARGOS_LIGHTING ", JSON.stringify({"ok": false, "error": "pack_failed", "code": perr}))
			quit(1)
			return
		var serr := ResourceSaver.save(ps, cfg["scene_out"])
		out["scene_saved"] = (serr == OK)
		out["scene_code"] = serr
		out["scene_out"] = cfg["scene_out"]
	var ok := true
	if cfg.get("save_env", false):
		ok = ok and out.get("env_saved", false)
	if cfg["mode"] == "lookdev":
		ok = ok and out.get("scene_saved", false)
	out["ok"] = ok
	print("ARGOS_LIGHTING ", JSON.stringify(out))
	quit(0 if out["ok"] else 1)


func _col(v: Variant) -> Color:
	# Presets en sRGB (lo que el ojo/revisor espera en el PNG); Godot usa
	# colores como energia LINEAR. Sin esta conversion los cielos salen
	# 'lavados' (QA ronda 5: el cenit #5E8FC8 nunca se leia profundo).
	var a: Array = v
	return Color(pow(a[0], 2.2), pow(a[1], 2.2), pow(a[2], 2.2))


func _build_env(p: Dictionary) -> Environment:
	var env := Environment.new()
	var tm := {"agx": Environment.TONE_MAPPER_AGX, "aces": Environment.TONE_MAPPER_ACES,
			"filmic": Environment.TONE_MAPPER_FILMIC, "linear": Environment.TONE_MAPPER_LINEAR}
	env.tonemap_mode = tm[p["tonemap"]["mode"]]
	env.tonemap_exposure = p["tonemap"]["exposure"]
	if p["bg"] == "sky":
		var mat := ProceduralSkyMaterial.new()
		mat.sky_top_color = _col(p["sky"]["top"])
		mat.sky_horizon_color = _col(p["sky"]["horizon"])
		if p["sky"].has("curve"):
			mat.sky_curve = p["sky"]["curve"]
		mat.ground_bottom_color = _col(p["sky"]["ground"])
		mat.ground_horizon_color = _col(p["sky"]["ground"])
		mat.sun_angle_max = p["sky"]["angle"]
		# Godot 4.8: sun_energy removido -> energy_multiplier + sun_curve
		mat.energy_multiplier = p["sky"]["energy"]
		var sky := Sky.new()
		sky.sky_material = mat
		env.background_mode = Environment.BG_SKY
		env.sky = sky
	else:
		env.background_mode = Environment.BG_COLOR
		env.background_color = _col(p["bg_color"])
	var am := {"bg": Environment.AMBIENT_SOURCE_BG, "color": Environment.AMBIENT_SOURCE_COLOR,
			"sky": Environment.AMBIENT_SOURCE_SKY}
	env.ambient_light_source = am[p["ambient"]["mode"]]
	env.ambient_light_energy = p["ambient"]["energy"]
	if p["ambient"]["mode"] == "color":
		env.ambient_light_color = _col(p["ambient"]["color"])
	var gb := {"screen": Environment.GLOW_BLEND_MODE_SCREEN, "additive": Environment.GLOW_BLEND_MODE_ADDITIVE,
			"softlight": Environment.GLOW_BLEND_MODE_SOFTLIGHT}
	env.glow_enabled = p["glow"]["enabled"]
	env.glow_intensity = p["glow"]["intensity"]
	env.glow_blend_mode = gb[p["glow"]["blend"]]
	env.fog_enabled = p["fog"]["enabled"]
	if p["fog"]["enabled"]:
		env.fog_light_color = _col(p["fog"]["color"])
		env.fog_density = p["fog"]["density"]
	env.volumetric_fog_enabled = p["volumetric"]["enabled"]
	if p["volumetric"]["enabled"]:
		env.volumetric_fog_density = p["volumetric"]["density"]
		env.volumetric_fog_anisotropy = p["volumetric"]["anisotropy"]
	env.ssao_enabled = p["ssao"]["enabled"]
	env.ssao_light_affect = p["ssao"]["light_affect"]
	env.sdfgi_enabled = p["sdfgi"]
	return env


func _mat(albedo: Color, metallic: float, rough: float) -> StandardMaterial3D:
	var m := StandardMaterial3D.new()
	m.albedo_color = albedo
	m.metallic = metallic
	m.roughness = rough
	return m


func _sphere(name: String, pos: Vector3, mat: Material) -> MeshInstance3D:
	var mi := MeshInstance3D.new()
	mi.name = name
	var sm := SphereMesh.new()
	sm.radius = 1.0
	sm.height = 2.0
	sm.material = mat
	mi.mesh = sm
	mi.position = pos
	return mi


func _own(n: Node, root: Node) -> void:
	for c in n.get_children(false):
		c.owner = root
		_own(c, root)


func _build_lookdev(env: Environment, p: Dictionary) -> Node3D:
	var root := Node3D.new()
	root.name = "Lookdev"

	var we := WorldEnvironment.new()
	we.name = "WorldEnvironment"
	we.environment = env
	root.add_child(we)

	var sun := DirectionalLight3D.new()
	sun.name = "Sun"
	sun.light_energy = p["sun"]["energy"]
	sun.light_color = _col(p["sun"]["color"])
	sun.shadow_enabled = p["sun"]["energy"] > 0.0
	# Godot 4.8: directional_shadow_bias/normal_bias/blur fueron removidos;
	# el bias/blur va en las propiedades base de Light3D.
	sun.shadow_bias = p["sun"]["bias"]
	sun.shadow_normal_bias = p["sun"]["normal_bias"]
	sun.shadow_blur = p["sun"]["blur"]
	sun.directional_shadow_max_distance = p["sun"]["max_distance"]
	sun.directional_shadow_blend_splits = p["sun"]["blend_splits"]
	var rot: Array = p["sun"]["rotation"]
	sun.rotation_degrees = Vector3(rot[0], rot[1], rot[2])
	root.add_child(sun)

	var floor := MeshInstance3D.new()
	floor.name = "Floor"
	var bm := BoxMesh.new()
	# Suelo enorme: el borde del plano no debe verse en cuadro (QA ronda 1).
	bm.size = Vector3(80, 0.4, 80)
	bm.material = _mat(Color(0.35, 0.33, 0.30), 0.0, 0.9)
	floor.mesh = bm
	floor.position = Vector3(0, -0.2, 0)
	root.add_child(floor)

	root.add_child(_sphere("GuideDark", Vector3(-3, 1, 0), _mat(Color(0.04, 0.04, 0.045), 0.0, 0.7)))
	root.add_child(_sphere("GuideWhite", Vector3(0, 1, 0), _mat(Color(0.92, 0.92, 0.92), 0.0, 0.6)))
	root.add_child(_sphere("GuideMirror", Vector3(3, 1, 0), _mat(Color(1, 1, 1), 1.0, 0.05)))

	if p.get("practical") != null:
		var om := OmniLight3D.new()
		om.name = "Practical"
		var q: Dictionary = p["practical"]
		var pos3: Array = q["pos"]
		om.position = Vector3(pos3[0], pos3[1], pos3[2])
		om.light_energy = q["energy"]
		om.light_color = _col(q["color"])
		om.omni_range = q["range"]
		om.shadow_enabled = false
		root.add_child(om)

	var cam := Camera3D.new()
	cam.name = "Camera"
	# Mas alta/lejos y mirando un poco al frente: el gradiente cielo
	# (cenit->horizonte) entra en cuadro para el QA visual.
	cam.position = Vector3(0, 3.4, 11)
	root.add_child(cam)
	cam.look_at(Vector3(0, 0.8, -3), Vector3.UP)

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


def run(project: str, mode: str, preset_name: str, env_out: str,
        scene_out: str, godot: str, timeout_s: int = 120) -> int:
    proj = pathlib.Path(project).resolve()
    if not (proj / "project.godot").exists():
        print(json.dumps({"ok": False, "error": "no_project", "detail": str(proj)}))
        return 1
    preset = PRESETS[preset_name]
    save_env = bool(env_out)
    cfg = {
        "mode": mode,
        "preset_name": preset_name,
        "preset": preset,
        "save_env": save_env,
        "env_out": env_out or "",
        "scene_out": scene_out,
    }
    (proj / ".argos_lighting_cfg.json").write_text(
        json.dumps(cfg), encoding="utf-8")
    builder_rel = ".argos_lighting_build.gd"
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
        if line.startswith("ARGOS_LIGHTING "):
            try:
                result = json.loads(line[len("ARGOS_LIGHTING "):])
            except ValueError:
                pass
    ok = bool(result and result.get("ok")) and proc.returncode == 0
    if result is None:
        result = {"ok": False, "error": "no_builder_output",
                  "returncode": proc.returncode,
                  "stderr_tail": (proc.stderr or "")[-600:],
                  "stdout_tail": (proc.stdout or "")[-600:]}
    result["ok"] = ok
    result["preset_label"] = preset["label"]
    print(json.dumps(result, ensure_ascii=False, indent=2))
    _cleanup(proj, builder_rel, keep=not ok)
    return 0 if ok else 1


def _cleanup(proj: pathlib.Path, builder_rel: str, keep: bool) -> None:
    for rel in (builder_rel, ".argos_lighting_cfg.json"):
        try:
            (proj / rel).unlink()
        except OSError:
            pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("project")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("env", "lookdev"):
        sp = sub.add_parser(name)
        sp.add_argument("--preset", default="day", choices=sorted(PRESETS))
        sp.add_argument("--out")
        sp.add_argument("--godot", default="")
        sp.add_argument("--timeout", type=int, default=120)
    args = ap.parse_args(argv)
    if args.cmd == "env":
        out = args.out or ("res://env_%s.tres" % args.preset)
        return run(args.project, "env", args.preset, out, "", args.godot,
                   args.timeout)
    out = args.out or "res://lookdev.tscn"
    env_out = "res://env_%s.tres" % args.preset
    return run(args.project, "lookdev", args.preset, env_out, out,
               args.godot, args.timeout)


if __name__ == "__main__":
    sys.exit(main())
