#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""argos_shaders.py — pack de shaders de juego (texto) para proyectos Godot 4.8.

Los shaders SON texto: `mat` escribe res://shaders/<preset>.gdshader directo
(sin builder). Solo `demo` corre un builder GDScript temporal headless que
arma res://shaders_demo.tscn + un ShaderMaterial .tres por preset.

Presets (todos spatial, 4.8, hints source_color/range, defaults usables):
  hit_flash  flash de impacto: albedo + flash_color*flash_amount (+emission).
  outline    casco invertido: unshaded/cull_front, VERTEX += NORMAL*width.
  dissolve   disolucion 0..1 con value-noise 3D propio y alpha scissor.
  rim        rim light fresnel con rim_color/rim_energy/rim_power.

Uso:
  python3 argos_shaders.py <proj> mat --preset outline [--out res://shaders/]
  python3 argos_shaders.py <proj> demo [--preset outline] [--out res://shaders_demo.tscn]

QA: corre `demo` (esferas con cada preset + luz + cámara), abre la escena con
ARGOS (windowed) y captura A/B; los defaults vivos se setean en la escena
(flash 0.85, dissolve 0.45, etc.), los colores quedan con los del .gdshader.
"""
import argparse
import json
import os
import pathlib
import subprocess
import sys

PRESETS = {
    "hit_flash": {
        "label": "Flash de impacto (aditivo)",
        "demo_params": {"flash_amount": 0.85},
        "shader": r'''// hit_flash — ARGOS shaders pack (Godot 4.8).
// Flash de impacto: blending aditivo simple del color de flash sobre el
// albedo, mas emission para que se lea con poca luz (y el glow lo capte).
// Anima flash_amount 0.85 -> 0.0 en ~0.15 s con un Tween al recibir dano.
shader_type spatial;
render_mode diffuse_burley, specular_schlick_ggx;

group_uniforms base;
uniform vec4 albedo_color : source_color = vec4(0.55, 0.55, 0.60, 1.0);
uniform sampler2D albedo_texture : source_color, hint_default_white, filter_linear_mipmap;
uniform float roughness : hint_range(0.0, 1.0) = 0.6;
group_uniforms flash;
// Color del flash en sRGB (hint source_color: Godot lo pasa a linear).
uniform vec4 flash_color : source_color = vec4(1.0, 0.45, 0.15, 1.0);
// 0 = material normal, 1 = flash total.
uniform float flash_amount : hint_range(0.0, 1.0) = 0.0;
group_uniforms;

void fragment() {
	vec3 base = albedo_color.rgb * texture(albedo_texture, UV).rgb;
	// Aditivo: el flash empuja el albedo hacia la saturacion (no lo reemplaza).
	ALBEDO = base + flash_color.rgb * flash_amount;
	ROUGHNESS = roughness;
	EMISSION = flash_color.rgb * flash_amount;
}
''',
    },
    "outline": {
        "label": "Contorno (casco invertido)",
        "demo_params": {"outline_width": 0.05},
        "shader": r'''// outline — ARGOS shaders pack (Godot 4.8).
// Casco invertido: cull_front + crecer vertices por la normal. Ponlo en un
// MeshInstance3D DUPLICADO sobre el original (misma pose, escala +1) o como
// next_pass. Mallas de normales duras (BoxMesh) parten el contorno en las
// aristas: usa mallas suaves (SphereMesh, CapsuleMesh, personajes).
shader_type spatial;
render_mode unshaded, cull_front;

// Color del contorno en sRGB (hint source_color: Godot lo pasa a linear).
uniform vec4 outline_color : source_color = vec4(0.04, 0.045, 0.09, 1.0);
// Grosor en metros de espacio objeto (escala con el mesh; 0.03 = 3 cm).
uniform float outline_width : hint_range(0.0, 0.2) = 0.03;

void vertex() {
	// VERTEX/NORMAL estan en espacio objeto: crece el casco alrededor del mesh.
	VERTEX += NORMAL * outline_width;
}

void fragment() {
	// unshaded: ALBEDO se dibuja tal cual, sin luz.
	ALBEDO = outline_color.rgb;
}
''',
    },
    "dissolve": {
        "label": "Disolución con ruido",
        "demo_params": {"dissolve": 0.45},
        "shader": r'''// dissolve — ARGOS shaders pack (Godot 4.8).
// Disuelve 0->1 con value-noise 3D propio (sin textura) sobre la posicion
// objeto: sigue al mesh al moverse/rotarse/escalarse. Corte con ALPHA +
// ALPHA_SCISSOR (alpha discard): el material se queda en la cola opaca y la
// sombra se disuelve con el mesh. Anima `dissolve` 0 -> 1 (muerte, spawn).
shader_type spatial;
render_mode cull_disabled, depth_draw_opaque, diffuse_burley, specular_schlick_ggx;

group_uniforms base;
uniform vec4 albedo_color : source_color = vec4(0.70, 0.72, 0.78, 1.0);
uniform sampler2D albedo_texture : source_color, hint_default_white, filter_linear_mipmap;
uniform float roughness : hint_range(0.0, 1.0) = 0.6;
group_uniforms dissolve;
// 0 = mesh intacto, 1 = desaparecido por completo.
uniform float dissolve : hint_range(0.0, 1.0) = 0.0;
// Frecuencia del ruido (celdas por unidad de espacio objeto).
uniform float noise_scale : hint_range(0.1, 20.0) = 3.0;
// Ancho de la banda que brilla en el borde del corte.
uniform float edge_width : hint_range(0.0, 0.5) = 0.08;
// Color del borde en sRGB (hint source_color: Godot lo pasa a linear).
uniform vec4 edge_color : source_color = vec4(1.0, 0.55, 0.10, 1.0);
// Multiplicador HDR: >1 para que el glow del Environment lo recoja.
uniform float edge_emission : hint_range(0.0, 16.0) = 4.0;
group_uniforms;

varying vec3 obj_pos;

// Hash 3D sin sin() (IQ): estable incluso en precision media.
float hash3(vec3 p) {
	p = fract(p * vec3(0.1031, 0.1030, 0.0973));
	p += dot(p, p.yxz + vec3(33.33, 33.33, 33.33));
	return fract((p.x + p.y) * p.z);
}

// Value-noise 3D: hash en las 8 esquinas + interpolacion trilineal (fade quintico).
float noise3(vec3 p) {
	vec3 i = floor(p);
	vec3 f = fract(p);
	f = f * f * f * (f * (f * 6.0 - 15.0) + 10.0);
	float n000 = hash3(i);
	float n100 = hash3(i + vec3(1.0, 0.0, 0.0));
	float n010 = hash3(i + vec3(0.0, 1.0, 0.0));
	float n110 = hash3(i + vec3(1.0, 1.0, 0.0));
	float n001 = hash3(i + vec3(0.0, 0.0, 1.0));
	float n101 = hash3(i + vec3(1.0, 0.0, 1.0));
	float n011 = hash3(i + vec3(0.0, 1.0, 1.0));
	float n111 = hash3(i + vec3(1.0, 1.0, 1.0));
	return mix(
		mix(mix(n000, n100, f.x), mix(n010, n110, f.x), f.y),
		mix(mix(n001, n101, f.x), mix(n011, n111, f.x), f.y), f.z);
}

void vertex() {
	obj_pos = VERTEX;
}

void fragment() {
	float n = noise3(obj_pos * noise_scale);
	// Umbral con margen: dissolve=0 deja todo visible, 1 borra hasta n<1.
	float thr = mix(-0.05, 1.05, dissolve);
	float d = n - thr;
	float edge = 1.0 - smoothstep(0.0, max(edge_width, 0.001), d);
	vec3 base = albedo_color.rgb * texture(albedo_texture, UV).rgb;
	// cull_disabled: al abrirse el corte se ve el interior; oscurecelo.
	if (!FRONT_FACING) {
		base *= 0.15;
	}
	ALBEDO = base * (1.0 - edge);
	ROUGHNESS = roughness;
	EMISSION = edge_color.rgb * edge * edge_emission;
	ALPHA = step(0.0, d);
	ALPHA_SCISSOR_THRESHOLD = 0.5;
}
''',
    },
    "rim": {
        "label": "Rim light (fresnel)",
        "demo_params": {"rim_energy": 2.5},
        "shader": r'''// rim — ARGOS shaders pack (Godot 4.8).
// Rim light fresnel: el borde contra el silueteado brilla con rim_color x
// rim_energy. rim_energy > 1 + glow del Environment = halo estilo anime.
// Marca enemigos en sombra, objetos interactuables, seleccion.
shader_type spatial;
render_mode diffuse_burley, specular_schlick_ggx;

group_uniforms base;
uniform vec4 albedo_color : source_color = vec4(0.06, 0.07, 0.10, 1.0);
uniform sampler2D albedo_texture : source_color, hint_default_white, filter_linear_mipmap;
uniform float roughness : hint_range(0.0, 1.0) = 0.5;
group_uniforms rim;
// Color del borde en sRGB (hint source_color: Godot lo pasa a linear).
uniform vec4 rim_color : source_color = vec4(0.35, 0.75, 1.0, 1.0);
// Energia del borde; >1 sale del rango LDR y el glow lo recoge.
uniform float rim_energy : hint_range(0.0, 8.0) = 1.5;
// Concentracion del fresnel: mayor = banda mas fina pegada al contorno.
uniform float rim_power : hint_range(0.5, 16.0) = 3.0;
group_uniforms;

void fragment() {
	// NORMAL y VIEW ya estan en espacio vista: este es el fresnel clasico.
	float fres = pow(1.0 - clamp(dot(NORMAL, VIEW), 0.0, 1.0), rim_power);
	vec3 base = albedo_color.rgb * texture(albedo_texture, UV).rgb;
	ALBEDO = base;
	ROUGHNESS = roughness;
	EMISSION = rim_color.rgb * fres * rim_energy;
}
''',
    },
}

BUILDER = r'''extends SceneTree
# Builder ARGOS_SHADERS (generado por tools/argos_shaders.py).
# Escena demo (esferas + luz + camara) y ShaderMaterial .tres por preset,
# todo con ResourceSaver. Nada de .tres/.tscn a mano.

func _col(v: Variant) -> Color:
	# Presets en sRGB (lo que el ojo espera en el PNG); Godot usa colores
	# como energia LINEAL. Sin esta conversion los tonos salen lavados.
	var a: Array = v
	return Color(pow(a[0], 2.2), pow(a[1], 2.2), pow(a[2], 2.2))

func _own(n: Node, root: Node) -> void:
	for c in n.get_children(false):
		c.owner = root
		_own(c, root)

func _sphere(name: String, pos: Vector3, mat: Material) -> MeshInstance3D:
	var mi := MeshInstance3D.new()
	mi.name = name
	var sm := SphereMesh.new()
	sm.radius = 1.0
	sm.height = 2.0
	sm.radial_segments = 48
	sm.rings = 24
	sm.material = mat
	mi.mesh = sm
	mi.position = pos
	return mi

func _init() -> void:
	var cfg: Dictionary = JSON.parse_string(FileAccess.get_file_as_string("res://.argos_shaders_cfg.json"))
	var presets: Array = cfg["presets"]
	var out: Dictionary = {"preset": cfg["preset_label"], "presets": presets,
		"shaders_loaded": {}, "materials": {}}
	var root := Node3D.new()
	root.name = "ShadersDemo"

	var light := DirectionalLight3D.new()
	light.name = "Light"
	light.light_energy = cfg["light"]["energy"]
	light.light_color = _col(cfg["light"]["color"])
	var lrot: Array = cfg["light"]["rotation"]
	light.rotation_degrees = Vector3(lrot[0], lrot[1], lrot[2])
	root.add_child(light)

	var spacing := 3.0
	for i in presets.size():
		var pname: String = presets[i]
		var shader: Shader = load("res://shaders/" + pname + ".gdshader")
		if shader == null:
			out["shaders_loaded"][pname] = false
			continue
		out["shaders_loaded"][pname] = true
		var mat := ShaderMaterial.new()
		mat.shader = shader
		var params: Dictionary = cfg["params"][pname]
		for k in params:
			mat.set_shader_parameter(k, params[k])
		var mat_out: String = cfg["mat_dir"] + pname + ".tres"
		var merr := ResourceSaver.save(mat, mat_out)
		out["materials"][pname] = {"path": mat_out, "code": merr}
		var x := (i - (presets.size() - 1) * 0.5) * spacing
		if pname == "outline":
			# El casco invertido necesita la esfera base debajo: sin ella se
			# lee como una bola solida, no como contorno.
			var bm := StandardMaterial3D.new()
			bm.albedo_color = _col(cfg["inner_color"])
			bm.roughness = 0.85
			root.add_child(_sphere("Base_outline", Vector3(x, 1.0, 0.0), bm))
		root.add_child(_sphere("Sphere_" + pname, Vector3(x, 1.0, 0.0), mat))

	var cam := Camera3D.new()
	cam.name = "Camera"
	cam.position = Vector3(0.0, 2.2, 8.5)
	root.add_child(cam)
	cam.look_at(Vector3(0.0, 0.9, 0.0), Vector3.UP)

	_own(root, root)
	var ps := PackedScene.new()
	var perr := ps.pack(root)
	if perr != OK:
		print("ARGOS_SHADERS ", JSON.stringify({"ok": false, "error": "pack_failed", "code": perr}))
		quit(1)
		return
	var serr := ResourceSaver.save(ps, cfg["scene_out"])
	out["scene_out"] = cfg["scene_out"]
	out["scene_code"] = serr
	var ok := serr == OK
	for pname in out["shaders_loaded"]:
		ok = ok and out["shaders_loaded"][pname]
	for pname in out["materials"]:
		ok = ok and out["materials"][pname]["code"] == OK
	out["ok"] = ok
	print("ARGOS_SHADERS ", JSON.stringify(out))
	quit(0 if out["ok"] else 1)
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


def _res_to_fs(proj: pathlib.Path, res: str) -> pathlib.Path:
    rel = res[len("res://"):] if res.startswith("res://") else res
    return (proj / rel).resolve()


def _check_braces(text: str, name: str):
    """Guarda minimo: llaves balanceadas (los tests cubren el resto)."""
    depth = 0
    for ch in text:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        if depth < 0:
            break
    return depth == 0, name


def cmd_mat(proj: pathlib.Path, preset_name: str, out_dir: str) -> int:
    if not (proj / "project.godot").exists():
        print(json.dumps({"ok": False, "error": "no_project", "detail": str(proj)}))
        return 1
    p = PRESETS[preset_name]
    balanced, bad = _check_braces(p["shader"], preset_name)
    if not balanced:
        print(json.dumps({"ok": False, "error": "brace_imbalance", "preset": bad}))
        return 1
    target_dir = _res_to_fs(proj, out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    out_path = target_dir / (preset_name + ".gdshader")
    out_path.write_text(p["shader"], encoding="utf-8")
    res_out = "res://%s" % (out_path.relative_to(proj).as_posix())
    print(json.dumps({
        "ok": True,
        "preset": preset_name,
        "label": p["label"],
        "out": res_out,
        "outs": [res_out],
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_demo(proj: pathlib.Path, preset_names, out_scene: str,
             godot: str, timeout_s: int) -> int:
    if not (proj / "project.godot").exists():
        print(json.dumps({"ok": False, "error": "no_project", "detail": str(proj)}))
        return 1
    # Los .gdshader son texto: si falta alguno, se escribe directo (mat).
    for name in preset_names:
        fs = _res_to_fs(proj, "res://shaders/%s.gdshader" % name)
        if not fs.exists():
            fs.parent.mkdir(parents=True, exist_ok=True)
            fs.write_text(PRESETS[name]["shader"], encoding="utf-8")
    cfg = {
        "presets": preset_names,
        "preset_label": preset_names[0] if len(preset_names) == 1 else "all",
        "params": {n: PRESETS[n]["demo_params"] for n in preset_names},
        "light": {"energy": 1.1, "color": [1.0, 0.97, 0.92],
                  "rotation": [-50.0, -30.0, 0.0]},
        "inner_color": [0.35, 0.38, 0.42],
        "scene_out": out_scene,
        "mat_dir": "res://shaders/",
    }
    (proj / ".argos_shaders_cfg.json").write_text(
        json.dumps(cfg), encoding="utf-8")
    builder_rel = ".argos_shaders_build.gd"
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
        if line.startswith("ARGOS_SHADERS "):
            try:
                result = json.loads(line[len("ARGOS_SHADERS "):])
            except ValueError:
                pass
    ok = bool(result and result.get("ok")) and proc.returncode == 0
    if result is None:
        result = {"ok": False, "error": "no_builder_output",
                  "returncode": proc.returncode,
                  "stderr_tail": (proc.stderr or "")[-600:],
                  "stdout_tail": (proc.stdout or "")[-600:]}
    else:
        mats = result.get("materials", {})
        result["outs"] = [result.get("scene_out", out_scene)] + \
            [mats[n]["path"] for n in sorted(mats)]
        result["out"] = result.get("scene_out", out_scene)
    result["ok"] = ok
    print(json.dumps(result, ensure_ascii=False, indent=2))
    _cleanup(proj, builder_rel, keep=not ok)
    return 0 if ok else 1


def _cleanup(proj: pathlib.Path, builder_rel: str, keep: bool) -> None:
    if keep:
        return
    for rel in (builder_rel, ".argos_shaders_cfg.json"):
        try:
            (proj / rel).unlink()
        except OSError:
            pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("project")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("mat", help="escribe res://shaders/<preset>.gdshader")
    sp.add_argument("--preset", required=True, choices=sorted(PRESETS))
    sp.add_argument("--out", default="res://shaders/",
                    help="directorio destino (default res://shaders/)")

    dp = sub.add_parser("demo", help="escena .tscn demo headless (+ .tres)")
    dp.add_argument("--preset", choices=sorted(PRESETS), default=None,
                    help="solo ese preset; sin flag = los 4")
    dp.add_argument("--out", default="res://shaders_demo.tscn")
    dp.add_argument("--godot", default="")
    dp.add_argument("--timeout", type=int, default=120)
    args = ap.parse_args(argv)

    proj = pathlib.Path(args.project).resolve()
    if args.cmd == "mat":
        return cmd_mat(proj, args.preset, args.out)
    names = [args.preset] if args.preset else sorted(PRESETS)
    return cmd_demo(proj, names, args.out, args.godot, args.timeout)


if __name__ == "__main__":
    sys.exit(main())
