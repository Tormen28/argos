#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""argos_juice.py — pack de JUICE (tweens calibrados) para Godot 4.8.

Dos comandos (patrón de argos_lighting.py: presets como datos + builder
GDScript temporal + `godot --headless --path <proj> --script res://...`
+ salida JSON parseada + limpieza + argparse con subcomandos):

  install -> escribe res://scripts/argos_juice.gd (class_name ArgosJuice,
             librería estática: pop/hit/pickup/land/shake/flash/fade/
             hitstop) y la verifica con --check-only.
  demo    -> escribe res://juice_demo.gd y construye res://juice_demo.tscn
             con un builder temporal (.argos_juice_cfg.json +
             .argos_juice_build.gd): 3 Polygon2D de prueba + driver que
             dispara pop/hit/pickup/shake en bucle para QA visual.
             Nunca .tscn a mano: ResourceSaver desde GDScript.

Números calibrados desde skills/argos/references/gameqa.md §7-8
(presets como datos en FUNCTIONS; ver references/juice.md del pack).

Uso:
  python3 argos_juice.py <proj> install
  python3 argos_juice.py <proj> demo [--fx pop|hit|pickup|land|shake|flash|fade]
                                      [--out res://juice_demo.tscn]

QA: corre juice_demo.tscn (argos_run_play) y captura en sesión qa;
el hit-stop NO se lee en un PNG: usa el par captura+run (gameqa §10).
"""
import argparse
import json
import os
import pathlib
import shutil
import subprocess
import sys

# ------------------------------ presets (datos) ------------------------------

FUNCTIONS = {
    "pop": {
        "sig": "pop(node, dur=0.18, escala=1.12)",
        "dur": 0.18,
        "escala": 1.12,
        "gameqa": "mitad del apex de salto (~0.36 s), overshoot BACK (§7)",
    },
    "hit": {
        "sig": "hit(node, dur=0.09)",
        "dur": 0.09,
        "gameqa": "punch alineado a la banda fuerte 0.075-0.09 s (§8)",
    },
    "pickup": {
        "sig": "pickup(node, dur=0.30, rise=24.0)",
        "dur": 0.30,
        "gameqa": "arco corto del verbo recoger; restaura la base (§9)",
    },
    "land": {
        "sig": "land(node, dur=0.22)",
        "dur": 0.22,
        "gameqa": "aterrizaje en 2 fases: squash ~0.08 s + rebote ~0.14 s (§7)",
    },
    "shake": {
        "sig": "shake(node, strength=6.0, dur=0.25)",
        "dur": 0.25,
        "strength": 6.0,
        "gameqa": "offset = strength·trauma²: golpes fuertes pesan más",
    },
    "flash": {
        "sig": "flash(node, color, dur=0.12)",
        "dur": 0.12,
        "gameqa": "tinte legible por encima del efecto, 1 significado/color (§5)",
    },
    "fade": {
        "sig": "fade(node, from_a=1.0, to_a=0.0, dur=0.25)",
        "dur": 0.25,
        "gameqa": "salida estándar de UI (SINE ease-in)",
    },
    "hitstop": {
        "sig": "hitstop(tree, dur=0.05)",
        "dur": 0.05,
        "gameqa": "leve 0.04-0.05 s; NUNCA sumar (§8)",
    },
}

DEMO_CYCLE = ["pop", "hit", "pickup", "shake"]
# hitstop se dispara junto a "hit" (punto del golpe), no como fx solitario.
DEMO_FX = ["pop", "hit", "pickup", "land", "shake", "flash", "fade"]

# Flash default: blanco cálido autorado en sRGB y convertido a linear (pow 2.2),
# lección 4.8 de colores autorados (igual que los presets de argos_lighting).
FLASH_SRGB = (1.0, 0.9, 0.75)

LIB_RES = "res://scripts/argos_juice.gd"
DRIVER_RES = "res://juice_demo.gd"
CFG_REL = ".argos_juice_cfg.json"
BUILD_REL = ".argos_juice_build.gd"

USAGE_2LINES = (
    "Uso:   ArgosJuice.pop($Node)           # pop 0.18 s / x1.12, eco del apex (gameqa §7)\n"
    "       ArgosJuice.hitstop(get_tree())  # hit-stop leve 0.05 s; nunca sumar (gameqa §8)"
)

# --------------------------- librería GDScript 4.8 ---------------------------

GD_LIB = '''class_name ArgosJuice
extends RefCounted
## ArgosJuice — pack de juice calibrado para Godot 4.8.
## Generado por tools/argos_juice.py (`install`). Números y justificación:
## skills/argos/references/gameqa.md §7-8 + references/juice.md del pack.
##
## Todo static; cada fx devuelve el Tween creado (null si el nodo no sirve
## o no está en el árbol) para guardarlo y kill() si hay que reiniciar:
##
##	ArgosJuice.pop($Sprite2D)
##	ArgosJuice.hitstop(get_tree())
##
## Tolerancia de tipos: Node2D, Control y Node3D (Vector2 vs Vector3 vía el
## helper interno _Kind). flash solo CanvasItem; fade CanvasItem o
## GeometryInstance3D; el resto no-op seguro (null).

static var _hitstop_until_msec: int = -1


class _Kind:
	## Helper interno: cada familia de nodo usa tipos distintos para
	## scale/position; elegir el correcto vive en un solo lugar.

	static func is_3d(n: Node) -> bool:
		return n is Node3D


	static func base_scale(n: Node) -> Variant:
		if n is Node3D:
			return (n as Node3D).scale
		if n is Control:
			return (n as Control).scale
		if n is Node2D:
			return (n as Node2D).scale
		return null


	static func base_pos(n: Node) -> Variant:
		if n is Node3D:
			return (n as Node3D).position
		if n is Control:
			return (n as Control).position
		if n is Node2D:
			return (n as Node2D).position
		return null


	static func set_pos(n: Node, v: Variant) -> void:
		if n is Node3D:
			(n as Node3D).position = v
		elif n is Control:
			(n as Control).position = v
		elif n is Node2D:
			(n as Node2D).position = v


	static func scale_one(n: Node, s: float) -> Variant:
		if n is Node3D:
			return Vector3(s, s, s)
		return Vector2(s, s)


	static func scale_squash(n: Node, sx: float, sy: float) -> Variant:
		if n is Node3D:
			return Vector3(sx, sy, sx)
		return Vector2(sx, sy)


	static func pos_up(base: Variant, rise: float) -> Variant:
		if base is Vector3:
			var b3: Vector3 = base
			return b3 + Vector3(0.0, -rise, 0.0)
		var b2: Vector2 = base
		return b2 + Vector2(0.0, -rise)


static func pop(node: Node, dur: float = 0.18, escala: float = 1.12) -> Tween:
	## Pop de selección/recogida: sube con overshoot (BACK) y baja suave.
	## 0.18 s = la mitad de un apex de salto (~0.36 s, gameqa §7).
	if node == null or not node.is_inside_tree():
		return null
	var base: Variant = _Kind.base_scale(node)
	if base == null:
		return null
	var tw := node.create_tween()
	tw.tween_property(node, "scale", _Kind.scale_one(node, escala), dur * 0.5).set_trans(Tween.TRANS_BACK).set_ease(Tween.EASE_OUT)
	tw.tween_property(node, "scale", base, dur * 0.5).set_trans(Tween.TRANS_QUINT).set_ease(Tween.EASE_OUT)
	return tw


static func hit(node: Node, dur: float = 0.09) -> Tween:
	## Golpe: compresión rápida a 0.88 y rebote BACK. 0.09 s = banda fuerte
	## del hit-stop (gameqa §8: 0.075-0.09 s): punch legible sin congelar.
	if node == null or not node.is_inside_tree():
		return null
	var base: Variant = _Kind.base_scale(node)
	if base == null:
		return null
	var tw := node.create_tween()
	tw.tween_property(node, "scale", _Kind.scale_one(node, 0.88), dur * 0.4).set_trans(Tween.TRANS_QUAD).set_ease(Tween.EASE_OUT)
	tw.tween_property(node, "scale", base, dur * 0.6).set_trans(Tween.TRANS_BACK).set_ease(Tween.EASE_OUT)
	return tw


static func pickup(node: Node, dur: float = 0.30, rise: float = 24.0) -> Tween:
	## Coleccionable: crece (x1.35), sube `rise` px y se apaga; al terminar
	## restaura la base para poder re-disparar (respawn / loop de QA).
	if node == null or not node.is_inside_tree():
		return null
	var base_p: Variant = _Kind.base_pos(node)
	var base_s: Variant = _Kind.base_scale(node)
	if base_p == null or base_s == null:
		return null
	var canvas: bool = node is CanvasItem
	var restore: Callable = func() -> void:
		if not is_instance_valid(node):
			return
		node.set("scale", base_s)
		node.set("position", base_p)
		if canvas:
			node.set("modulate", Color(1.0, 1.0, 1.0, 1.0))
	var tw := node.create_tween()
	tw.set_parallel(true)
	tw.tween_property(node, "scale", _Kind.scale_one(node, 1.35), dur).set_trans(Tween.TRANS_QUAD).set_ease(Tween.EASE_OUT)
	tw.tween_property(node, "position", _Kind.pos_up(base_p, rise), dur).set_trans(Tween.TRANS_QUAD).set_ease(Tween.EASE_OUT)
	if canvas:
		tw.tween_property(node, "modulate:a", 0.0, dur).set_trans(Tween.TRANS_SINE).set_ease(Tween.EASE_IN)
	tw.chain().tween_callback(restore)
	return tw


static func land(node: Node, dur: float = 0.22, squash_y: float = 0.72, stretch_x: float = 1.18) -> Tween:
	## Aterrizaje: squash (~0.08 s) y rebote con overshoot (~0.14 s); el
	## aterrizaje se lee en dos fases (gameqa §7).
	if node == null or not node.is_inside_tree():
		return null
	var base: Variant = _Kind.base_scale(node)
	if base == null:
		return null
	var tw := node.create_tween()
	tw.tween_property(node, "scale", _Kind.scale_squash(node, stretch_x, squash_y), dur * 0.35).set_trans(Tween.TRANS_QUAD).set_ease(Tween.EASE_OUT)
	tw.tween_property(node, "scale", base, dur * 0.65).set_trans(Tween.TRANS_BACK).set_ease(Tween.EASE_OUT)
	return tw


static func shake(node: Node, strength: float = 6.0, dur: float = 0.25) -> Tween:
	## Screen-shake con trauma decreciente: offset = strength * trauma².
	## El cuadrado hace que un golpe fuerte pese más que dos leves juntos.
	## 2-3 latidos y restaura la posición exacta al final.
	if node == null or not node.is_inside_tree():
		return null
	var base: Variant = _Kind.base_pos(node)
	if base == null:
		return null
	var apply: Callable = func(trauma: float) -> void:
		if not is_instance_valid(node):
			return
		var off: float = strength * trauma * trauma
		if _Kind.is_3d(node):
			var b3: Vector3 = base
			var a: float = randf() * TAU
			_Kind.set_pos(node, b3 + Vector3(cos(a), sin(a) * 0.5, sin(a)) * off)
		else:
			var b2: Vector2 = base
			_Kind.set_pos(node, b2 + Vector2.from_angle(randf() * TAU) * off)
	var restore: Callable = func() -> void:
		if is_instance_valid(node):
			_Kind.set_pos(node, base)
	var tw := node.create_tween()
	tw.tween_method(apply, 1.0, 0.0, dur).set_trans(Tween.TRANS_CUBIC).set_ease(Tween.EASE_OUT)
	tw.chain().tween_callback(restore)
	return tw


static func flash(node: Node, color: Color = Color(1.000, 0.793, 0.531), dur: float = 0.12) -> Tween:
	## Tinte de legibilidad por encima de otros efectos (gameqa §5: un
	## significado por color). Solo CanvasItem; otro tipo -> null (no-op).
	## Default: blanco cálido sRGB (1.0, 0.9, 0.75) YA convertido a linear
	## (pow 2.2) — lección 4.8 de colores autorados.
	if node == null or not (node is CanvasItem) or not node.is_inside_tree():
		return null
	var base_mod: Color = (node as CanvasItem).modulate
	var tw := node.create_tween()
	tw.tween_property(node, "modulate", color, dur * 0.3).set_trans(Tween.TRANS_SINE).set_ease(Tween.EASE_OUT)
	tw.tween_property(node, "modulate", base_mod, dur * 0.7).set_trans(Tween.TRANS_SINE).set_ease(Tween.EASE_IN)
	return tw


static func fade(node: Node, from_a: float = 1.0, to_a: float = 0.0, dur: float = 0.25) -> Tween:
	## Desvanecer: CanvasItem usa modulate:a; GeometryInstance3D usa
	## `transparency` (0 = opaco). Otro tipo -> null (no-op seguro).
	if node == null or not node.is_inside_tree():
		return null
	if node is CanvasItem:
		(node as CanvasItem).modulate.a = from_a
		var tw2 := node.create_tween()
		tw2.tween_property(node, "modulate:a", to_a, dur).set_trans(Tween.TRANS_SINE).set_ease(Tween.EASE_IN)
		return tw2
	if node is GeometryInstance3D:
		var gi := node as GeometryInstance3D
		gi.transparency = 1.0 - from_a
		var tw3 := node.create_tween()
		tw3.tween_property(node, "transparency", 1.0 - to_a, dur).set_trans(Tween.TRANS_SINE).set_ease(Tween.EASE_IN)
		return tw3
	return null


static func hitstop(tree: SceneTree, dur: float = 0.05, slip: float = 0.05) -> void:
	## Hit-stop leve (gameqa §8: 0.04-0.05 s; NUNCA sumar: no se apilan).
	## Engine.time_scale cae a `slip` y un timer en tiempo REAL lo devuelve
	## a 1.0 (4º arg de create_timer = ignore_time_scale).
	## Guard anti-apilamiento por marca de tiempo.
	if tree == null:
		return
	var now: int = Time.get_ticks_msec()
	if now < _hitstop_until_msec:
		return
	_hitstop_until_msec = now + int(round(dur * 1000.0))
	Engine.time_scale = slip
	var back: Callable = func() -> void:
		if Time.get_ticks_msec() >= _hitstop_until_msec:
			Engine.time_scale = 1.0
	var timer: SceneTreeTimer = tree.create_timer(dur, true, false, true)
	timer.timeout.connect(back)
'''

# ------------------------------ driver del demo ------------------------------

DEMO_DRIVER_TMPL = '''extends Node2D
# Driver de QA de ArgosJuice (generado por tools/argos_juice.py `demo`).
# Bucle infinito: cada ~0.9 s dispara el siguiente fx de _steps sobre su
# nodo de prueba. Para QA visual: corre la escena y captura con ARGOS.

const Juice = preload("res://scripts/argos_juice.gd")

var _steps: Array = __STEPS__
var _i: int = 0


func _ready() -> void:
	var tw := create_tween().set_loops()
	tw.tween_callback(_fire).set_delay(0.9)


func _fire() -> void:
	var fx: String = _steps[_i % _steps.size()]
	_i += 1
	match fx:
		"pop":
			Juice.pop($Pop)
		"hit":
			Juice.hit($Hit)
			Juice.hitstop(get_tree())
		"pickup":
			Juice.pickup($Pickup)
		"land":
			Juice.land($Pop)
		"shake":
			Juice.shake(self)
		"flash":
			Juice.flash($Hit, Color(1.0, 0.133, 0.071))
		"fade":
			Juice.fade($Pickup)
			var t := create_tween()
			var back: Callable = func() -> void:
				$Pickup.modulate = Color(1.0, 1.0, 1.0, 1.0)
			t.tween_interval(0.45)
			t.tween_callback(back)
		_:
			push_warning("fx desconocido en el demo: " + fx)
'''

# --------------------------- builder temporal (demo) --------------------------

BUILDER_DEMO = '''extends SceneTree
# Builder ARGOS_JUICE (generado por tools/argos_juice.py `demo`).
# Construye res://juice_demo.tscn y la guarda con ResourceSaver
# (nada de .tscn a mano). Lee .argos_juice_cfg.json; el wrapper de
# Python borra este builder y el cfg al terminar.

func _init() -> void:
	var cfg: Dictionary = JSON.parse_string(FileAccess.get_file_as_string("res://.argos_juice_cfg.json"))
	var out: Dictionary = {"mode": "demo", "fx": cfg["fx"], "scene_out": cfg["scene_out"]}
	var driver := load("res://juice_demo.gd") as GDScript
	if driver == null:
		out["ok"] = false
		out["error"] = "no_driver_script"
		print("ARGOS_JUICE ", JSON.stringify(out))
		quit(1)
		return
	var root := _build_scene(driver)
	var ps := PackedScene.new()
	var perr: int = ps.pack(root)
	if perr != OK:
		out["ok"] = false
		out["error"] = "pack_failed"
		out["code"] = perr
		print("ARGOS_JUICE ", JSON.stringify(out))
		quit(1)
		return
	var serr: int = ResourceSaver.save(ps, cfg["scene_out"])
	out["scene_saved"] = (serr == OK)
	out["scene_code"] = serr
	out["ok"] = out["scene_saved"]
	print("ARGOS_JUICE ", JSON.stringify(out))
	quit(0 if out["ok"] else 1)


func _srgb(r: float, g: float, b: float) -> Color:
	# Lección 4.8: colores autorados en sRGB; Godot usa energía LINEAR.
	return Color(pow(r, 2.2), pow(g, 2.2), pow(b, 2.2))


func _square(nname: String, pos: Vector2, col: Color) -> Polygon2D:
	var p := Polygon2D.new()
	p.name = nname
	p.polygon = PackedVector2Array([Vector2(-40, -40), Vector2(40, -40), Vector2(40, 40), Vector2(-40, 40)])
	p.color = col
	p.position = pos
	return p


func _build_scene(driver: GDScript) -> Node2D:
	var root := Node2D.new()
	root.name = "JuiceDemo"
	root.set_script(driver)
	root.add_child(_square("Pop", Vector2(300, 300), _srgb(0.25, 0.71, 0.85)))
	root.add_child(_square("Hit", Vector2(576, 300), _srgb(0.88, 0.28, 0.24)))
	root.add_child(_square("Pickup", Vector2(850, 300), _srgb(0.96, 0.78, 0.22)))
	for c in root.get_children():
		c.owner = root
	return root
'''


# ------------------------------ helpers python -------------------------------

def _godot_path(explicit: str = "") -> str:
    """Binario godot explícito > ARGOS_GODOT > ~/.local/bin/godot > PATH."""
    for cand in (explicit, os.environ.get("ARGOS_GODOT", ""),
                 os.path.expanduser("~/.local/bin/godot")):
        if cand and pathlib.Path(cand).is_file() and os.access(cand, os.X_OK):
            return cand
    return shutil.which("godot") or ""


def _check_only(proj: pathlib.Path, gp: str, res_path: str,
                timeout_s: int) -> dict:
    """`godot --headless --check-only -s <res>` (fail-loud, sin ejecutar)."""
    cmd = [gp, "--headless", "--path", str(proj), "--check-only", "-s", res_path]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        return {"ok": False, "exit": -1, "salida": "TIMEOUT"}
    out = ((r.stdout or "") + (r.stderr or "")).strip()
    clean = ("SCRIPT ERROR" not in out) and ("Parse Error" not in out)
    entry = {"ok": r.returncode == 0 and clean, "exit": r.returncode}
    if out:
        entry["salida"] = out[-2000:]
    return entry


def _cleanup(proj: pathlib.Path, keep: bool) -> None:
    if keep:
        return
    for rel in (BUILD_REL, CFG_REL):
        try:
            (proj / rel).unlink()
        except OSError:
            pass


def _no_project(proj: pathlib.Path) -> int:
    print(json.dumps({"ok": False, "error": "no_project", "detail": str(proj)},
                     ensure_ascii=False, indent=2))
    return 1


# --------------------------------- comandos ----------------------------------

def cmd_install(project: str, godot: str, timeout_s: int) -> int:
    proj = pathlib.Path(project).resolve()
    if not (proj / "project.godot").exists():
        return _no_project(proj)
    lib_abs = proj / "scripts" / "argos_juice.gd"
    lib_abs.parent.mkdir(parents=True, exist_ok=True)
    lib_abs.write_text(GD_LIB, encoding="utf-8")
    result = {"ok": True, "out": LIB_RES, "functions": list(FUNCTIONS)}
    gp = _godot_path(godot)
    if not gp:
        # Sin godot se escribe la librería, pero la compilación queda sin
        # verificar (constancia, no silencio).
        result["check"] = {"skipped": "no_godot"}
    else:
        check = _check_only(proj, gp, LIB_RES, timeout_s)
        result["check"] = {"ok": check["ok"], "exit": check["exit"]}
        result["ok"] = check["ok"]
        if not check["ok"]:
            result["error"] = "check_failed"
            result["salida"] = check.get("salida", "")[-2000:]
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["ok"]:
        print(USAGE_2LINES)
    return 0 if result["ok"] else 1


def cmd_demo(project: str, fx_arg: str, out_res: str, godot: str,
             timeout_s: int) -> int:
    proj = pathlib.Path(project).resolve()
    if not (proj / "project.godot").exists():
        return _no_project(proj)
    gp = _godot_path(godot)
    if not gp:
        print(json.dumps({"ok": False, "error": "no_godot",
                          "hint": "ARGOS_GODOT o ~/.local/bin/godot"},
                         ensure_ascii=False, indent=2))
        return 1
    lib_abs = proj / "scripts" / "argos_juice.gd"
    lib_installed = False
    if not lib_abs.exists():
        lib_abs.parent.mkdir(parents=True, exist_ok=True)
        lib_abs.write_text(GD_LIB, encoding="utf-8")
        lib_installed = True
    steps = [fx_arg] if fx_arg else list(DEMO_CYCLE)
    (proj / "juice_demo.gd").write_text(
        DEMO_DRIVER_TMPL.replace("__STEPS__", json.dumps(steps)),
        encoding="utf-8")
    # fail-loud: compilar lib y driver ANTES de construir la escena.
    checks = {
        "lib": _check_only(proj, gp, LIB_RES, timeout_s),
        "driver": _check_only(proj, gp, DRIVER_RES, timeout_s),
    }
    result = {
        "mode": "demo",
        "fx": steps,
        "lib_installed": lib_installed,
        "driver": DRIVER_RES,
        "scene_out": out_res,
        "checks": {k: {"ok": c["ok"], "exit": c["exit"]}
                   for k, c in checks.items()},
    }
    if not all(c["ok"] for c in checks.values()):
        result["ok"] = False
        result["error"] = "check_failed"
        result["salida"] = {k: c.get("salida", "")[-1500:]
                            for k, c in checks.items() if not c["ok"]}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1
    cfg = {"fx": steps, "scene_out": out_res}
    (proj / CFG_REL).write_text(json.dumps(cfg), encoding="utf-8")
    (proj / BUILD_REL).write_text(BUILDER_DEMO, encoding="utf-8")
    cmd = [gp, "--headless", "--path", str(proj), "--script",
           "res://" + BUILD_REL]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                             timeout=timeout_s)
    except subprocess.TimeoutExpired:
        result["ok"] = False
        result["error"] = "timeout"
        print(json.dumps(result, ensure_ascii=False, indent=2))
        _cleanup(proj, keep=True)
        return 1
    builder = None
    for line in (proc.stdout or "").splitlines():
        if line.startswith("ARGOS_JUICE "):
            try:
                builder = json.loads(line[len("ARGOS_JUICE "):])
            except ValueError:
                pass
    if builder is None:
        builder = {"ok": False, "error": "no_builder_output",
                   "returncode": proc.returncode,
                   "salida": ((proc.stderr or "") + (proc.stdout or ""))[-1500:]}
    ok = bool(builder.get("ok")) and proc.returncode == 0
    result["ok"] = ok
    result["scene_saved"] = bool(builder.get("scene_saved", False))
    result["builder_code"] = proc.returncode
    if "error" in builder:
        result["error"] = builder["error"]
    if "salida" in builder:
        result["salida_builder"] = builder["salida"]
    print(json.dumps(result, ensure_ascii=False, indent=2))
    _cleanup(proj, keep=not ok)
    return 0 if ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="ejemplos:\n"
               "  python3 argos_juice.py <proj> install\n"
               "  python3 argos_juice.py <proj> demo --fx shake\n")
    ap.add_argument("project")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser(
        "install", help="escribe res://scripts/argos_juice.gd y la "
                        "verifica con --check-only")
    sp.add_argument("--godot", default="")
    sp.add_argument("--timeout", type=int, default=120)
    dp = sub.add_parser(
        "demo", help="construye res://juice_demo.tscn (QA visual en bucle)")
    dp.add_argument("--fx", choices=DEMO_FX, default=None,
                    help="un solo fx en bucle (default: ciclo "
                         "pop/hit/pickup/shake)")
    dp.add_argument("--out", default="res://juice_demo.tscn")
    dp.add_argument("--godot", default="")
    dp.add_argument("--timeout", type=int, default=120)
    args = ap.parse_args(argv)
    if args.cmd == "install":
        return cmd_install(args.project, args.godot, args.timeout)
    return cmd_demo(args.project, args.fx, args.out, args.godot, args.timeout)


if __name__ == "__main__":
    sys.exit(main())
