#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""argos_ai.py — enemigos FSM (chaser/melee/ranged) con telegraphs calibrados.

Dos comandos. `enemy` escribe el GDScript fuente (FSM puro sobre
CharacterBody3D, sin dependencias de escena) y corre un builder headless que
empaqueta la escena con ResourceSaver/PackedScene: nunca .tscn a mano.
`demo` arma res://ai_demo.tscn con 1 melee + 1 chaser sobre suelo plano
(sin jugador: para captura basta el patrullaje, el FSM queda en PATROL).

Números calibrados por skills/argos/references/gameqa.md §8 (combate legible):
  windup mínimo 0.45 s enemigos normales, 0.9 s ranged (boss-like); primera
  mitad del windup trackea al objetivo y luego COMMIT; el telegraph se rellena
  EXACTO hasta el frame del golpe; el daño lo conecta el juego a la señal
  hit_landed(target) (hit-stop 0.04-0.05 s leve va del lado del receptor).

Uso:
  python3 tools/argos_ai.py <proj> enemy --preset chaser|melee|ranged [--out res://ai/]
  python3 tools/argos_ai.py <proj> demo [--out res://ai_demo.tscn] [--ai-dir res://ai/]

Salida JSON: {ok, out, preset, numbers:{windup_s, ...}} (enemy) y
{ok, out, enemies:[...]} (demo). QA y pitfalls: references/ai.md.
"""
import argparse
import json
import os
import pathlib
import subprocess
import sys

PRESETS = {
    "chaser": {
        "label": "perseguidor de contacto",
        "class_name": "EnemyChaser",
        "root_name": "EnemyChaser",
        "body": "capsule",
        "albedo": [0.22, 0.60, 0.85],
        "base_emission": [0.25, 0.85, 1.00],
        "base_energy": 0.35,
        "lock_target": False,
        "numbers": {
            "speed": 5.5, "detect_range": 14.0, "attack_range": 1.5,
            "windup_s": 0.45, "recover_s": 0.5, "hit_radius": 1.9,
            "patrol_speed": 1.6, "patrol_radius": 3.0,
        },
    },
    "melee": {
        "label": "melé con alcance de arma",
        "class_name": "EnemyMelee",
        "root_name": "EnemyMelee",
        "body": "capsule",
        "albedo": [0.72, 0.52, 0.26],
        "base_emission": [1.00, 0.70, 0.25],
        "base_energy": 0.35,
        "lock_target": False,
        "numbers": {
            "speed": 4.0, "detect_range": 10.0, "attack_range": 2.2,
            "windup_s": 0.45, "recover_s": 0.8, "hit_radius": 2.5,
            "patrol_speed": 1.4, "patrol_radius": 2.5,
        },
    },
    "ranged": {
        "label": "a distancia, windup boss-like",
        "class_name": "EnemyRanged",
        "root_name": "EnemyRanged",
        "body": "box",
        "albedo": [0.55, 0.35, 0.72],
        "base_emission": [0.70, 0.45, 1.00],
        "base_energy": 0.35,
        "lock_target": True,
        "numbers": {
            "speed": 3.0, "detect_range": 16.0, "attack_range": 14.0,
            "windup_s": 0.9, "recover_s": 1.2, "hit_radius": 1.6,
            "patrol_speed": 1.2, "patrol_radius": 2.0,
        },
    },
}

GD_TEMPLATE = r'''# enemy_@@PRESET@@.gd — FSM enemigo @@LABEL@@ (generado por tools/argos_ai.py).
# Godot 4.8 · GDScript puro sobre CharacterBody3D, sin dependencias de escena:
# el jugador se descubre por grupo ("player") y el daño lo conecta el juego a
# la señal hit_landed(target). Regenera con el tool; no edites a mano.
#
# FSM states: IDLE -> PATROL -> CHASE -> WINDUP -> ATTACK -> RECOVER.
# Números por skills/argos/references/gameqa.md §8 (combate legible): windup
# mínimo @@WINDUP@@ s, primera mitad trackea y luego COMMIT, telegraph que se
# rellena EXACTO hasta el frame del golpe.
class_name @@CLASS@@
extends CharacterBody3D

signal hit_landed(target: Node)
signal state_changed(old_state: int, new_state: int)

enum State { IDLE, PATROL, CHASE, WINDUP, ATTACK, RECOVER }

@export var speed: float = @@SPEED@@
@export var detect_range: float = @@DETECT@@
@export var attack_range: float = @@ATTACK@@
## gameqa §8: 0.45 s enemigos normales, 0.9 s ranged (boss-like). Menos no se lee.
@export var windup_s: float = @@WINDUP@@
@export var recover_s: float = @@RECOVER@@
## Área efectiva medida desde el punto comprometido (LOCK), no desde el jugador.
@export var hit_radius: float = @@HIT_RADIUS@@
@export var patrol_speed: float = @@PATROL_SPEED@@
@export var patrol_radius: float = @@PATROL_RADIUS@@
## Nodos de cue: la escena del builder los llama Body/Telegraph. Reapunta si
## usas este script en una escena propia (sin ellos el FSM sigue funcionando).
@export var body_path: NodePath = NodePath("Body")
@export var telegraph_path: NodePath = NodePath("Telegraph")

const GRAVITY := 9.8
const IDLE_S := 1.6
const ATTACK_FLASH_S := 0.08
const DANGER_COLOR := Color(1.0, 0.22, 0.08)
const BASE_EMISSION := Color(@@BASE_EMISSION@@)
const BASE_EMISSION_ENERGY := @@BASE_ENERGY@@
const DANGER_ENERGY := 2.4
## ranged lockea la POSICIÓN del jugador al COMMIT; melee/chaser lockean la propia.
const LOCK_TARGET := @@LOCK_TARGET@@

var state: int = State.IDLE
var state_time := 0.0
var _player: Node3D = null
var _mat: StandardMaterial3D = null
var _tg_tint := Color.WHITE
var _lock_pos := Vector3.ZERO
var _spawn := Vector3.ZERO
var _patrol_sign := 1

@onready var body: MeshInstance3D = get_node_or_null(body_path) as MeshInstance3D
@onready var telegraph: Label3D = get_node_or_null(telegraph_path) as Label3D


func _ready() -> void:
	_spawn = global_position
	if telegraph != null:
		_tg_tint = telegraph.modulate
	if body != null:
		var base := body.get_active_material(0)
		if base is StandardMaterial3D:
			# La escena comparte el material entre instancias: sin duplicate()
			# la emisión de un enemigo encendería a todos los de la misma escena.
			_mat = (base as StandardMaterial3D).duplicate()
			body.set_surface_override_material(0, _mat)
	_clear_telegraph()
	_enter_state(state)


func _physics_process(delta: float) -> void:
	# Regla del pack: SIN await aquí. Los timers son state_time acumulado, así
	# el golpe cae en el frame exacto y el FSM nunca se desincroniza.
	state_time += delta
	if not is_on_floor():
		velocity.y -= GRAVITY * delta
	match state:
		State.IDLE:
			_tick_idle()
		State.PATROL:
			_tick_patrol()
		State.CHASE:
			_tick_chase()
		State.WINDUP:
			_tick_windup()
		State.ATTACK:
			_tick_attack()
		State.RECOVER:
			_tick_recover()
	move_and_slide()


func _change_state(next: int) -> void:
	# NO reentrante: llamar solo desde los _tick_*; _enter_state jamás
	# transiciona (sin recursión de estado ni transiciones dobles por frame).
	var old := state
	state = next
	state_time = 0.0
	_enter_state(next)
	state_changed.emit(old, next)


func _enter_state(next: int) -> void:
	match next:
		State.PATROL:
			_patrol_sign = -1 if global_position.x > _spawn.x else 1
			_plant()
		State.WINDUP:
			_plant()
			_lock_pos = _aim_point()
			_set_telegraph(0.0)
		State.ATTACK:
			_set_telegraph(1.0)
			_do_hit()
		State.RECOVER:
			_plant()
			_clear_telegraph()
		_:
			pass


func _tick_idle() -> void:
	_plant()
	var p := _find_player()
	if p != null and _dist_xz(p.global_position) <= detect_range:
		_change_state(State.CHASE)
		return
	if state_time >= IDLE_S:
		_change_state(State.PATROL)


func _tick_patrol() -> void:
	var p := _find_player()
	if p != null and _dist_xz(p.global_position) <= detect_range:
		_change_state(State.CHASE)
		return
	if patrol_radius > 0.0 and absf(global_position.x - _spawn.x) >= patrol_radius:
		_patrol_sign *= -1
	var dir := Vector3(float(_patrol_sign), 0.0, 0.0)
	_face_dir(dir)
	velocity.x = dir.x * patrol_speed
	velocity.z = 0.0


func _tick_chase() -> void:
	var p := _find_player()
	if p == null:
		_change_state(State.PATROL)
		return
	var to_p := p.global_position - global_position
	var d := Vector2(to_p.x, to_p.z).length()
	if d > detect_range * 1.15:
		# Histéresis: sin ella el borde de detección parpadea IDLE/CHASE.
		_change_state(State.PATROL)
		return
	if d <= attack_range:
		_change_state(State.WINDUP)
		return
	var dir := Vector3(to_p.x, 0.0, to_p.z) / maxf(d, 0.001)
	_face_dir(dir)
	velocity.x = dir.x * speed
	velocity.z = dir.z * speed


func _tick_windup() -> void:
	_plant()
	var p := clampf(state_time / maxf(windup_s, 0.0001), 0.0, 1.0)
	_set_telegraph(p)
	if p < 0.5 and is_instance_valid(_player):
		# Primera mitad: trackea (gira y refresca el lock). Segunda: COMMIT,
		# la ventana de esquive real del jugador.
		_face_dir(_player.global_position - global_position)
		_lock_pos = _aim_point()
	if state_time >= windup_s:
		_change_state(State.ATTACK)


func _tick_attack() -> void:
	_plant()
	if state_time >= ATTACK_FLASH_S:
		_change_state(State.RECOVER)


func _tick_recover() -> void:
	_plant()
	if state_time >= recover_s:
		var p := _find_player()
		if p != null and _dist_xz(p.global_position) <= detect_range:
			_change_state(State.CHASE)
		else:
			_change_state(State.PATROL)


func _do_hit() -> void:
	# Golpe único al ENTRAR en ATTACK: fin exacto del windup (frame del golpe).
	var target := _find_player()
	if target == null:
		return
	if target.global_position.distance_to(_lock_pos) <= hit_radius:
		hit_landed.emit(target)


func _find_player() -> Node3D:
	# Sin asumir escena del jugador: el objetivo es quien esté en el grupo
	# "player" (get_tree().get_first_node_in_group).
	if is_instance_valid(_player):
		return _player
	_player = null
	var p := get_tree().get_first_node_in_group("player")
	if p is Node3D:
		_player = p as Node3D
	return _player


func _aim_point() -> Vector3:
	if not LOCK_TARGET:
		return global_position
	if is_instance_valid(_player):
		return _player.global_position
	return _lock_pos


func _set_telegraph(p: float) -> void:
	# Relleno lineal: p = 0.0 al entrar en WINDUP, p = 1.0 EXACTO en el frame
	# del golpe. Dos cues legibles: emisión del cuerpo + Label3D "!" encima.
	if telegraph != null:
		telegraph.visible = p > 0.0
		var s := lerpf(0.35, 1.0, p)
		telegraph.scale = Vector3(s, s, s)
		telegraph.modulate = Color(_tg_tint.r, _tg_tint.g, _tg_tint.b, lerpf(0.35, 1.0, p))
	if _mat != null:
		_mat.emission = BASE_EMISSION.lerp(DANGER_COLOR, p)
		_mat.emission_energy_multiplier = lerpf(BASE_EMISSION_ENERGY, DANGER_ENERGY, p)


func _clear_telegraph() -> void:
	if telegraph != null:
		telegraph.visible = false
	if _mat != null:
		_mat.emission = BASE_EMISSION
		_mat.emission_energy_multiplier = BASE_EMISSION_ENERGY


func _face_dir(dir: Vector3) -> void:
	if dir.length_squared() < 0.0001:
		return
	rotation.y = atan2(dir.x, dir.z)


func _dist_xz(point: Vector3) -> float:
	var v := point - global_position
	return Vector2(v.x, v.z).length()


func _plant() -> void:
	velocity.x = 0.0
	velocity.z = 0.0
'''

ENEMY_BUILDER = r'''extends SceneTree
# Builder ARGOS_AI (generado por tools/argos_ai.py). Construye la escena del
# enemigo (CharacterBody3D + collider cápsula + cuerpo + Label3D "!") y guarda
# con ResourceSaver/PackedScene: nunca .tscn a mano.

func _init() -> void:
	var cfg: Dictionary = JSON.parse_string(FileAccess.get_file_as_string("res://.argos_ai_cfg.json"))
	var script: GDScript = load(cfg["script_path"])
	if script == null or not script.can_instantiate():
		print("ARGOS_AI ", JSON.stringify({"ok": false, "error": "script_not_loadable", "script": cfg["script_path"]}))
		quit(1)
		return
	var root := _build_enemy(cfg, script)
	var ps := PackedScene.new()
	var perr := ps.pack(root)
	if perr != OK:
		print("ARGOS_AI ", JSON.stringify({"ok": false, "error": "pack_failed", "code": perr}))
		quit(1)
		return
	var serr := ResourceSaver.save(ps, cfg["scene_out"])
	var ok := serr == OK
	print("ARGOS_AI ", JSON.stringify({"ok": ok, "scene_out": cfg["scene_out"], "code": serr}))
	quit(0 if ok else 1)


func _col(v: Variant) -> Color:
	# Colores autorados en sRGB (lo que el ojo espera en el PNG); Godot usa
	# colores como energía LINEAL. Misma convención que argos_lighting.py.
	var a: Array = v
	return Color(pow(a[0], 2.2), pow(a[1], 2.2), pow(a[2], 2.2))


func _build_enemy(cfg: Dictionary, script: GDScript) -> CharacterBody3D:
	var n: Dictionary = cfg["numbers"]
	var root := CharacterBody3D.new()
	root.name = cfg["root_name"]
	root.set_script(script)
	# Export calibrados explícitos: la escena no depende de defaults lejanos.
	for k in n:
		root.set(k, n[k])

	var col := CollisionShape3D.new()
	col.name = "Collider"
	var cap := CapsuleShape3D.new()
	cap.radius = 0.4
	cap.height = 1.7
	col.shape = cap
	col.position = Vector3(0.0, 0.85, 0.0)
	root.add_child(col)

	var body := MeshInstance3D.new()
	body.name = "Body"
	if cfg["body"] == "box":
		var bm := BoxMesh.new()
		bm.size = Vector3(0.8, 1.7, 0.8)
		body.mesh = bm
	else:
		var cm := CapsuleMesh.new()
		cm.radius = 0.4
		cm.height = 1.7
		body.mesh = cm
	var mat := StandardMaterial3D.new()
	mat.albedo_color = _col(cfg["albedo"])
	mat.emission_enabled = true
	mat.emission = _col(cfg["base_emission"])
	mat.emission_energy_multiplier = cfg["base_energy"]
	body.mesh.material = mat
	body.position = Vector3(0.0, 0.85, 0.0)
	root.add_child(body)

	var tg := Label3D.new()
	tg.name = "Telegraph"
	tg.text = "!"
	tg.font_size = 96
	tg.outline_size = 12
	tg.billboard = BaseMaterial3D.BILLBOARD_FIXED_Y
	# no_depth_test: el "!" nunca queda tapado por el mesh del propio enemigo.
	tg.no_depth_test = true
	tg.modulate = _col([1.0, 0.30, 0.15])
	tg.position = Vector3(0.0, 2.4, 0.0)
	tg.visible = false
	root.add_child(tg)

	_own(root, root)
	return root


func _own(n: Node, root: Node) -> void:
	for c in n.get_children(false):
		c.owner = root
		_own(c, root)
'''

DEMO_BUILDER = r'''extends SceneTree
# Builder ARGOS_AI demo (generado por tools/argos_ai.py). Escena
# res://ai_demo.tscn: suelo plano + 1 melee + 1 chaser patrullando. Sin
# jugador: para la captura basta el patrullaje (el FSM vive en PATROL).

func _init() -> void:
	var cfg: Dictionary = JSON.parse_string(FileAccess.get_file_as_string("res://.argos_ai_cfg.json"))
	var scenes: Dictionary = cfg["scenes"]
	var missing: Array = []
	for k in scenes:
		if not FileAccess.file_exists(scenes[k]):
			missing.append(scenes[k])
	if not missing.is_empty():
		print("ARGOS_AI ", JSON.stringify({"ok": false, "error": "missing_scenes", "missing": missing}))
		quit(1)
		return
	var root := _build_demo(cfg)
	var ps := PackedScene.new()
	var perr := ps.pack(root)
	if perr != OK:
		print("ARGOS_AI ", JSON.stringify({"ok": false, "error": "pack_failed", "code": perr}))
		quit(1)
		return
	var serr := ResourceSaver.save(ps, cfg["demo_out"])
	var ok := serr == OK
	print("ARGOS_AI ", JSON.stringify({"ok": ok, "demo_out": cfg["demo_out"], "code": serr}))
	quit(0 if ok else 1)


func _build_demo(cfg: Dictionary) -> Node3D:
	var root := Node3D.new()
	root.name = "AiDemo"

	var env := Environment.new()
	env.background_mode = Environment.BG_COLOR
	env.background_color = Color(0.13, 0.18, 0.25)
	env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	env.ambient_light_color = Color(0.85, 0.87, 0.90)
	env.ambient_light_energy = 0.5
	env.tonemap_mode = Environment.TONE_MAPPER_AGX
	var we := WorldEnvironment.new()
	we.name = "WorldEnvironment"
	we.environment = env
	root.add_child(we)

	var sun := DirectionalLight3D.new()
	sun.name = "Sun"
	sun.light_energy = 1.3
	sun.light_color = Color(1.0, 0.95, 0.88)
	sun.shadow_enabled = true
	# Godot 4.8: las props directional_shadow_* removidas viven en Light3D.
	sun.shadow_bias = 0.05
	sun.shadow_normal_bias = 2.0
	sun.shadow_blur = 0.9
	sun.directional_shadow_max_distance = 40.0
	sun.rotation_degrees = Vector3(-50.0, -35.0, 0.0)
	root.add_child(sun)

	var ground := StaticBody3D.new()
	ground.name = "Ground"
	var gcol := CollisionShape3D.new()
	gcol.name = "GroundShape"
	var gsh := BoxShape3D.new()
	gsh.size = Vector3(60.0, 0.4, 60.0)
	gcol.shape = gsh
	ground.add_child(gcol)
	var gvis := MeshInstance3D.new()
	gvis.name = "GroundMesh"
	var gm := BoxMesh.new()
	gm.size = Vector3(60.0, 0.4, 60.0)
	var gmat := StandardMaterial3D.new()
	gmat.albedo_color = Color(0.35, 0.33, 0.30)
	gmat.roughness = 0.95
	gm.material = gmat
	gvis.mesh = gm
	ground.add_child(gvis)
	# El suelo debe ser COLISIONABLE: sin StaticBody3D los enemigos caen al
	# vacío y nunca patrullan (atrapado por el runtime probe del test).
	ground.position = Vector3(0.0, -0.2, 0.0)
	root.add_child(ground)

	var scenes: Dictionary = cfg["scenes"]
	var pos: Dictionary = cfg["pos"]
	for k in ["melee", "chaser"]:
		var inst := (load(scenes[k]) as PackedScene).instantiate()
		inst.name = "Enemy" + k.capitalize()
		var pk: Array = pos[k]
		inst.position = Vector3(pk[0], pk[1], pk[2])
		root.add_child(inst)

	var cam := Camera3D.new()
	cam.name = "Camera"
	cam.position = Vector3(0.0, 4.2, 11.0)
	root.add_child(cam)
	# Pitfall 4.8: look_at() exige nodo dentro del árbol; los builders arman
	# el árbol detached y falla silencioso (rotación identity en el .tscn).
	# look_at_from_position() sí sirve detached.
	cam.look_at_from_position(cam.position, Vector3(0.0, 1.0, -2.0), Vector3.UP)

	_own(root, root)
	return root


func _own(n: Node, root: Node) -> void:
	for c in n.get_children(false):
		c.owner = root
		_own(c, root)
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


def gd_text(preset_name: str) -> str:
    """GDScript fuente del preset, con los números calibrados inyectados."""
    spec = PRESETS[preset_name]
    n = spec["numbers"]
    linear = ", ".join("%.4f" % (c ** 2.2) for c in spec["base_emission"])
    tokens = {
        "PRESET": preset_name,
        "LABEL": spec["label"],
        "CLASS": spec["class_name"],
        "SPEED": repr(n["speed"]),
        "DETECT": repr(n["detect_range"]),
        "ATTACK": repr(n["attack_range"]),
        "WINDUP": repr(n["windup_s"]),
        "RECOVER": repr(n["recover_s"]),
        "HIT_RADIUS": repr(n["hit_radius"]),
        "PATROL_SPEED": repr(n["patrol_speed"]),
        "PATROL_RADIUS": repr(n["patrol_radius"]),
        "BASE_EMISSION": linear,
        "BASE_ENERGY": repr(spec["base_energy"]),
        "LOCK_TARGET": "true" if spec["lock_target"] else "false",
    }
    txt = GD_TEMPLATE
    for key, val in tokens.items():
        txt = txt.replace("@@%s@@" % key, str(val))
    return txt


def _res_join(dir_res: str, name: str) -> str:
    d = (dir_res or "res://ai/").strip() or "res://ai/"
    if not d.startswith("res://"):
        d = "res://" + d
    return d.rstrip("/") + "/" + name


def _res_to_rel(res_path: str) -> str:
    return res_path[len("res://"):] if res_path.startswith("res://") else res_path


def _run_builder(proj: pathlib.Path, builder_src: str, cfg: dict,
                 godot: str, timeout_s: int) -> dict:
    """Escribe cfg+builder, corre godot headless y parsea la línea ARGOS_AI."""
    (proj / ".argos_ai_cfg.json").write_text(json.dumps(cfg), encoding="utf-8")
    (proj / ".argos_ai_build.gd").write_text(builder_src, encoding="utf-8")
    cmd = [_godot_bin(godot), "--headless", "--path", str(proj),
           "--script", "res://.argos_ai_build.gd"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout_s)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "timeout", "cmd": cmd[:2]}
    result = None
    for line in (proc.stdout or "").splitlines():
        if line.startswith("ARGOS_AI "):
            try:
                result = json.loads(line[len("ARGOS_AI "):])
            except ValueError:
                pass
    if result is None:
        result = {"ok": False, "error": "no_builder_output",
                  "returncode": proc.returncode,
                  "stderr_tail": (proc.stderr or "")[-600:],
                  "stdout_tail": (proc.stdout or "")[-600:]}
    ok = bool(result.get("ok"))
    _cleanup(proj, keep=not ok)
    return result


def _cleanup(proj: pathlib.Path, keep: bool) -> None:
    if keep:  # en fallo dejamos cfg+builder para debugging
        return
    for rel in (".argos_ai_build.gd", ".argos_ai_cfg.json"):
        try:
            (proj / rel).unlink()
        except OSError:
            pass


def cmd_enemy(project: str, preset: str, out_dir: str,
              godot: str = "", timeout_s: int = 120) -> int:
    proj = pathlib.Path(project).resolve()
    if not (proj / "project.godot").exists():
        print(json.dumps({"ok": False, "error": "no_project",
                          "detail": str(proj)}, ensure_ascii=False))
        return 1
    spec = PRESETS[preset]
    n = spec["numbers"]
    gd_res = _res_join(out_dir, "enemy_%s.gd" % preset)
    scene_res = _res_join(out_dir, "enemy_%s.tscn" % preset)

    src = gd_text(preset)
    if "\x00" in src:  # char(0) = compile error silencioso en Godot 4.8
        print(json.dumps({"ok": False, "error": "nul_in_source",
                          "out": gd_res}))
        return 1
    gd_disk = proj / _res_to_rel(gd_res)
    gd_disk.parent.mkdir(parents=True, exist_ok=True)
    gd_disk.write_text(src, encoding="utf-8")

    cfg = {
        "mode": "enemy", "preset": preset, "script_path": gd_res,
        "scene_out": scene_res, "root_name": spec["root_name"],
        "body": spec["body"], "albedo": spec["albedo"],
        "base_emission": spec["base_emission"],
        "base_energy": spec["base_energy"], "numbers": n,
    }
    result = _run_builder(proj, ENEMY_BUILDER, cfg, godot, timeout_s)
    result.update({
        "out": gd_res, "scene_out": scene_res, "preset": preset,
        "numbers": n,
        "signals": ["hit_landed(target)", "state_changed(old, new)"],
        "check": "python3 tools/argos_check.py <proj> %s" % gd_res,
    })
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


def cmd_demo(project: str, out: str, ai_dir: str,
             godot: str = "", timeout_s: int = 120) -> int:
    proj = pathlib.Path(project).resolve()
    if not (proj / "project.godot").exists():
        print(json.dumps({"ok": False, "error": "no_project",
                          "detail": str(proj)}, ensure_ascii=False))
        return 1
    scenes = {"melee": _res_join(ai_dir, "enemy_melee.tscn"),
              "chaser": _res_join(ai_dir, "enemy_chaser.tscn")}
    missing = [p for p in scenes.values()
               if not (proj / _res_to_rel(p)).exists()]
    if missing:
        print(json.dumps({
            "ok": False, "error": "missing_scenes", "missing": missing,
            "hint": "corre antes: argos_ai.py <proj> enemy --preset melee "
                    "(y --preset chaser)",
        }, ensure_ascii=False, indent=2))
        return 1

    demo_res = out or "res://ai_demo.tscn"
    pos = {"melee": [-3.0, 0.6, -2.0], "chaser": [3.0, 0.6, -2.0]}
    cfg = {"mode": "demo", "demo_out": demo_res, "scenes": scenes, "pos": pos}
    result = _run_builder(proj, DEMO_BUILDER, cfg, godot, timeout_s)
    result["out"] = demo_res
    result["enemies"] = [
        {"preset": k, "scene": scenes[k], "pos": pos[k]}
        for k in ("melee", "chaser")
    ]
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("project")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("enemy", help="escribe enemy_<preset>.gd + .tscn")
    e.add_argument("--preset", required=True, choices=sorted(PRESETS))
    e.add_argument("--out", default="res://ai/",
                   help="directorio res:// de salida (default res://ai/)")
    e.add_argument("--godot", default="")
    e.add_argument("--timeout", type=int, default=120)
    d = sub.add_parser("demo", help="arma ai_demo.tscn (melee + chaser)")
    d.add_argument("--out", default="res://ai_demo.tscn")
    d.add_argument("--ai-dir", default="res://ai/")
    d.add_argument("--godot", default="")
    d.add_argument("--timeout", type=int, default=120)
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "enemy":
        return cmd_enemy(args.project, args.preset, args.out,
                         args.godot, args.timeout)
    return cmd_demo(args.project, args.out, args.ai_dir,
                    args.godot, args.timeout)


if __name__ == "__main__":
    sys.exit(main())
