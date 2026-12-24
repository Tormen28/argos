#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""argos_tests.py — scaffold + runner de tests GDScript headless SIN GUT (autocontenido).

Hermano liviano de tools/argos_gut.py: GUT sirve a los proyectos que ya traen
el addon instalado; este pack vale para cualquier proyecto Godot 4.x con cero
dependencias — el runner vive en el propio proyecto (res://tests/run_tests.gd).

TRAMPA conocida (skills/argos/references/tests.md): `godot --headless` puede
terminar con exit 0 aunque fallen aserciones, salten errores de runtime o no se
recolecte ni un test. Por eso `run` NO propaga el exit de godot: parsea el
resumen que imprime el runner (linea ARGOS_TESTS {json} o lineas PASS/FAIL) y
decide su propio exit 0/1.

Uso:
  python tools/argos_tests.py scaffold <proj> [--force]
  python tools/argos_tests.py run <proj> [--pattern test_*.gd] [--timeout 60]

Salida de `run` (stdout, una linea JSON): {"ok":…,"total":…,"passed":…,"failed":…,"failures":[…]}
La salida cruda de godot se replica a stderr como log humano (ARGOS_QUIET=1 la silencia).
Exit codes: 0 verde, 1 rojo, 2 error de uso/entorno.
"""
import argparse
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

DEFAULT_PATTERN = "test_*.gd"
DEFAULT_TIMEOUT = 60


def _default_godot() -> str:
    """Mismo criterio que argos_gut._default_godot (Linux-aware)."""
    if os.name == "nt":
        return os.path.expanduser(
            "~/tools/godot/4.7.2-stable/Godot_v4.7.2-stable_win64_console.exe")
    local = os.path.expanduser("~/.local/bin/godot")
    if os.path.isfile(local) and os.access(local, os.X_OK):
        return local
    return "godot"


def die(msg: str, code: int = 2):
    print("argos_tests: ERROR: " + msg, file=sys.stderr)
    sys.exit(code)


# ------------------------------- plantillas --------------------------------

RUNNER_GD = """# res://tests/run_tests.gd — runner de tests GDScript headless SIN GUT.
# Invocacion sin editor (raiz del proyecto):
#   godot --headless --path <proj> --script res://tests/run_tests.gd -- --pattern test_*.gd
# (tambien env ARGOS_TESTS_PATTERN; o envuelto por tools/argos_tests.py run)
#
# Convencion de un test (ver res://tests/README.md):
#   - archivo test_*.gd que `extends RefCounted`
#   - cada `func test_*() -> bool` termina en `return true`
#   - aserciones con `assert(cond, "mensaje")`
#
# Honestidad del exit: el runner cuenta el mismo los fallos y llama quit()
# con codigo propio — `godot --headless` NO devuelve exit != 0 solo porque
# fallo un assert. La linea ARGOS_TESTS {json} es la verdad que parsea el
# tool, y 0 tests recolectados = ROJO (suite ausente no es verde).
extends SceneTree

const DEFAULT_PATTERN := "test_*.gd"

var passed := 0
var failed := 0
var failures: Array = []


func _initialize() -> void:
	var pattern := _pattern()
	_run_dir(pattern)
	var total := passed + failed
	var ok := failed == 0 and total > 0
	if total == 0:
		var msg := "run_tests: 0 tests recolectados (patron '%s' o res://tests vacio)" % pattern
		push_error("FAIL " + msg)
		failures.append(msg)
		print("FAIL " + msg)
	print("ARGOS_TESTS " + JSON.stringify({"ok": ok, "total": total, "passed": passed, "failed": failed, "failures": failures}))
	quit(0 if ok else 1)


func _pattern() -> String:
	var args := OS.get_cmdline_user_args()
	for i in range(args.size()):
		if String(args[i]) == "--pattern" and i + 1 < args.size():
			return String(args[i + 1])
	var env := OS.get_environment("ARGOS_TESTS_PATTERN")
	if not env.is_empty():
		return env
	return DEFAULT_PATTERN


func _run_dir(pattern: String) -> void:
	var dir := DirAccess.open("res://tests")
	if dir == null:
		var msg := "run_tests: falta res://tests"
		push_error("FAIL " + msg)
		failures.append(msg)
		failed += 1
		print("FAIL " + msg)
		return
	var names: Array = []
	dir.list_dir_begin()
	var f := dir.get_next()
	while not f.is_empty():
		if not dir.current_is_dir() and not f.begins_with(".") and f.match(pattern):
			names.append(f)
		f = dir.get_next()
	dir.list_dir_end()
	names.sort()
	for n in names:
		_run_file(String(n))


func _run_file(file_name: String) -> void:
	var path := "res://tests/" + file_name
	var script: GDScript = load(path)
	if script == null:
		_fail(file_name + ": no cargo (parse error?)")
		return
	var inst = script.new()
	if inst == null:
		_fail(file_name + ": no instancio")
		return
	var methods: Array = []
	for mi in script.get_script_method_list():
		var mname := String(mi["name"])
		if mname.begins_with("test_"):
			methods.append(mname)
	methods.sort()
	if methods.is_empty():
		_fail(file_name + ": sin funciones test_*")
		return
	for m in methods:
		# Un assert fallido o un error runtime aborta SOLO esta funcion:
		# call() devuelve el valor por defecto (no true) y el resto sigue.
		var r = inst.call(String(m))
		if r == true:
			passed += 1
			print("PASS %s.%s" % [file_name, m])
		else:
			_fail("%s.%s (no retorno true: assert o error runtime)" % [file_name, m])


func _fail(label: String) -> void:
	failed += 1
	failures.append(label)
	print("FAIL %s" % label)
"""

SMOKE_GD = """# res://tests/test_smoke.gd — ejemplo minimo de test (borralo o dejalo).
# Estructura: extends RefCounted; cada `func test_*() -> bool` usa
# assert(cond, "mensaje") y SIEMPRE termina en `return true`.
extends RefCounted


func test_aritmetica() -> bool:
	assert(2 + 2 == 4, "2 + 2 debe dar 4")
	assert(10 % 3 == 1, "10 % 3 debe dar 1")
	return true


func test_string_format() -> bool:
	var nombre := "argos"
	assert(nombre.length() == 5, "longitud inesperada: %d" % nombre.length())
	assert("hola %s" % nombre == "hola argos", "el formato debe sustituir el marcador")
	return true


func test_array_sort() -> bool:
	var a: Array = [3, 1, 2]
	a.sort()
	assert(a == [1, 2, 3], "sort ascendente, got %s" % str(a))
	return true
"""

README_MD = """# tests/ — GDScript headless sin GUT (autocontenido)

Runner: `res://tests/run_tests.gd` (SceneTree). Cero addons; GUT queda para los
proyectos que ya lo traen (`tools/argos_gut.py` del workspace).

## Estructura de un test

- Archivo `test_*.gd` con `extends RefCounted`.
- Cada `func test_*() -> bool` usa `assert(cond, "mensaje")` y su ultima linea
  es `return true` (si un assert aborta la funcion, el runner lo cuenta como
  FAIL, no lo salta en silencio).

## Ejecutar

	godot --headless --path <raiz> --script res://tests/run_tests.gd
	godot --headless --path <raiz> --script res://tests/run_tests.gd -- --pattern test_*.gd
	python tools/argos_tests.py run <raiz>          # JSON + exit honesto

El runner imprime `PASS/FAIL <archivo>.<test>`, una linea final
`ARGOS_TESTS {json}` y sale con `quit(1)` si fallo algo **o si recolecto 0
tests**. El exit de godot por si solo NO es prueba de verde.
"""


# ------------------------------- scaffold ----------------------------------

def _write_if_missing(path: pathlib.Path, content: str, force: bool) -> str:
    if path.exists() and not force:
        return "ya existe (usar --force para pisar)"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return "creado"


def cmd_scaffold(project: pathlib.Path, force: bool) -> int:
    if not (project / "project.godot").exists():
        die("no es proyecto Godot (falta project.godot): %s" % project)
    targets = (
        (project / "tests" / "run_tests.gd", RUNNER_GD),
        (project / "tests" / "test_smoke.gd", SMOKE_GD),
        (project / "tests" / "README.md", README_MD),
    )
    for path, content in targets:
        print("[argos_tests] %s: %s"
              % (path.relative_to(project), _write_if_missing(path, content, force)))
    print("[argos_tests] listo. Correr: python tools/argos_tests.py run %s" % project)
    return 0


# --------------------------- parseo y veredicto -----------------------------

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _normalize(d: dict) -> dict:
    return {
        "ok": bool(d.get("ok")),
        "total": int(d.get("total", 0)),
        "passed": int(d.get("passed", 0)),
        "failed": int(d.get("failed", 0)),
        "failures": [str(x) for x in (d.get("failures") or [])],
    }


def parse_output(text: str) -> dict:
    """Resumen desde la salida del runner. Prioridad: linea ARGOS_TESTS {json};
    fallback: conteo de lineas PASS/FAIL; nada de eso = ROJO ruidoso."""
    clean = ANSI_RE.sub("", text or "")
    m = re.search(r"(?m)^ARGOS_TESTS\s+(\{.*\})\s*$", clean)
    if m:
        try:
            return _normalize(json.loads(m.group(1)))
        except (ValueError, TypeError):
            pass  # JSON roto: caer al conteo de lineas
    passed = len(re.findall(r"(?m)^PASS\b", clean))
    fail_lines = [ln.strip() for ln in clean.splitlines() if ln.startswith("FAIL")]
    if passed + len(fail_lines) == 0:
        return {"ok": False, "total": 0, "passed": 0, "failed": 0,
                "failures": ["sin resumen ARGOS_TESTS ni lineas PASS/FAIL "
                             "(runner roto, timeout o crash?)"]}
    return {"ok": not fail_lines, "total": passed + len(fail_lines),
            "passed": passed, "failed": len(fail_lines), "failures": fail_lines}


def verdict(summary: dict, godot_exit: int) -> dict:
    """Politica de exit honesto: manda el resumen, NO el exit de godot.
    Trampa cubierta: godot exit 0 con fallos en el resumen = ROJO.
    Reciproco sospechoso: resumen verde con godot exit != 0 = ROJO.
    Y un verde con 0 tests es falso verde (suite ausente != verde)."""
    result = dict(summary)
    if result["ok"] and result["total"] <= 0:
        result["ok"] = False
        result["failures"] = result["failures"] + ["resumen ok con 0 tests: falso verde"]
    if not result["ok"]:
        return result
    if godot_exit == 0:
        return result
    result["ok"] = False
    result["failures"] = result["failures"] + ["godot exit %d pese a resumen ok" % godot_exit]
    return result


# ---------------------------------- run -------------------------------------

def run_godot(cmd, timeout: int, env=None):
    """Punto de inyeccion para tests (tools/test_tests.py lo mockea)."""
    r = subprocess.run(cmd, capture_output=True, text=True, errors="replace",
                       timeout=timeout, env=env)
    return (r.stdout or "") + (r.stderr or ""), r.returncode


def cmd_run(project: pathlib.Path, pattern: str, timeout: int, godot: str) -> int:
    if not (project / "project.godot").exists():
        die("no es proyecto Godot (falta project.godot): %s" % project)
    if not (project / "tests" / "run_tests.gd").exists():
        die("falta res://tests/run_tests.gd en %s: corre primero `scaffold %s`"
            % (project, project))
    if not (pathlib.Path(godot).exists() or shutil.which(godot)):
        die("Godot no encontrado: %s (usa --godot o ARGOS_GODOT)" % godot)
    cmd = [godot, "--headless", "--path", str(project),
           "--script", "res://tests/run_tests.gd", "--", "--pattern", pattern]
    env = dict(os.environ, ARGOS_TESTS_PATTERN=pattern)
    print("[argos_tests] " + " ".join(cmd), file=sys.stderr)
    try:
        raw, rc = run_godot(cmd, timeout, env)
    except subprocess.TimeoutExpired:
        result = {"ok": False, "total": 0, "passed": 0, "failed": 0,
                  "failures": ["timeout de %ds: await colgado o runner sin quit() "
                               "(pitfalls en skills/argos/references/tests.md)" % timeout]}
        print(json.dumps(result))
        return 1
    if raw and os.environ.get("ARGOS_QUIET") != "1":
        print(raw, file=sys.stderr, end="" if raw.endswith("\n") else "\n")
    result = verdict(parse_output(raw), rc)
    print(json.dumps(result))
    print("[argos_tests] %s — passed=%d failed=%d total=%d (godot exit=%d)"
          % ("VERDE" if result["ok"] else "ROJO", result["passed"],
             result["failed"], result["total"], rc), file=sys.stderr)
    return 0 if result["ok"] else 1


# --------------------------------- main -------------------------------------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="argos_tests.py",
        description="Scaffold + runner de tests GDScript headless SIN GUT "
                    "(autocontenido, exit honesto).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("scaffold",
                        help="crea res://tests/ (runner + smoke + README), idempotente")
    sp.add_argument("project", help="raiz del proyecto Godot (con project.godot)")
    sp.add_argument("--force", action="store_true", help="pisa archivos ya existentes")
    rp = sub.add_parser("run",
                        help="corre la suite headless; JSON por stdout y exit honesto")
    rp.add_argument("project", help="raiz del proyecto Godot")
    rp.add_argument("--pattern", default=DEFAULT_PATTERN,
                    help="glob de archivos de test (default: %(default)s)")
    rp.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT,
                    help="segundos maximos de godot (default: %(default)s)")
    rp.add_argument("--godot", default=os.environ.get("ARGOS_GODOT") or _default_godot(),
                    help="binario de Godot (default: ARGOS_GODOT o autodeteccion)")
    args = ap.parse_args(argv)
    project = pathlib.Path(args.project).expanduser().resolve()
    if args.cmd == "scaffold":
        return cmd_scaffold(project, args.force)
    return cmd_run(project, args.pattern, args.timeout, args.godot)


if __name__ == "__main__":
    sys.exit(main())
