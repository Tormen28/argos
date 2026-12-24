# PROPUESTA ARGOS — Revisión completa + qué agregar (ciclo 2) · 24-dic-2026

Base auditada: `~/Proyectos/argos` @ `b5bd329` (Linux, Godot 4.8.stable). 3 auditorías paralelas (código, web, brechas), evidencia citada y verificada con el motor real. Este documento es local (docs/ está fuera del repo por decisión previa).

---

## 1 · REVISIÓN COMPLETA — veredicto

**El núcleo está sano** (token CSPRNG por sesión sin fugas en logs, bind localhost, quit limpio, multi-peer verificado, retry con presupuesto de 60 s, history con redacción y escritura atómica, suite 182/182). Pero la auditoría profunda encontró **4 bugs que mienten al agente** — el tipo de fallo que más daño hace porque el loop "escribir → verificar" deja de ser confiable:

| # | Bug (verificado con el motor) | Dónde | Se manifiesta como |
|---|---|---|---|
| **B1** | Respuestas >64 KiB se **descartan en silencio** (solo se setea `inbound_buffer_size`; `send_text` ignora su error ERR_OUT_OF_MEMORY) | `argos_plugin.gd:99,1085` | `scene.get_tree` en una escena real (~650+ nodos) → el cliente cuelga 25 s ×4 y el diagnóstico dice "editor reimportando" — **mentira: el editor está sano**. Fix: 1 línea (`outbound_buffer_size`) |
| **B2** | Round-trip `get_prop`→`set_prop` **roto**: `@vec2i:` corrompe el valor y `Vector3` queda en no-op, **reportando éxito** | `argos_codec.gd:16-48`, `argos_plugin.gd:404-425` | El agente "mueve" una luz/cámara 3D y no pasa nada (o el valor queda en (2,2)). La SKILL recomienda exactamente ese camino |
| **B3** | `run.play_main` responde `playing:true` **aunque no pueda arrancar** (p. ej. proyecto sin main_scene) | `argos_plugin.gd:281-283` | El loop de QA cree que el juego corre; las capturas runtime fallan después sin pista |
| **B4** | `scene.save`/`scene.reload` reportan éxito **sin hacer nada** (escena sin ruta: 0 archivos creados, 0 errores); en windowed puede abrir el diálogo modal y **congelar el editor** | `argos_plugin.gd:237-244` | Contradice "propiedades veraces" (la promesa del plugin, línea 3 del propio addon) |

**Fragilidades (casos borde):** F1 `find_node` acepta rutas absolutas y `..` → escapa del sandbox de la escena editada (`argos_codec.gd:69-72`) · F2 `argos_record` muere si Godot solo está en PATH (`argos_record.py:446`) · F3 JSON-RPC malformado con `id` no recibe respuesta nunca (`argos_mcp.py:1241`) · F4 `editor.pid` reciclado → `stop` puede **matar a un inocente** (`argos_editor.py:136-198`) · F5 launch reporta `started:true` aunque el ping nunca llegó (`argos_editor.py:169-180`) · F6 el runtime del juego no tiene NINGUNO de los hardenings del editor (sin tope de peers, sin gate de tamaño) (`argos_runtime.gd:52-79`).

**Deuda citada:** timeout de record asume tiempo real con `--fixed-fps` offline (`argos_record.py:468`), port corrupto → ValueError feo (`argos_mcp.py:545`), `anim.play` + `scene.save` puede persistir poses intermedias sin warning (`argos_plugin.gd:832`).

**Cobertura:** los caminos sin test están citados uno a uno (stdio loop, `_call_rt`, `main` de record, `scene.save` sin ruta, paths absolutos en `find_node`, respuestas grandes). O1 (observación): en proyectos **recién clonados** el arranque headless frío no activó el plugin 2 veces de 4 — a vigilar.

**Zonas bien hechas** (verificado, se dejan tal cual): token/hardening del editor, `editor.quit`, multi-peer, retry/backoff, history, caps espejados cliente-side, rate-limit.

---

## 2 · INTERNET — qué está haciendo el ecosistema (URLs verificadas hoy)

| Proyecto | Qué tiene que ARGOS no | Lectura para nosotros |
|---|---|---|
| [Coding-Solo/godot-mcp](https://github.com/Coding-Solo/godot-mcp) (7.316★) | errores/consola del juego en vivo | el estándar actual del género |
| [IvanMurzak/Godot-MCP](https://github.com/IvanMurzak/Godot-MCP) (461★) | edición undoable — y su [issue #160](https://github.com/IvanMurzak/Godot-MCP/issues/160) **pide** capturar errores de runtime | confirma el hueco #1 está abierto incluso arriba |
| [NPGameDev/godot-mcp-toolkit](https://github.com/NPGameDev/godot-mcp-toolkit) (183★) | **API de extensión en GDScript** para que cada proyecto agregue sus tools | el precedente directo de nuestros capability packs |
| [aigengame/godot-agent (gda)](https://github.com/aigengame/godot-agent) (64★) | **inyección de input** (2 rutas disjuntas documentadas), árbol runtime, perf monitors, harness dev-only que se auto-quita en exports | el diseño a copiar para el WS runtime |
| [GodotPrompter](https://github.com/jame581/GodotPrompter) (1.080★) | **skills de dominio Godot para agentes** | valida el enfoque "conocimiento empaquetado" |
| [ThemeGen](https://github.com/Inspiaaa/ThemeGen) (273★) | themes por código | valida el patrón builder para UI |
| [GUT](https://github.com/bitwes/Gut) (2.824★) / [gdUnit4](https://github.com/godot-gdunit-labs/gdUnit4) (1.356★) | tests headless del proyecto | ARGOS ya tiene `argos_gut.py` — solo falta el esqueleto de scaffolding |

**Confirmadas con fuentes:** inyección de input (con la trampa `Input.action_press` **no genera InputEvents** — [godot#6135](https://github.com/godotengine/godot/issues/6135); `gda` documenta `--as-event`), streaming de errores en vivo (técnica para builds 4.5+), árbol remoto, export headless con presets, overlays de debug (**no se pueden togglear en runtime** — [proposal #2072](https://github.com/godotengine/godot-proposals/issues/2072)).

**Descartadas con razón:** VisualShader generado (mismatch documentado → builders escriben `.gdshader` texto) · C#/.NET (rompe "GDScript puro, cualquier editor") · cloud/telemetría (rompe local-first) · LimboAI/Beehave como dependencia dura (GDExtension atada a versión) · Blender dentro de ARGOS (referenciar addons, no bundlear) · "387 tools" genéricas (hybridindie tuvo que **gating por defecto** por riesgo) · "City pot" **no existe** (verificado; no citarlo nunca).

---

## 3 · BRECHAS — los capability packs ("que no haga falta saber Godot")

Patrón a seguir = `argos_lighting.py`: **comando + presets calibrados + builder GDScript (nunca .tres a mano) + referencia con los porqués + QA por captura**. Llegan como CLI + skill (NO como tools MCP nuevas — el MCP queda genérico, sin growth de schema).

| Prioridad | Pack | Comando propuesto | Qué conocimiento encapsula | QA |
|---|---|---|---|---|
| **Alta** | `argos_juice` | `add --fx hit\|pickup\|land\|shake --node X` | Tween API 4.x (set_trans/ease, parallel, loops) + hit-stop 0.04-0.12 s ya canonizado en gameqa | secuencia a paso fijo + visión |
| **Alta** | `argos_vfx` | `emit --preset impact\|fire\|smoke\|pickup --parent X` | ParticleProcessMaterial (~30 props opacas), explosiveness=1+one_shot, subemitters | captura A/B sobre fondo night |
| **Alta** | `argos_ui` | `hud --preset minimal\|hearts\|score` · `menu --preset title` | anchors/containers/Theme/focus/stretch | capture_editor_2d + rt-capture |
| **Media-Alta** | `argos_level` | `blockout --preset arena\|platforms\|corridor` | espaciado derivado de los números de salto (apex 0.36 s) | captura + play-test real |
| **Media-Alta** | `argos_save` | `install --mode slots\|autosave\|settings` | `user://`, ConfigFile cifrado de fábrica, autoload | **QA 100% automatizable**: probe escribe→lee→assert headless |
| Escalón 2 | `argos_shaders` · `argos_ai` · `argos_export` · `argos_tests` | — | hit_flash/outline/dissolve/rim · FSM con telegraphs 0.45/0.9 s · export_presets + headless · scaffolding GUT | A/B + pasos fijos |

**Regla transversal:** cada pack se **re-verifica contra el ClassDB de 4.8** y se calibra con capturas — la lección del lighting (3 renames de API en un solo archivo; todo el conocimiento suelto que existe está anclado a 4.7 y sin loop de QA).

**No empaquetar (con razón):** multiplayer (latencia/desync inobservables por PNG), géneros-específicos (stats/quests = diseño del dueño, no knowledge), audio profundo (exige oído humano), terrain/streaming (depende de assets externos).

---

## 4 · PLAN PROPUESTO (tandas, para tu OK)

- **Tanda 1 — VERACIDAD (fixes, ~2 h):** B1 (1 línea) → B2 (codec traga `@vec2i:`/`@vec3:` o no los emite) → B3+B4 (verificar antes de responder) → F4 (check de nombre de proceso antes de matar) → F5 (exit code real) → tests para cada uno. *Razón: los packs valen 0 si el loop miente.*
- **Tanda 2 — PACKS Alta (~1 pack por subagente + mi verificación):** `argos_juice` + `argos_vfx` + `argos_ui`, cada uno con su referencia + QA aprobado por captura en argos-demo.
- **Tanda 3 — EVIDENCIA EN VIVO:** `runtime.errors` (streaming de `push_error`/consola con archivo:línea) + `runtime.input` (inyección con las 2 rutas de gda, dev-only, auto-off en exports) — el gap #1 del ecosistema.
- **Tanda 4 — Cierre de release:** `argos_level` + `argos_save` → luego shaders/ai/export/tests → bump v1.3.0 + push (con tu OK) + catálogo.

Todo con el estándar de siempre: `argos_check` + captura + visión para aprobar, nunca self-report.
