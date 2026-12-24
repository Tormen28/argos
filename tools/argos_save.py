#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""argos_save.py — pack de GUARDADO para proyectos Godot 4.8.

NO es builder de recursos: GENERA un autoload GDScript y lo registra en
project.godot (edición de texto quirúrgica, idempotente). Nada de editores.

  install <proj> --mode slots|autosave|settings [--encrypted]
      Escribe res://autoload/argos_save.gd (extends Node, singleton):
      save_slot/load_slot/has_slot/delete_slot/list_slots y
      save_settings/load_settings; en modo autosave añade autosave() +
      señal `autosaved`. Guarda en user://argos_save/slot_<n>.cfg y
      settings.cfg con ConfigFile, escritura atómica (.tmp + .bak +
      rename) y version+migración (SAVE_VERSION). --encrypted usa
      save_encrypted_pass/load_encrypted_pass con clave embebida en el
      propio autoload: OFUSCACIÓN, no seguridad (ver references/save.md).
      Registra ArgosSave en [autoload] de project.godot sin duplicar.
      Salida: {ok, autoload, script, mode, encrypted, registered}.

  probe <proj>
      QA 100% automatizable: escribe res://.argos_save_probe.gd
      (SceneTree) que instancia el guardado, hace save_slot(1) ->
      load_slot(1) == original -> list_slots -> delete_slot(1), corre
      godot --headless --script, parsea la línea `ARGOS_SAVE_PROBE {...}`
      y limpia. OJO: usa el slot 1 real del proyecto.

Uso:
  python3 argos_save.py <proj> install --mode slots
  python3 argos_save.py <proj> install --mode autosave --encrypted
  python3 argos_save.py <proj> probe
"""
import argparse
import json
import os
import pathlib
import re
import subprocess
import sys

AUTOLOAD_NAME = "ArgosSave"
SCRIPT_RES = "res://autoload/argos_save.gd"
SCRIPT_REL = "autoload/argos_save.gd"
PROBE_RES = "res://.argos_save_probe.gd"
PROBE_REL = ".argos_save_probe.gd"
MODES = ("slots", "autosave", "settings")

HEADER_RE = re.compile(r"^\[[^\]]+\]$")

# Plantilla del autoload (sangría con TAB, como exige GDScript).
# Placeholders @@...@@: se sustituyen con str.replace (nada de format,
# el cuerpo lleva llaves y %).
AUTOLOAD_TEMPLATE = r'''extends Node
## ArgosSave — autoload de guardado, GENERADO por tools/argos_save.py.
## Regenerar con el mismo comando reescribe este archivo: no editar a mano.
##
## API (singleton de Godot: llamada estática desde cualquier script):
##   ArgosSave.save_slot(1, data) -> bool      load_slot(1) -> Dictionary
##   ArgosSave.has_slot(1) / delete_slot(1) / list_slots()
##   ArgosSave.save_settings(data) / load_settings()@@AUTOSAVE_API@@
##
## Qué guardar: DATOS PLANOS que TÚ capturas (Dictionary/Array/primitivos/
## Vector2-3...). Qué NO: Nodes, Objects, NodePaths, Callables — al cargar,
## reconstruye los objetos desde los datos, nunca al revés.
##
## Archivos: user://argos_save/slot_<n>.cfg y settings.cfg (ConfigFile),
## escritura atómica (.tmp + .bak + rename): un crash deja el save viejo o
## el nuevo, nunca uno a medias. Cada save lleva `version`; se migra al
## leer (ver _migrate).

@@SIGNAL@@const MODE := "@@MODE@@"
const ENCRYPTED := @@ENCRYPTED@@

## Versión del esquema de guardado. Bump cuando cambie QUÉ/CÓMO se guarda,
## y añade la rama `v -> v+1` en _migrate(). Los saves viejos se migran al
## leer; los de una build más nueva se rechazan ({}).
const SAVE_VERSION := 1

const SAVE_DIR := "user://argos_save/"
const SETTINGS_PATH := "user://argos_save/settings.cfg"

## OFUSCACIÓN, NO SEGURIDAD: la clave vive en texto plano dentro de este
## archivo (y por tanto en el binario exportado). Solo evita miradas y
## edits casuales; un jugador determinado la extrae en minutos. No guardes
## nada que no puedas permitirte que el jugador lea o modifique. Cambiar
## _PASSPHRASE (o regenerar con otro modo) invalida los .cfg cifrados.
const _PASSPHRASE := "@@PASSPHRASE@@"

# ------------------------------------------------------------------ slots

func _slot_path(slot: int) -> String:
	return SAVE_DIR + ("slot_%d.cfg" % slot)


func save_slot(slot: int, data: Dictionary) -> bool:
	if slot < 0:
		push_warning("ArgosSave: slot %d < 0; no se guarda" % slot)
		return false
	return _save_payload(_slot_path(slot), data)


func load_slot(slot: int) -> Dictionary:
	## {} si el slot no existe (o es ilegible / viene de una build futura).
	return _load_payload(_slot_path(slot))


func has_slot(slot: int) -> bool:
	var p := _slot_path(slot)
	return FileAccess.file_exists(p) or FileAccess.file_exists(p + ".bak")


func delete_slot(slot: int) -> bool:
	## true si borró algo (limpia también el .tmp/.bak del slot).
	var removed := false
	for suffix: String in ["", ".tmp", ".bak"]:
		var p := _slot_path(slot) + suffix
		if FileAccess.file_exists(p) and DirAccess.remove_absolute(p) == OK:
			removed = true
	return removed


func list_slots() -> Array[int]:
	var out: Array[int] = []
	var dir := DirAccess.open(SAVE_DIR)
	if dir == null:
		return out
	for fname in dir.get_files():
		if fname.begins_with("slot_") and fname.ends_with(".cfg"):
			var s := fname.trim_prefix("slot_").trim_suffix(".cfg")
			if s.is_valid_int():
				out.append(int(s))
	out.sort()
	return out

@@AUTOSAVE_FUNC@@# -------------------------------------------------------------- settings

func save_settings(data: Dictionary) -> bool:
	return _save_payload(SETTINGS_PATH, data)


func load_settings() -> Dictionary:
	## {} si nunca se guardaron (o son ilegibles).
	return _load_payload(SETTINGS_PATH)


# -------------------------------------------------------------------- core

func _save_payload(path: String, data: Dictionary) -> bool:
	var cfg := ConfigFile.new()
	cfg.set_value("meta", "version", SAVE_VERSION)
	cfg.set_value("data", "payload", data)
	return _write_cfg(path, cfg) == OK


func _load_payload(path: String) -> Dictionary:
	var cfg := _read_cfg(path)
	if cfg == null or not cfg.has_section_key("data", "payload"):
		return {}
	var payload = cfg.get_value("data", "payload")
	if not (payload is Dictionary):
		push_warning("ArgosSave: el payload de %s no es Dictionary" % path)
		return {}
	var from_version := int(cfg.get_value("meta", "version", 1))
	if from_version > SAVE_VERSION:
		push_warning("ArgosSave: %s v%d > SAVE_VERSION v%d (¿binario viejo?)" % [path, from_version, SAVE_VERSION])
		return {}
	return _migrate(payload, from_version)


func _migrate(data: Dictionary, from_version: int) -> Dictionary:
	## Sube `data` desde from_version hasta SAVE_VERSION, un paso por rama
	## (cada paso es puro v -> v+1; cada bump añade su rama aquí).
	var v := from_version
	while v < SAVE_VERSION:
		match v:
			# 1:
			#	data["dificultad"] = data.get("dificultad", "normal")
			_:
				push_warning("ArgosSave: falta migración v%d -> v%d" % [v, v + 1])
				return {}
		v += 1
	return data


func _write_cfg(path: String, cfg: ConfigFile) -> Error:
	## Atómico: escribe .tmp, conserva el anterior como .bak y renombra.
	var dir_err := _ensure_dir()
	if dir_err != OK:
		push_error("ArgosSave: no pude crear %s (code %d)" % [SAVE_DIR, dir_err])
		return dir_err
	var tmp := path + ".tmp"
	var err := OK
	if ENCRYPTED:
		err = cfg.save_encrypted_pass(tmp, _PASSPHRASE)
	else:
		err = cfg.save(tmp)
	if err != OK:
		push_error("ArgosSave: fallo escribiendo %s (code %d)" % [tmp, err])
		return err
	if FileAccess.file_exists(path):
		var bak := path + ".bak"
		if FileAccess.file_exists(bak):
			DirAccess.remove_absolute(bak)  # rename_absolute no pisa destino en Windows
		DirAccess.rename_absolute(path, bak)
	return DirAccess.rename_absolute(tmp, path)


func _read_cfg(path: String) -> ConfigFile:
	## null si no existe o no se puede leer. Prueba .bak si el principal
	## quedó corrupto (p.ej. un crash entre los dos renames de _write_cfg).
	for p: String in [path, path + ".bak"]:
		if not FileAccess.file_exists(p):
			continue
		var cfg := ConfigFile.new()
		var err := OK
		if ENCRYPTED:
			err = cfg.load_encrypted_pass(p, _PASSPHRASE)
		else:
			err = cfg.load(p)
		if err == OK:
			return cfg
		push_warning("ArgosSave: %s ilegible (code %d)" % [p, err])
	return null


func _ensure_dir() -> Error:
	if DirAccess.dir_exists_absolute(SAVE_DIR):
		return OK
	return DirAccess.make_dir_recursive_absolute(SAVE_DIR)
'''

AUTOSAVE_API_BLOCK = "\n##   ArgosSave.autosave(data, slot=0) -> bool  (señal: autosaved(slot))"
AUTOSAVE_SIGNAL_BLOCK = "signal autosaved(slot: int)\n\n"
AUTOSAVE_FUNC_BLOCK = (
    "# ----------------------------------------------------------------- autosave\n"
    "\n"
    "func autosave(data: Dictionary, slot: int = 0) -> bool:\n"
    "\t## Guarda en un slot apartado (0 por defecto) y emite autosaved(slot).\n"
    "\t## Llamar en fronteras seguras (checkpoint / fin de nivel), con estado\n"
    "\t## consistente — nunca en mitad de una acción.\n"
    "\tvar ok := save_slot(slot, data)\n"
    "\tif ok:\n"
    "\t\tautosaved.emit(slot)\n"
    "\treturn ok\n"
    "\n"
)

PROBE_TEMPLATE = r'''extends SceneTree
# Probe ARGOS_SAVE (generado por tools/argos_save.py; QA headless, sin
# editores). Ruta feliz completa: save_slot(1) -> load_slot(1) == original
# -> list_slots -> delete_slot(1) -> ha desaparecido. Borra lo que crea.
# OJO: usa el slot 1 real del proyecto — si guarda datos que quieres
# conservar, cópialos antes de sondear (references/save.md).

const SaveScript = preload("res://autoload/argos_save.gd")
const SLOT := 1

func _init() -> void:
	var save := SaveScript.new()
	var probe_data := {
		"name": "ArgosProbe", "hp": 73, "gold": 1250,
		"items": ["sword", "shield"],
		"pos": Vector2(3.5, -1.5), "nested": {"flag": true, "count": 9},
	}
	var wrote: bool = save.save_slot(SLOT, probe_data)
	var loaded: Dictionary = save.load_slot(SLOT)
	var roundtrip: bool = wrote and save.has_slot(SLOT) and loaded == probe_data
	var listed: bool = save.list_slots().has(SLOT)
	var deleted: bool = save.delete_slot(SLOT)
	var gone: bool = not save.has_slot(SLOT)
	var ok: bool = roundtrip and listed and deleted and gone
	print("ARGOS_SAVE_PROBE ", JSON.stringify({
		"ok": ok, "mode": SaveScript.MODE, "encrypted": SaveScript.ENCRYPTED,
		"slot": SLOT, "roundtrip": roundtrip, "listed": listed, "deleted": gone}))
	save.free()
	quit(0 if ok else 1)
'''


def autoload_gd(mode: str, encrypted: bool) -> str:
    """GDScript del autoload para (mode, encrypted). Determinista."""
    if mode not in MODES:
        raise ValueError("modo desconocido: %r" % mode)
    is_auto = mode == "autosave"
    return (AUTOLOAD_TEMPLATE
            .replace("@@AUTOSAVE_API@@", AUTOSAVE_API_BLOCK if is_auto else "")
            .replace("@@SIGNAL@@", AUTOSAVE_SIGNAL_BLOCK if is_auto else "")
            .replace("@@AUTOSAVE_FUNC@@", AUTOSAVE_FUNC_BLOCK if is_auto else "")
            .replace("@@MODE@@", mode)
            .replace("@@ENCRYPTED@@", "true" if encrypted else "false")
            .replace("@@PASSPHRASE@@", "argos-save-v1-" + mode))


def probe_gd() -> str:
    return PROBE_TEMPLATE


def register_autoload(text: str, name: str, res_path: str) -> tuple:
    """Añade `name="*res_path"` bajo [autoload] sin romper el resto.

    Devuelve (texto_nuevo, ya_estaba). Idempotente: si `name` ya está en la
    sección [autoload] (con cualquier valor) devuelve el texto intacto.
    Si no hay sección [autoload] la crea; se inserta tras [application] (o
    al final del archivo si no existe). Mantiene el formato de Godot: una
    línea en blanco entre secciones y un único salto de línea final.
    """
    entry = '%s="*%s"' % (name, res_path)
    lines = text.split("\n")
    first_auto = None
    first_app = None
    for i, ln in enumerate(lines):
        s = ln.strip()
        if HEADER_RE.match(s):
            low = s.lower()
            if low == "[autoload]" and first_auto is None:
                first_auto = i
            elif low == "[application]" and first_app is None:
                first_app = i

    def section_end(start: int) -> int:
        for j in range(start + 1, len(lines)):
            if HEADER_RE.match(lines[j].strip()):
                return j
        return len(lines)

    def last_content(start: int, end: int) -> int:
        for j in range(end - 1, start, -1):
            if lines[j].strip():
                return j
        return start

    key_re = re.compile(r"^%s\s*=" % re.escape(name))

    if first_auto is not None:
        end = section_end(first_auto)
        for j in range(first_auto + 1, end):
            if key_re.match(lines[j].strip()):
                return text, True  # ya registrado: no duplicar
        at = last_content(first_auto, end) + 1
        block = [entry]
        if at < len(lines) and HEADER_RE.match(lines[at].strip()):
            block.append("")  # una línea en blanco antes del header siguiente
        lines[at:at] = block
    else:
        if first_app is not None:
            anchor = last_content(first_app, section_end(first_app)) + 1
        else:
            anchor = last_content(-1, len(lines)) + 1
        block = ["", "[autoload]", "", entry]
        if anchor < len(lines) and HEADER_RE.match(lines[anchor].strip()):
            block.append("")
        lines[anchor:anchor] = block

    new_text = "\n".join(lines)
    if new_text and not new_text.endswith("\n"):
        new_text += "\n"
    return new_text, False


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


def install(project, mode: str, encrypted: bool):
    """Genera autoload/argos_save.gd y registra ArgosSave en project.godot.

    Devuelve (json_salida, exit_code). Idempotente: correr dos veces deja
    project.godot byte-idéntico (el .gd se regenera igual).
    """
    proj = pathlib.Path(project).resolve()
    pg = proj / "project.godot"
    if not pg.is_file():
        return {"ok": False, "error": "no_project", "detail": str(proj)}, 1
    if mode not in MODES:
        return {"ok": False, "error": "bad_mode", "detail": mode}, 1
    target = proj / SCRIPT_REL
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(autoload_gd(mode, encrypted), encoding="utf-8")
    text = pg.read_text(encoding="utf-8")
    new_text, _already = register_autoload(text, AUTOLOAD_NAME, SCRIPT_RES)
    if new_text != text:
        pg.write_text(new_text, encoding="utf-8")
    return {
        "ok": True,
        "autoload": AUTOLOAD_NAME,
        "script": SCRIPT_RES,
        "mode": mode,
        "encrypted": bool(encrypted),
        "registered": True,  # [autoload] contiene ArgosSave (ya estaba o recién insertado)
    }, 0


def probe(project, godot: str = "", timeout_s: int = 120):
    """Corre el probe headless y parsea `ARGOS_SAVE_PROBE {...}`.

    Devuelve (json_salida, exit_code). Limpia el script temporal SIEMPRE
    (se regenera con cada probe). Sin editores.
    """
    proj = pathlib.Path(project).resolve()
    if not (proj / "project.godot").is_file():
        return {"ok": False, "error": "no_project", "detail": str(proj)}, 1
    if not (proj / SCRIPT_REL).is_file():
        return {"ok": False, "error": "not_installed",
                "hint": "corre primero: install"}, 1
    probe_path = proj / PROBE_REL
    probe_path.write_text(probe_gd(), encoding="utf-8")
    cmd = [_godot_bin(godot), "--headless", "--path", str(proj),
           "--script", PROBE_RES]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout_s)
        result = None
        for line in (proc.stdout or "").splitlines():
            if line.startswith("ARGOS_SAVE_PROBE "):
                try:
                    result = json.loads(line[len("ARGOS_SAVE_PROBE "):])
                except ValueError:
                    pass
        if result is None:
            result = {"ok": False, "error": "no_probe_output",
                      "returncode": proc.returncode,
                      "stderr_tail": (proc.stderr or "")[-600:],
                      "stdout_tail": (proc.stdout or "")[-600:]}
        result["ok"] = bool(result.get("ok")) and proc.returncode == 0
        return result, (0 if result["ok"] else 1)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "timeout", "cmd": cmd[:2]}, 1
    except OSError as e:
        return {"ok": False, "error": "godot_launch_failed", "detail": str(e)}, 1
    finally:
        try:
            probe_path.unlink()
        except OSError:
            pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("project")
    sub = ap.add_subparsers(dest="cmd", required=True)
    ip = sub.add_parser("install", help="genera el autoload y lo registra")
    ip.add_argument("--mode", default="slots", choices=MODES)
    ip.add_argument("--encrypted", action="store_true")
    pp = sub.add_parser("probe", help="QA headless del pack (JSON)")
    pp.add_argument("--godot", default="")
    pp.add_argument("--timeout", type=int, default=120)
    args = ap.parse_args(argv)
    if args.cmd == "install":
        out, rc = install(args.project, args.mode, args.encrypted)
    else:
        out, rc = probe(args.project, args.godot, args.timeout)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return rc


if __name__ == "__main__":
    sys.exit(main())
