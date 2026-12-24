# ROADMAP ARGOS — ruta completa de mejoras (v1.2.0 → v1.3.0)

Fecha: 2026-12-24 · Motor: Godot 4.8.stable (Linux, `~/.local/bin/godot`) · Estado global: **plugin revivido, migrado y con kit de iluminación funcionando**.

Leyenda: ✅ hecho y verificado · 🔧 en curso · ⏳ pendiente · ❌ fuera de alcance (decidido)

---

## Fase 0 — Revivir el plugin en Linux + Godot 4.8 ✅

| Mejora | Evidencia |
|---|---|
| Repositorio restaurado como fuente única (`~/Proyectos/argos`, clon `Tormen28/argos`) | respaldo == repo (solo faltaban `tests/`) |
| `char(0)` era error de PARSE en 4.8 → `argos_codec.gd` no compilaba → "Nonexistent function" en todo | check-only limpio; `commit bae5558` |
| `scene.open` honesto (`not_found` si el archivo no existe) | antes respondía ok sin abrir nada |
| Selftest: paso nuevo `scene_open` (proyectos nuevos sin escena) | **14/14 PASS** |
| Selftest de protocolo MCP | **PASS** (33 tools) |
| Default Godot Linux-aware en `argos_editor.py` (y luego `argos_gut.py`/`argos_record.py`) | suite 182/182 |

## Fase 1 — Kit de iluminación/sombras ✅ (`commit 41246ab`)

| Mejora | Evidencia |
|---|---|
| `tools/argos_lighting.py`: presets `day/sunset/interior/night` + escena lookdev (3 esferas guía) por builder GDScript | `env_day.tres` 657 B, `lookdev.tscn` 3.1 KB, codes 0 |
| Hallazgos 4.8: `directional_shadow_bias/normal/blur` removidos (van en base), `sun_energy` removido (`energy_multiplier`), **sRGB→linear** (cielos lavados) | verificado contra el ClassDB real de 4.8-stable |
| Fix de cache: `capture.scene`/`instantiate` con `CACHE_MODE_REPLACE` (el PNG no cambiaba jamás tras reescribir el archivo) | md5 distinto tras el fix |
| Loop de QA visual con capturas + revisión con visión | 6 rondas → **APROBADO** (`lookdev_day_v9.png`) |

## Fase 2 — Suite y robustez (auditoría SA-2) ✅

| Mejora | Evidencia |
|---|---|
| 4 tests rojos arreglados (FakeCall sin escena + default godot stale) | `python -m unittest discover` → **182/182 OK** |
| Defaults Windows 4.7.2 en `argos_gut.py`/`argos_record.py` → Linux-aware | GODOT resuelve `~/.local/bin/godot` |
| Auditoría completa de compatibilidad 4.8 contra el dump de API real | **0 bloqueantes** (EditorInterface, undo, TCPServer/WS, SubViewport, anims OK) |

## Fase 3 — Conocimiento de gamedev-craft integrado ✅

| Mejora | Evidencia |
|---|---|
| `skills/argos/references/gameqa.md`: etiquetas de evidencia (Observed/Traced), tiers Blocker→Polish, 15 preguntas de playtest respondibles con captura, números de jump feel (0.36 s apex, coyote 0.1 s, buffer 0.13 s), telegraphs (0.45 s/0.9 s), hit-stop, bloom ~0.88, scoping de demo (1 verbo + 1 consecuencia), brief de director de 8 campos | adaptado con permiso (MIT © Nemanja Dragun, commit 7a85bc1) |
| Decisión: las skills gamedev-craft-* NO se instalan en paralelo (un solo canon de QA: ARGOS) | riesgo de divergencia documentado |

## Fase 4 — Demo "juego de verdad" ✅

| Mejora | Evidencia |
|---|---|
| Scripts del jugador con feel calibrado (apex 0.36 s, coyote 0.1 s, buffer 0.13 s, cámara exponencial), orbes con color de objetivo reservado, HUD con contorno | `argos_check` 3/3 sin errores |
| Escena `game.tscn` por builder GDScript (nunca a mano) | 9.4 KB, pack+save code 0 |
| QA visual iterado (regla: 1 shot → 1 fix) | ronda 1 CAMBIAR (HUD invisible, orbes pálidos, encuadre) → ronda 2 **APROBADO** (`game_v2.png`) |
| Juego corriendo de verdad | `argos_run_play` → `playing: true` → `argos_runtime_capture` → **APROBADO** (`rt_v1.png`: HUD live, 5 orbes, encuadre completo) |

## Fase 5 — Registro en Hermes ✅ (parcial: queda el catálogo)

| Mejora | Evidencia |
|---|---|
| MCP `argos` registrado y **conectado**: 33 tools `mcp__argos__*` | `manage_connections install` → state `connected`, allowlist `~/Proyectos/argos-demo` |
| Skill `argos` visible en el directorio personal (con `references/gameqa.md`) | `~/.hermes/skills/argos/` |
| Instalación por catálogo/Git (`hermes plugins install`) | ⏳ requiere push del repo (GitHub privado; con OK de Gustavo) |

## Ciclo 2 (auditoría profunda + packs, 24-dic noche) ✅

- **Auditoría de 3 vías** (código/web/brechas): 4 bugs de veracidad (B1 respuestas >64 KiB descartadas, B2 round-trip vectores, B3/B4 play y save que mentían) + 6 fragilidades — TODOS arreglados con sonda 4.8 y tests (`0bfc128`).
- **Tanda 3 en vivo**: `runtime.errors` (Logger + ring 200, file:line) y `runtime.input` (polled/eventos/mouse, wire `action_name`) — **25/25 live OK** contra el juego corriendo, probe end-to-end incluido (`e9b4f33`).
- **9 packs** (juice, vfx, ui, level, save, shaders, ai, export, tests): CLI + tests + referencia cada uno, validados en scratch; firma visual windowed: vfx **APROBADO**, ui **APROBADO**, shaders compilan en GPU real (dissolve/hit_flash/rim visibles; nota: outline poco legible sobre fondo oscuro en el demo) (`bf19874`, `e9b4f33`).
- **Biblioteca BSK**: 39 skills dentro del plugin (656 archivos, licencias incluidas, importador reproducible) (`0bfc128`).

## Fase 6 — Release v1.3.0 ✅ (push pendiente de OK)

- [x] Bump a 1.3.0 en `plugin.cfg`, `plugin.json`, `argos_plugin.gd`, `argos_runtime.gd`, `serverInfo` del MCP + changelog en README (35 tools, Godot 4.8).
- [x] Suite **399/399 OK**; selftest CLI 14/14; runtime ahora CON tests (antes estaba en la deuda).
- [ ] Push a GitHub + tag **v1.3.0** — espera el OK de Gustavo.
- [ ] Cobertura aceptada pendiente: captures e2e en CI, `--all` de argos_check incluye `addons/`.

## Fuera de alcance (decidido) ❌

- Unity (aparcado) · cambios de schema del protocolo ARGOS · soporte de vídeo/GIF en capturas · gamedev-craft-* instaladas como skills paralelas · pg_net/Prisma no aplican aquí.

---

**Cómo seguir:** cada tarea nueva se briefa con los 8 campos del director (objetivo del jugador, cambios permitidos, restricciones, input, test de aceptación, condición de parada, dependencia, dueño) y se cierra con evidencia: captura PNG, salida de test, o `argos_check` — nunca self-report.
