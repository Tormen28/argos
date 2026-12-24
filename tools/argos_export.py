#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""argos_export.py — export_presets.cfg por target + export headless honesto.

Dos subcomandos:

  <proj> preset --target linux|web|windows
      Genera/actualiza `export_presets.cfg` con una sección [preset.N] propia
      (name, platform, runnable=true, export_filter="all_resources",
      export_path="build/<target>/<stem>.<ext>"). Si el cfg ya existe AÑADE sin
      pisar presets ajenos; si el nuestro ya está, lo actualiza en su mismo N.
      Salida: JSON {ok, cfg, preset, index, export_path, updated}.

  <proj> run --preset "<name>" [--debug] [--out DIR] [--timeout 600]
      Ejecuta `godot --headless --path <proj> --export-release "<name>" <path>`
      (o --export-debug con --debug) y reporta el resultado REAL: exit de godot
      + tail de stderr. exit!=0 → {ok:false, exit, tail} y, si el error es
      plantillas de exportación faltantes, error_code="no_templates" con hint.
      NUNCA inventa éxito: si ok, verifica que el artefacto exista y reporta
      su tamaño en bytes.

godot se resuelve como el resto de argos: $ARGOS_GODOT, si no ~/.local/bin/godot.
Salida JSON por stdout; exit 0 si ok:true, 1 si ok:false, 2 si args inválidos.

Refs: skills/argos/references/bsk-godot/ag-godot-export (gotchas) y
https://docs.godotengine.org/en/stable/tutorials/export/command_line_tutorial.html
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from argos_editor import default_godot_executable  # noqa: E402

GODOT = os.environ.get("ARGOS_GODOT", default_godot_executable())

CFG_NAME = "export_presets.cfg"
TAIL_CHARS = 2000
NO_TEMPLATES_HINT = (
    "corre Godot una vez con --export-release interactivo (editor > Manage Export "
    "Templates) o instala templates 4.8 en "
    "~/.local/share/godot/export_templates/4.8.stable"
)

# Mínimos razonables por plataforma (Godot 4.8). Los nombres de preset son los
# que usa el editor por defecto; --export-release exige coincidencia EXACTA.
TARGETS = {
    "linux": {
        "name": "Linux",
        "platform": "Linux",
        "ext": ".x86_64",
        # embed_pck=true → un solo ejecutable con los datos dentro (artefacto único).
        "options": ["binary_format/embed_pck=true"],
    },
    "web": {
        "name": "Web",
        "platform": "Web",
        "ext": ".html",
        # thread_support off (default desde 4.3): build single-threaded, corre en
        # cualquier host estático sin cabeceras COOP/COEP. Recomendado web simple.
        "options": ["variant/thread_support=false"],
    },
    "windows": {
        "name": "Windows Desktop",
        "platform": "Windows Desktop",
        "ext": ".exe",
        "options": ["binary_format/embed_pck=true"],
    },
}

SECTION_HEADER_RE = re.compile(r"^\[([^\[\]]+)\]\s*$")
PRESET_RE = re.compile(r"^preset\.(\d+)$")
OPTIONS_RE = re.compile(r"^preset\.(\d+)\.options$")
# El output de godot depende del LOCALE (aquí sale en español: "No se encontró
# una plantilla de exportación"), así que clasificamos por invariantes: la ruta
# buscada siempre contiene "export_templates/" y el preset inválido siempre dice
# "Invalid export preset name" (4.8, sin traducir).
NO_TEMPLATE_RES = (
    re.compile(r"export_templates/", re.IGNORECASE),
    re.compile(r"no export template", re.IGNORECASE),
    re.compile(r"cannot find (?:suitable )?export templates?", re.IGNORECASE),
    re.compile(r"plantillas? de exportaci[oó]n", re.IGNORECASE),
)
NO_PRESET_RE = re.compile(r"(?:no|invalid) export preset", re.IGNORECASE)


# --------------------------------------------------------------------------- #
# Utilidades de salida
# --------------------------------------------------------------------------- #

def out_json(data: dict, exit_code: int = 0) -> int:
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return exit_code


def fail(error: str, exit_code: int = 1, **extra) -> int:
    data = {"ok": False, "error": error}
    data.update(extra)
    return out_json(data, exit_code)


def _tail(text: str, limit: int = TAIL_CHARS) -> str:
    text = (text or "").strip()
    return text[-limit:]


# --------------------------------------------------------------------------- #
# Proyecto
# --------------------------------------------------------------------------- #

def project_root(proj: str) -> pathlib.Path:
    return pathlib.Path(proj).expanduser().resolve()


def project_name(root: pathlib.Path) -> str:
    """config/name de project.godot; fallback al nombre del directorio."""
    pg = root / "project.godot"
    if pg.is_file():
        for line in pg.read_text(encoding="utf-8", errors="replace").splitlines():
            m = re.match(r'^config/name\s*=\s*"(.*)"\s*$', line.strip())
            if m:
                return m.group(1)
    return root.name


def artifact_stem(name: str) -> str:
    s = re.sub(r"[^\w.\-]+", "_", name.strip())
    return s or "game"


# --------------------------------------------------------------------------- #
# Parseo simple de secciones (export_presets.cfg estilo INI de Godot)
# --------------------------------------------------------------------------- #

def split_sections(text: str) -> list:
    """[(header|None, [líneas])] en orden de aparición.

    header None = preámbulo (antes de la primera sección). Se preserva el texto
    de cada sección tal cual (solo se normaliza el separador entre secciones).
    """
    out: list = []
    header = None
    buf: list = []
    for line in text.splitlines():
        m = SECTION_HEADER_RE.match(line)
        if m:
            if header is not None or any(ln.strip() for ln in buf):
                out.append((header, buf))
            header, buf = m.group(1), []
        else:
            buf.append(line)
    if header is not None or any(ln.strip() for ln in buf):
        out.append((header, buf))
    return out


def join_sections(sections: list) -> str:
    chunks = []
    for header, lines in sections:
        chunk = ([f"[{header}]"] if header else []) + list(lines)
        body = "\n".join(chunk).rstrip()
        if body:
            chunks.append(body)
    text = "\n\n".join(chunks)
    return text + "\n" if text else ""


def section_field(lines: list, key: str):
    """Valor (sin comillas) de `key` dentro de una sección, o None."""
    rx = re.compile(r"^%s\s*=\s*(.*)$" % re.escape(key))
    for line in lines:
        m = rx.match(line.strip())
        if m:
            val = m.group(1).strip()
            if len(val) >= 2 and val.startswith('"') and val.endswith('"'):
                return val[1:-1]
            return val
    return None


def scan_presets(sections: list) -> list:
    """[{index, name, platform, pos}] por cada [preset.N] (pos = índice en sections)."""
    presets = []
    for i, (header, lines) in enumerate(sections):
        m = PRESET_RE.match(header or "")
        if m:
            presets.append({
                "index": int(m.group(1)),
                "name": section_field(lines, "name") or "",
                "platform": section_field(lines, "platform") or "",
                "pos": i,
            })
    return presets


def options_pos(sections: list, index: int):
    for i, (header, _) in enumerate(sections):
        m = OPTIONS_RE.match(header or "")
        if m and int(m.group(1)) == index:
            return i
    return None


# --------------------------------------------------------------------------- #
# Generación / merge de presets
# --------------------------------------------------------------------------- #

def preset_fields(index: int, target_key: str, stem: str) -> list:
    t = TARGETS[target_key]
    export_path = f"build/{target_key}/{stem}{t['ext']}"
    return [
        "",
        f'name="{t["name"]}"',
        f'platform="{t["platform"]}"',
        "runnable=true",
        "advanced_options=false",
        "dedicated_server=false",
        'custom_features=""',
        'export_filter="all_resources"',
        f'export_path="{export_path}"',
        'include_filter=""',
        'exclude_filter=""',
    ]


def options_fields(target_key: str) -> list:
    return ["", *TARGETS[target_key]["options"]]


def merge_preset(text: str, target_key: str, stem: str):
    """Añade (o actualiza) el preset de `target_key` sin tocar los ajenos.

    Devuelve (nuevo_texto, index, updated). El preset nuestro se identifica por
    name==TARGETS[target]["name"]: si ya está, se reescribe en su mismo N.
    """
    t = TARGETS[target_key]
    sections = split_sections(text)
    presets = scan_presets(sections)
    used = {p["index"] for p in presets}
    ours = next((p for p in presets if p["name"] == t["name"]), None)

    if ours is not None:
        n = ours["index"]
        sections[ours["pos"]] = (f"preset.{n}", preset_fields(n, target_key, stem))
        opts = options_fields(target_key)
        pos = options_pos(sections, n)
        if pos is None:
            sections.insert(ours["pos"] + 1, (f"preset.{n}.options", opts))
        else:
            sections[pos] = (f"preset.{n}.options", opts)
        return join_sections(sections), n, True

    n = max(used) + 1 if used else 0
    while n in used:
        n += 1
    sections.append((f"preset.{n}", preset_fields(n, target_key, stem)))
    sections.append((f"preset.{n}.options", options_fields(target_key)))
    return join_sections(sections), n, False


def cmd_preset(args) -> int:
    root = project_root(args.proj)
    if not (root / "project.godot").is_file():
        return fail("no_project", hint=f"no hay project.godot en {root}")
    stem = artifact_stem(project_name(root))
    cfg_path = root / CFG_NAME
    text = cfg_path.read_text(encoding="utf-8", errors="replace") if cfg_path.is_file() else ""
    new_text, index, updated = merge_preset(text, args.target, stem)
    cfg_path.write_text(new_text, encoding="utf-8")
    t = TARGETS[args.target]
    return out_json({
        "ok": True,
        "cfg": str(cfg_path),
        "preset": t["name"],
        "index": index,
        "export_path": f"build/{args.target}/{stem}{t['ext']}",
        "updated": updated,
    })


# --------------------------------------------------------------------------- #
# Run headless honesto
# --------------------------------------------------------------------------- #

def classify_failure(text: str):
    """(error_code, hint) a partir del stderr/stdout de godot."""
    if any(rx.search(text) for rx in NO_TEMPLATE_RES):
        return "no_templates", NO_TEMPLATES_HINT
    if NO_PRESET_RE.search(text):
        return "no_preset", (
            "el nombre debe coincidir EXACTO con name= del [preset.N] "
            "(mayúsculas y espacios incluidos)"
        )
    return None, None


def sibling_artifacts(out_file: pathlib.Path) -> list:
    """Acompañantes del mismo stem (web: .js/.wasm/.pck) para el reporte."""
    sibs = []
    for p in sorted(out_file.parent.glob(out_file.stem + ".*")):
        if p.is_file() and p != out_file:
            sibs.append({"name": p.name, "size_bytes": p.stat().st_size})
    return sibs


def find_preset_in_cfg(root: pathlib.Path, name: str):
    """(cfg_existe, export_path, [nombres de preset])."""
    cfg_path = root / CFG_NAME
    if not cfg_path.is_file():
        return False, None, []
    sections = split_sections(cfg_path.read_text(encoding="utf-8", errors="replace"))
    presets = scan_presets(sections)
    match = next((p for p in presets if p["name"] == name), None)
    export_path = section_field(sections[match["pos"]][1], "export_path") if match else None
    return True, export_path, [p["name"] for p in presets]


def cmd_run(args) -> int:
    root = project_root(args.proj)
    if not (root / "project.godot").is_file():
        return fail("no_project", hint=f"no hay project.godot en {root}")
    cfg_exists, export_path, names = find_preset_in_cfg(root, args.preset)
    if not cfg_exists:
        return fail("no_presets_cfg",
                    hint=f"corre antes: argos_export.py preset {root} --target <linux|web|windows>")
    if export_path is None:
        return fail("no_preset", available=names,
                    hint="el nombre debe coincidir EXACTO con name= del [preset.N]")

    if args.out:
        out_file = pathlib.Path(args.out).expanduser().resolve() / pathlib.Path(export_path).name
    else:
        out_file = root / export_path
    out_file.parent.mkdir(parents=True, exist_ok=True)

    mode = "--export-debug" if args.debug else "--export-release"
    cmd = [GODOT, "--headless", "--path", str(root), mode, args.preset, str(out_file)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=args.timeout)
    except subprocess.TimeoutExpired:
        return fail("timeout", timeout=args.timeout, cmd=cmd,
                    tail=_tail(f"(timeout {args.timeout}s, proceso matado)"))
    except FileNotFoundError:
        return fail("godot_not_found", hint=f"no existe el binario {GODOT!r} (usa $ARGOS_GODOT)")

    stderr_tail = _tail(proc.stderr) or _tail(proc.stdout)
    if proc.returncode != 0:
        error_code, hint = classify_failure((proc.stderr or "") + (proc.stdout or ""))
        return out_json({
            "ok": False,
            "exit": proc.returncode,
            "error_code": error_code or "godot_failed",
            "hint": hint,
            "cmd": cmd,
            "tail": stderr_tail,
        }, 1)

    if not out_file.is_file():
        return out_json({
            "ok": False,
            "exit": proc.returncode,
            "error_code": "artifact_missing",
            "cmd": cmd,
            "path": str(out_file),
            "tail": stderr_tail,
        }, 1)

    data = {
        "ok": True,
        "preset": args.preset,
        "mode": mode.lstrip("-"),
        "exit": proc.returncode,
        "path": str(out_file),
        "size_bytes": out_file.stat().st_size,
        "cmd": cmd,
    }
    siblings = sibling_artifacts(out_file)
    if siblings:
        data["siblings"] = siblings
    return out_json(data, 0)


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="argos_export.py",
        description="export_presets.cfg por target + export headless honesto (JSON).")
    ap.add_argument("proj", help="directorio del proyecto (con project.godot)")
    sub = ap.add_subparsers(dest="command", required=True)

    p1 = sub.add_parser("preset", help="genera/actualiza export_presets.cfg")
    p1.add_argument("--target", required=True, choices=sorted(TARGETS),
                    help="linux | web | windows")

    p2 = sub.add_parser("run", help="corre godot --headless --export-release|debug")
    p2.add_argument("--preset", required=True, help='nombre EXACTO, p.ej. "Linux"')
    p2.add_argument("--debug", action="store_true", help="usa --export-debug")
    p2.add_argument("--out", default=None, help="dir de salida alternativo (default: el del preset)")
    p2.add_argument("--timeout", type=int, default=600, help="timeout en segundos (default 600)")

    args = ap.parse_args(argv)
    if args.command == "preset":
        return cmd_preset(args)
    return cmd_run(args)


if __name__ == "__main__":
    sys.exit(main())
