#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""argos_import_bsk.py — importa la biblioteca Godot de BSK Studio al plugin.

Snapshot reproducible de las skills Godot de BSK Studio dentro de ARGOS
(skills/argos/references/bsk-godot/): SKILL.md + references/*.md + LICENSE/NOTICE.
Asi el plugin trae "todo dentro" (filosofia de producto): un agente puede leer
el conocimiento sin instalar BSK Studio.

Reglas:
- Solo .md / LICENSE / NOTICE (los scripts/.gd/.py se quedan en BSK Studio).
- EXCLUYE reglas-maquina-estados (licencia desconocida) y godot-argos (es la
  skill de ESTE plugin, no se duplica).
- Genera INDEX.md con nombre, descripcion, licencia y probado (frontmatter).
- OJO: las skills estan ancladas a Godot 4.7; el INDEX lleva el aviso de
  reverificar contra 4.8 (leccion de argos_lighting: 3 renames de API).

Uso: python3 tools/argos_import_bsk.py [--src DIR] [--dest DIR] [--dry-run]
"""
import argparse
import json
import pathlib
import re
import shutil
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_SRC = pathlib.Path.home() / "Proyectos/BSK-studio/skills/godot"
DEFAULT_DEST = ROOT / "skills/argos/references/bsk-godot"
EXCLUDE = {"reglas-maquina-estados", "godot-argos"}

FRONT = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.S)
KEEP_NAMES = {"LICENSE", "NOTICE"}


def parse_front(text: str) -> dict:
    m = FRONT.match(text)
    if not m:
        return {}
    out = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, _, v = line.partition(":")
            out[k.strip().lower()] = v.strip().strip('"').strip("'")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Importa skills Godot de BSK Studio")
    ap.add_argument("--src", default=str(DEFAULT_SRC))
    ap.add_argument("--dest", default=str(DEFAULT_DEST))
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    src = pathlib.Path(a.src).expanduser()
    dest = pathlib.Path(a.dest)
    if not src.is_dir():
        print(json.dumps({"ok": False, "error": "no_src", "src": str(src)}))
        return 1

    skills = sorted(d for d in src.iterdir() if d.is_dir())
    rows, copied, skipped = [], 0, []
    for d in skills:
        name = d.name
        if name in EXCLUDE:
            skipped.append(name)
            continue
        sk = d / "SKILL.md"
        if not sk.exists():
            skipped.append(name + " (sin SKILL.md)")
            continue
        text = sk.read_text(encoding="utf-8", errors="replace")
        fm = parse_front(text)
        rows.append({
            "name": name,
            "description": fm.get("description", "").strip(),
            "licencia": fm.get("licencia") or fm.get("license") or "?",
            "probado": fm.get("probado", "?"),
            "motor": fm.get("version_motor", ""),
        })
        if a.dry_run:
            continue
        tdir = dest / name
        tdir.mkdir(parents=True, exist_ok=True)
        # SKILL.md + cualquier *.md dentro de la skill (references, etc.)
        for f in sorted(d.rglob("*")):
            if f.is_dir():
                continue
            if f.suffix.lower() == ".md" or f.name in KEEP_NAMES:
                rel = f.relative_to(d)
                out = tdir / rel
                out.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(f, out)
                copied += 1

    if not a.dry_run:
        dest.mkdir(parents=True, exist_ok=True)
        lines = [
            "# Biblioteca BSK Studio — snapshot para ARGOS",
            "",
            "> Importada con `tools/argos_import_bsk.py` (reproducible). Fuente: BSK Studio",
            "> `skills/godot/` (snapshot 2026-12-24). Solo .md + LICENSE/NOTICE; los",
            "> scripts/.gd viven en BSK Studio. Licencias por skill en su carpeta.",
            "> **Aviso:** contenidos anclados a Godot 4.7 — reverifica la API contra 4.8",
            "> antes de usarla (el kit de iluminación halló 3 renames de API en 4.8).",
            "> Excluidas: `reglas-maquina-estados` (licencia desconocida) y `godot-argos`",
            "> (es la skill de este plugin, vive en la raíz).",
            "",
            "| Skill | Qué es | Licencia | Probado |",
            "|---|---|---|---|",
        ]
        for r in rows:
            desc = r["description"].replace("|", "/").replace("\n", " ")
            lines.append(f"| `{r['name']}` | {desc} | {r['licencia']} | {r['probado']} |")
        lines.append("")
        (dest / "INDEX.md").write_text("\n".join(lines), encoding="utf-8")

    total_bytes = sum(f.stat().st_size for f in dest.rglob("*") if f.is_file()) if dest.exists() else 0
    print(json.dumps({
        "ok": True, "skills": len(rows), "files_copied": copied,
        "skipped": skipped, "dest": str(dest), "bytes": total_bytes,
        "dry_run": bool(a.dry_run),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
