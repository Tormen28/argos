#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""argos_ui.py — pack de UI legible (HUD + menús) para Godot 4.8.

Mismo patrón que argos_lighting: presets como datos + builder GDScript
temporal (.argos_ui_cfg.json / .argos_ui_build.gd) corrido headless con
ResourceSaver (nunca .tscn a mano). Marker 'ARGOS_UI {...}' + limpieza.

Comandos:
  hud   <proj> --preset minimal|hearts|score [--out res://ui/hud_<p>.tscn]
  menu  <proj> --preset title|pause        [--out res://ui/menu_<p>.tscn]
  demo  <proj>                             [--out res://ui_demo.tscn]

Presets HUD (1600x900, margen 24-32, nada cortado):
  minimal  CanvasLayer 'HUD_minimal' + Label marcador '◆ 00' sup-izq.
  score    CanvasLayer 'HUD_score' + Label 'PUNTOS 0' grande centrado arriba.
  hearts   CanvasLayer 'HUD_hearts' + HBox con 5 Labels '♥'/'♡' + Label texto.

Presets menú (Control full-rect, PanelContainer centrado anchors 0.5):
  title    'MI JUEGO' + Jugar/Opciones/Salir.
  pause    'PAUSA' + Reanudar/Reiniciar/Salir.
Botones min 280x48, focus neighbors declarados (vertical entre hermanos,
laterales a sí mismo), focus_mode default (FOCUS_ALL).

Reglas 4.8 verificadas:
  - theme colors van como Color directas (la UI NO hace sRGB->linear).
  - Legibilidad: font_size >= 24 + outline negro 6-8 o fondo oscuro.
  - '♥/♡/◆' NO están en la fuente por defecto (Open Sans SemiBold, sin
    fallbacks): los labels con símbolos llevan override SystemFont
    (DejaVu Sans...), que sí los tiene.
  - Un error de script en el builder cuelga godot headless: siempre
    corre con timeout.

Salida JSON {ok, out, preset}.

QA: 'demo' junta HUD score + menú title en un .tscn para capturar de una
vez; abre con ARGOS windowed y captura (capture_editor_2d / rt-capture),
no confíes en que "se ve" sin captura.
"""
import argparse
import json
import os
import pathlib
import subprocess
import sys

HUD_PRESETS = {
    "minimal": {
        "label": "HUD mínimo: marcador en esquina superior izquierda",
        "root": "HUD_minimal",
        "layer": 1,
        "margin": 28,
        "items": [
            {"type": "symbol_label", "name": "Marker", "text": "◆ 00",
             "place": "top_left", "w": 260, "h": 48,
             "font_size": 26, "outline": 8, "color": [1.0, 1.0, 1.0]},
        ],
    },
    "score": {
        "label": "HUD de puntos: número grande centrado arriba",
        "root": "HUD_score",
        "layer": 1,
        "margin": 28,
        "items": [
            {"type": "label", "name": "Score", "text": "PUNTOS 0",
             "place": "top_center", "w": 520, "h": 64,
             "font_size": 40, "outline": 8, "align": "center",
             "color": [1.0, 1.0, 1.0]},
        ],
    },
    "hearts": {
        "label": "HUD de vidas: 5 corazones + texto",
        "root": "HUD_hearts",
        "layer": 1,
        "margin": 28,
        "items": [
            {"type": "hearts_row", "name": "Hearts", "place": "top_left",
             "w": 440, "h": 56, "font_size": 30, "outline": 6,
             "count": 5, "lives": 3, "full": "♥", "empty": "♡",
             "full_color": [1.0, 0.28, 0.34],
             "empty_color": [0.55, 0.55, 0.58],
             "text": "VIDAS", "text_font_size": 24,
             "text_color": [1.0, 1.0, 1.0]},
        ],
    },
}

MENU_PRESETS = {
    "title": {
        "label": "Menú de título (Jugar/Opciones/Salir)",
        "root": "Menu_title",
        "title_text": "MI JUEGO",
        "title_size": 72,
        "panel_w": 760, "panel_h": 620,
        "btn_w": 280, "btn_h": 48, "btn_font": 28,
        "buttons": ["Jugar", "Opciones", "Salir"],
    },
    "pause": {
        "label": "Menú de pausa (Reanudar/Reiniciar/Salir)",
        "root": "Menu_pause",
        "title_text": "PAUSA",
        "title_size": 56,
        "panel_w": 640, "panel_h": 520,
        "btn_w": 280, "btn_h": 48, "btn_font": 28,
        "buttons": ["Reanudar", "Reiniciar", "Salir"],
    },
}

BUILDER = r'''extends SceneTree
# Builder ARGOS_UI (generado por tools/argos_ui.py).
# Construye HUD/menú/demo desde .argos_ui_cfg.json y guarda el .tscn con
# ResourceSaver (nunca .tscn a mano). Reglas 4.8:
#  - theme colors: Color directas (la UI NO convierte sRGB->linear).
#  - legibilidad: font_size >= 24 + outline negro 6-8.
#  - '♥/◆' no existen en la fuente por defecto (Open Sans SemiBold, sin
#    fallbacks): los labels con símbolos llevan SystemFont (DejaVu Sans...).

var _sym_font: Font = null


func _init() -> void:
	var cfg: Dictionary = JSON.parse_string(FileAccess.get_file_as_string("res://.argos_ui_cfg.json"))
	var root: Node
	var mode: String = cfg["mode"]
	if mode == "hud":
		root = _build_hud(cfg["preset"])
	elif mode == "menu":
		root = _build_menu(cfg["preset"])
	else:
		root = _build_demo(cfg["hud_score"], cfg["menu_title"])
	_own(root, root)
	var ps := PackedScene.new()
	var perr := ps.pack(root)
	if perr != OK:
		print("ARGOS_UI ", JSON.stringify({"ok": false, "error": "pack_failed", "code": perr}))
		quit(1)
		return
	var serr := ResourceSaver.save(ps, cfg["out"])
	var ok := serr == OK
	print("ARGOS_UI ", JSON.stringify({"ok": ok, "out": cfg["out"], "preset": cfg["preset_name"], "code": serr}))
	quit(0 if ok else 1)


func _symfont() -> Font:
	if _sym_font == null:
		var sf := SystemFont.new()
		sf.font_names = PackedStringArray(["DejaVu Sans", "Noto Sans Symbols 2", "Symbola", "FreeSans"])
		_sym_font = sf
	return _sym_font


func _col(v: Variant) -> Color:
	# A diferencia de argos_lighting: sin pow 2.2. Los colores de theme/UI
	# van directos: el preset se autoriza con lo que se quiere ver.
	var a: Array = v
	return Color(a[0], a[1], a[2])


func _label(spec: Dictionary, symbol: bool) -> Label:
	var l := Label.new()
	l.name = String(spec["name"])
	l.text = String(spec["text"])
	l.unique_name_in_owner = true
	l.add_theme_font_size_override("font_size", int(spec["font_size"]))
	l.add_theme_color_override("font_color", _col(spec.get("color", [1.0, 1.0, 1.0])))
	l.add_theme_constant_override("outline_size", int(spec["outline"]))
	l.add_theme_color_override("font_outline_color", Color(0, 0, 0))
	if symbol:
		l.add_theme_font_override("font", _symfont())
	if String(spec.get("align", "left")) == "center":
		l.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	# El HUD nunca se come clicks.
	l.mouse_filter = Control.MOUSE_FILTER_IGNORE
	return l


func _place(c: Control, spec: Dictionary, margin: int) -> void:
	# Anclas + offsets explícitos. Pitfall 4.8: set_anchors_preset() resetea
	# los offsets (keep_offsets=false); asignar anchor_*/offset_* a mano es
	# determinista y nada queda cortado en 1600x900 con margen 24-32.
	var w: int = int(spec["w"])
	var h: int = int(spec["h"])
	c.anchor_left = 0.0
	c.anchor_top = 0.0
	c.anchor_right = 0.0
	c.anchor_bottom = 0.0
	if String(spec["place"]) == "top_center":
		c.anchor_left = 0.5
		c.anchor_right = 0.5
		c.offset_left = -w / 2
		c.offset_top = margin
		c.offset_right = w / 2
		c.offset_bottom = margin + h
	else:
		c.offset_left = margin
		c.offset_top = margin
		c.offset_right = margin + w
		c.offset_bottom = margin + h


func _hearts_row(spec: Dictionary) -> HBoxContainer:
	var hb := HBoxContainer.new()
	hb.name = String(spec["name"])
	hb.unique_name_in_owner = true
	hb.add_theme_constant_override("separation", 8)
	hb.mouse_filter = Control.MOUSE_FILTER_IGNORE
	var count: int = int(spec["count"])
	var lives: int = int(spec["lives"])
	for i in range(count):
		var h := Label.new()
		h.name = "Heart%d" % (i + 1)
		var full := i < lives
		h.text = String(spec["full"] if full else spec["empty"])
		h.add_theme_font_size_override("font_size", int(spec["font_size"]))
		h.add_theme_constant_override("outline_size", int(spec["outline"]))
		h.add_theme_color_override("font_outline_color", Color(0, 0, 0))
		h.add_theme_color_override("font_color", _col(spec["full_color"] if full else spec["empty_color"]))
		# ♥/♡ no están en Open Sans SemiBold: override SystemFont.
		h.add_theme_font_override("font", _symfont())
		h.mouse_filter = Control.MOUSE_FILTER_IGNORE
		hb.add_child(h)
	var t := Label.new()
	t.name = "LivesText"
	t.text = String(spec["text"])
	t.add_theme_font_size_override("font_size", int(spec["text_font_size"]))
	t.add_theme_constant_override("outline_size", int(spec["outline"]))
	t.add_theme_color_override("font_outline_color", Color(0, 0, 0))
	t.add_theme_color_override("font_color", _col(spec.get("text_color", [1.0, 1.0, 1.0])))
	t.mouse_filter = Control.MOUSE_FILTER_IGNORE
	hb.add_child(t)
	return hb


func _item(spec: Dictionary, margin: int) -> Control:
	var c: Control
	if String(spec["type"]) == "hearts_row":
		c = _hearts_row(spec)
	else:
		c = _label(spec, String(spec["type"]) == "symbol_label")
	_place(c, spec, margin)
	return c


func _build_hud(p: Dictionary) -> CanvasLayer:
	var root := CanvasLayer.new()
	root.name = String(p["root"])
	root.layer = int(p["layer"])
	for spec in p["items"]:
		root.add_child(_item(spec, int(p["margin"])))
	return root


func _build_menu(p: Dictionary) -> Control:
	var root := Control.new()
	root.name = String(p["root"])
	# Full-rect: anclas 0..1, offsets 0.
	root.anchor_right = 1.0
	root.anchor_bottom = 1.0
	# STOP: el menú se comporta como modal (bloquea clicks al juego).
	# Pitfall mouse_filter: cámbialo a IGNORE si quieres click-through.
	root.mouse_filter = Control.MOUSE_FILTER_STOP

	var bg := ColorRect.new()
	bg.name = "Backdrop"
	bg.color = Color(0.03, 0.04, 0.08, 0.55)
	bg.anchor_right = 1.0
	bg.anchor_bottom = 1.0
	bg.mouse_filter = Control.MOUSE_FILTER_IGNORE
	root.add_child(bg)

	var panel := PanelContainer.new()
	panel.name = "Panel"
	# Centrado a mano: anclas 0.5 + offsets simétricos (sin presets).
	var pw: int = int(p["panel_w"])
	var ph: int = int(p["panel_h"])
	panel.anchor_left = 0.5
	panel.anchor_top = 0.5
	panel.anchor_right = 0.5
	panel.anchor_bottom = 0.5
	panel.offset_left = -pw / 2
	panel.offset_top = -ph / 2
	panel.offset_right = pw / 2
	panel.offset_bottom = ph / 2
	var sbf := StyleBoxFlat.new()
	sbf.bg_color = Color(0.07, 0.08, 0.11, 0.94)
	sbf.corner_radius_top_left = 12
	sbf.corner_radius_top_right = 12
	sbf.corner_radius_bottom_right = 12
	sbf.corner_radius_bottom_left = 12
	sbf.content_margin_left = 40.0
	sbf.content_margin_right = 40.0
	sbf.content_margin_top = 36.0
	sbf.content_margin_bottom = 36.0
	panel.add_theme_stylebox_override("panel", sbf)
	root.add_child(panel)

	var col := VBoxContainer.new()
	col.name = "Column"
	col.alignment = BoxContainer.ALIGNMENT_CENTER
	col.add_theme_constant_override("separation", 48)
	panel.add_child(col)

	var title := Label.new()
	title.name = "Title"
	title.unique_name_in_owner = true
	title.text = String(p["title_text"])
	title.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	title.add_theme_font_size_override("font_size", int(p["title_size"]))
	title.add_theme_color_override("font_color", Color(1, 1, 1))
	title.add_theme_constant_override("outline_size", 8)
	title.add_theme_color_override("font_outline_color", Color(0, 0, 0))
	col.add_child(title)

	var btns := VBoxContainer.new()
	btns.name = "Buttons"
	btns.alignment = BoxContainer.ALIGNMENT_CENTER
	btns.add_theme_constant_override("separation", 16)
	col.add_child(btns)

	var names: Array = p["buttons"]
	for i in range(names.size()):
		var b := Button.new()
		b.name = String(names[i])
		b.text = String(names[i])
		b.unique_name_in_owner = true
		b.custom_minimum_size = Vector2(int(p["btn_w"]), int(p["btn_h"]))
		b.size_flags_horizontal = Control.SIZE_SHRINK_CENTER
		# FOCUS_ALL es el default de Button; declarado explícito.
		b.focus_mode = Control.FOCUS_ALL
		b.add_theme_font_size_override("font_size", int(p["btn_font"]))
		if i > 0:
			b.focus_neighbor_top = NodePath("../" + String(names[i - 1]))
		if i < names.size() - 1:
			b.focus_neighbor_bottom = NodePath("../" + String(names[i + 1]))
		# Laterales al propio nodo ('.'): solo se recorre arriba/abajo.
		b.focus_neighbor_left = NodePath(".")
		b.focus_neighbor_right = NodePath(".")
		btns.add_child(b)
	return root


func _build_demo(hud_p: Dictionary, menu_p: Dictionary) -> CanvasLayer:
	var root := CanvasLayer.new()
	root.name = "UI_Demo"
	root.layer = 10
	# HUD score arriba + menú title centrado encima: una captura muestra todo.
	for spec in hud_p["items"]:
		root.add_child(_item(spec, int(hud_p["margin"])))
	root.add_child(_build_menu(menu_p))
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


def _assemble(mode, preset_name, out):
    cfg = {"mode": mode, "preset_name": preset_name, "out": out}
    if mode == "hud":
        cfg["preset"] = HUD_PRESETS[preset_name]
    elif mode == "menu":
        cfg["preset"] = MENU_PRESETS[preset_name]
    else:
        cfg["hud_score"] = HUD_PRESETS["score"]
        cfg["menu_title"] = MENU_PRESETS["title"]
    return cfg


def run(project, cfg, godot="", timeout_s=120):
    proj = pathlib.Path(project).resolve()
    if not (proj / "project.godot").exists():
        print(json.dumps({"ok": False, "error": "no_project", "out": cfg["out"],
                          "preset": cfg["preset_name"], "detail": str(proj)},
                         ensure_ascii=False))
        return 1
    out = cfg["out"]
    if not (out.startswith("res://") and out.endswith(".tscn")
            and ".." not in out.split("/")):
        print(json.dumps({"ok": False, "error": "bad_out", "out": out,
                          "preset": cfg["preset_name"]}, ensure_ascii=False))
        return 1
    # ResourceSaver no crea directorios: el lado Python prepara res://ui/.
    rel = out[len("res://"):]
    os.makedirs(str((proj / rel).parent), exist_ok=True)
    (proj / ".argos_ui_cfg.json").write_text(json.dumps(cfg), encoding="utf-8")
    (proj / ".argos_ui_build.gd").write_text(BUILDER, encoding="utf-8")

    cmd = [_godot_bin(godot), "--headless", "--path", str(proj),
           "--script", "res://.argos_ui_build.gd"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout_s)
    except subprocess.TimeoutExpired:
        # Un error de script en el builder cuelga godot headless (quit()
        # nunca corre): el timeout es la única salida limpia.
        print(json.dumps({"ok": False, "error": "timeout", "out": out,
                          "preset": cfg["preset_name"]}, ensure_ascii=False))
        _cleanup(proj, keep=True)
        return 1

    result = None
    for line in (proc.stdout or "").splitlines():
        if line.startswith("ARGOS_UI "):
            try:
                result = json.loads(line[len("ARGOS_UI "):])
            except ValueError:
                pass
    ok = bool(result and result.get("ok")) and proc.returncode == 0
    if result is None:
        result = {"ok": False, "error": "no_builder_output",
                  "returncode": proc.returncode,
                  "stderr_tail": (proc.stderr or "")[-600:],
                  "stdout_tail": (proc.stdout or "")[-600:]}
    result["ok"] = ok
    result.setdefault("out", out)
    result.setdefault("preset", cfg["preset_name"])
    print(json.dumps(result, ensure_ascii=False, indent=2))
    # Limpieza de temporales del builder; en fallo se dejan para debug.
    _cleanup(proj, keep=not ok)
    return 0 if ok else 1


def _cleanup(proj: pathlib.Path, keep: bool) -> None:
    if keep:
        return
    for rel in (".argos_ui_build.gd", ".argos_ui_cfg.json"):
        try:
            (proj / rel).unlink()
        except OSError:
            pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("project")
    sub = ap.add_subparsers(dest="cmd", required=True)
    hud = sub.add_parser("hud", help="HUD minimal|hearts|score")
    hud.add_argument("--preset", default="minimal", choices=sorted(HUD_PRESETS))
    menu = sub.add_parser("menu", help="menú title|pause")
    menu.add_argument("--preset", default="title", choices=sorted(MENU_PRESETS))
    demo = sub.add_parser("demo", help="HUD score + menú title en un .tscn")
    for sp in (hud, menu, demo):
        sp.add_argument("--out")
        sp.add_argument("--godot", default="")
        sp.add_argument("--timeout", type=int, default=120)
    args = ap.parse_args(argv)
    if args.cmd == "hud":
        out = args.out or ("res://ui/hud_%s.tscn" % args.preset)
        cfg = _assemble("hud", args.preset, out)
    elif args.cmd == "menu":
        out = args.out or ("res://ui/menu_%s.tscn" % args.preset)
        cfg = _assemble("menu", args.preset, out)
    else:
        out = args.out or "res://ui_demo.tscn"
        cfg = _assemble("demo", "demo", out)
    return run(args.project, cfg, args.godot, args.timeout)


if __name__ == "__main__":
    sys.exit(main())
