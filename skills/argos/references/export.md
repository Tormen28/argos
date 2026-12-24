# Export headless con argos_export.py (Godot 4.8)

Cómo declarar presets por target, exportar por CLI y verificar el resultado sin
editores. Tool: `tools/argos_export.py` (JSON en stdout; exit 0 = ok, 1 = fallo,
2 = args inválidos). Tests: `tools/test_export.py`.

## Presets por target

```bash
python3 tools/argos_export.py <proyecto> preset --target linux|web|windows
# → {"ok", "cfg", "preset", "index", "export_path", "updated"}
```

| target  | name             | platform          | export_path                   | options mínimas                |
|---------|------------------|-------------------|-------------------------------|--------------------------------|
| linux   | `Linux`          | `Linux`           | `build/linux/<stem>.x86_64`   | `binary_format/embed_pck=true` |
| web     | `Web`            | `Web`             | `build/web/<stem>.html`       | `variant/thread_support=false` |
| windows | `Windows Desktop`| `Windows Desktop` | `build/windows/<stem>.exe`    | `binary_format/embed_pck=true` |

- `<stem>` = `config/name` de `project.godot` saneado (espacios → `_`).
- Los tres llevan `runnable=true` y `export_filter="all_resources"`.
- Si `export_presets.cfg` ya existe: AÑADE `[preset.N]` (N = max+1) sin tocar
  secciones ajenas; si ya hay un preset con ese `name`, lo ACTUALIZA en su
  mismo N (`"updated": true`). Identidad = `name`.
- `embed_pck=true` → ejecutable único con los datos dentro (QA de un solo
  artefacto). Web siempre es multi-archivo: `.html` + `.js` + `.wasm` + `.pck`.

## Export headless

```bash
python3 tools/argos_export.py <proyecto> run --preset "Linux" [--debug] [--out DIR] [--timeout 600]
# equivale a:
godot --headless --path <proyecto> --export-release "Linux" build/linux/<stem>.x86_64
# --debug → --export-debug; --out DIR redirige el artefacto.
```

- El nombre es EXACTO (mayúsculas y espacios): `"Linux"` sí, `"linux"` no.

## Plantillas de exportación (4.8)

Viven en `~/.local/share/godot/export_templates/4.8.stable/` (p.ej.
`linux_release.x86_64`, `linux_debug.x86_64`, `web_release.zip`). Instálalas
desde el editor (*Manage Export Templates*) o con el `.tpz` offline; la
versión debe coincidir EXACTO con el editor. Ojo: el chequeo pide debug Y
release aunque exportes `--export-release` — una instalación parcial falla.

Sin templates el export falla de verdad y el tool lo dice sin adornos:

```json
{"ok": false, "exit": 1, "error_code": "no_templates",
 "hint": "... instala templates 4.8 en ~/.local/share/godot/export_templates/4.8.stable",
 "tail": "ERROR: Cannot export project with preset \"Linux\" ..."}
```

Estado al redactar (2026-12-24): esta máquina NO tiene templates instalados,
`run` devuelve `no_templates`. Es el estado real, no un bug del tool.

## Gotchas

- **Locale.** Los errores de godot llegan traducidos (aquí: "No se encontró una
  plantilla de exportación"). Clasifica por invariantes — ruta con
  `export_templates/`, "Invalid export preset name" — o por exit code, nunca
  por el texto exacto del mensaje.
- **Exit code ≠ suficiente.** Godot devuelve non-zero si el export falla, pero
  el tool además verifica que el artefacto exista (`artifact_missing`): un
  exit 0 sin binario también es fallo.
- **Archivos no-recurso** (`.json`, `.txt`) NO se empaquetan solos con
  `export_filter="all_resources"`: añádelos con `include_filter="*.json"`.
- **`.gdignore`.** Los directorios que lo contienen quedan fuera del PCK.
- **build/ es output.** Agrega `build/` al `.gitignore`; nunca commitees binarios.
- **Web + threads.** `variant/thread_support=false` (default desde 4.3) corre
  en cualquier host estático; con threads ON necesitas COOP/COEP
  (`Cross-Origin-Opener-Policy: same-origin`,
  `Cross-Origin-Embedder-Policy: require-corp`) y servir por HTTP(S), nunca
  abrir como `file://`.
- **`res://` es read-only en exports.** Escribe en `user://`.
- **Export ≠ editor.** Smoke-testea el build exportado (`--quit-after N`)
  antes de publicar; el PCK no incluye lo que el editor "ve" en disco.

## QA honesto

- `"ok": true` → `{path, size_bytes}` verificados en disco; en web se reportan
  además los `siblings` (.js/.wasm/.pck).
- `"ok": false` → dos formas: fallos tempranos (clave `error`:
  `no_project`, `no_presets_cfg`, `no_preset` con `available`) y fallos de la
  fase godot (claves `exit` real + `tail` de stderr + `error_code`:
  `no_templates`, `no_preset`, `godot_failed`, `artifact_missing`, `timeout`).
- Nunca trates un JSON sin `"ok": true` como éxito, ni reportes tamaño sin
  archivo existente.

## Tests

```bash
cd ~/Proyectos/argos && python3 -m unittest tools.test_export -v   # 12 tests
```

Cubre: generación desde cero, preservación de presets ajenos, no-duplicados,
parseo de secciones, target inválido (exit 2) y el contrato real de `run` con
godot (con o sin templates: falla honesto o artefacto con tamaño).

## Referencias

- Export templates: https://docs.godotengine.org/en/stable/tutorials/export/export_templates.html
- Export por CLI: https://docs.godotengine.org/en/stable/tutorials/export/command_line_tutorial.html
- Export web: https://docs.godotengine.org/en/stable/tutorials/export/exporting_for_web.html
- Local (gotchas 4.x): `skills/argos/references/bsk-godot/ag-godot-export/` y su
  `references/presets-and-cli.md`.
