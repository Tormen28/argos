---
name: godot-editor-plugins
description: "Use when building Godot editor plugins (undo, WS, GUT)."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [windows, linux, macos]
metadata:
  hermes:
    tags: [godot, editor-plugin, gdscript, undo, websocket, gut, testing]
    category: software-development
    related_skills: [godot-argos, gp-godot-testing]
motor: godot
version_motor: 4.7
fuente: propia
probado: no-probado
licencia: MIT
---

# Godot 4 editor plugins — mecánica fina

Reglas verificadas contra la fuente de Godot 4.7.2 y con pruebas en vivo al endurecer el portal ARGOS (plugin de editor ↔ bridge WebSocket). Aplican a CUALQUIER plugin de editor con undo/redo programático y servidor WS embebido. Operación del portal ya instalado en este host: skill `godot-argos`.

## Undo/redo programático (`EditorUndoRedoManager`)

- **Un borrado deshacible se registra con `add_undo_reference(n)`**, NO `add_do_reference`. Con `do_reference` el objeto VIVO se libera al descartarse la rama de redo (`discard_redo`→`delete_reference`→`memdelete`) y el nodo restaurado desaparece con la siguiente acción — bug sutil que solo emerge en `delete→undo→acción nueva`. Es el idioma canónico del propio editor (`SceneTreeDock::_delete_nodes`).
- **No expone `undo()`/`redo()`:** la historia se obtiene por escena con `get_history_undo_redo(get_object_history_id(raíz de escena))`; la historia global es solo para recursos.
- **Rollback manual de ops agrupadas (buffers propios):** replica el ORDEN DIRECTO del engine — `undo()` ejecuta `undo_ops` front→next. El orden inverso reaplica `set_owner` sobre un nodo ya detached → `ERROR: Invalid owner` + owner perdido.
- **Agrupar N mutaciones en 1 undo:** `create_action("ARGOS: <nombre>", custom_context=raíz)` + grabar las ops y hacer commit UNA vez al final del batch; si el buffer propio ya aplicó los cambios, `commit_action(false)` (evita doble aplicación). Dato real del editor: `set_owner` exige que el owner sea ancestro EN el árbol.
- **`ERROR: get_path_to ... (not inside tree)` durante el undo/redo de un batch MIXTO (create+set_prop) es cosmético** (callbacks del debugger del editor; sin frames del plugin) — no reorganices `undo_ops` para silenciarlo (riesgo > beneficio).

## Bridge WebSocket embebido (editor-como-servidor)

- **`inbound_buffer_size` por defecto = 64 KiB:** sin subirlo, cualquier guard de payload grande (p. ej. 8 MiB) es código muerto — súbelo al tamaño del guard + margen.
- **Auth-first + timeout de handshake:** verifica el token ANTES de aceptar/buffear payloads grandes, y cierra peers que no completen el handshake WS en N s — conexiones TCP crudas sin handshake (slowloris) llenan el tope de peers sin timeout. Complementos: tope de peers (p. ej. 16) y cierre inmediato de `bad_json` no-autenticado.
- **Keepalive anti low-processor:** el editor duerme `_process` al perder foco (`OS.low_processor_usage_mode`) — ponerlo en `false` mientras vive el plugin, o el WS queda mudo.
- **El token rota por sesión de editor:** los clientes lo releen del disco por operación, nunca lo cachean.
- Un error GDScript en un handler deja al cliente en timeout sin respuesta → mirar el log del plugin (p. ej. `<proj>/.argos/editor.log`) antes de teorizar.

## Testing de un plugin de editor

- **GUT headless (entorno verificado):** clonar el tag (`git clone --depth 1 --branch v9.7.1 https://github.com/bitwes/Gut`), copiar `addons/gut/` al proyecto y habilitarlo en `project.godot`; correr `godot --headless --path <proj> -s res://addons/gut/gut_cmdln.gd -gdir=res://tests/gd -gexit` (exit 0/1).
- **Qué se puede testear headless:** lógica pura y guards estáticos (marcarlos `static` para poder testearlos). Lo que depende de `EditorInterface`/`EditorUndoRedoManager` NO va a GUT — eso va a un harness de integración (python que arranca el editor headless, opera por el bridge y verifica el estado real), p. ej. sondas de ciclo `delete→undo→redo→undo→acción`.
- **Runner anti falso-verde:** el wrapper de la suite debe fallar si `--import` sale ≠0 y si `Tests == 0` (una suite desaparecida no es un verde).
- **Refactor seguro:** extraer a módulo aparte SOLO funciones puras, con equivalencia 1:1 validada por sonda diferencial (viejo vs nuevo ejecutados verbatim sobre los mismos casos). Sin equivalencia probada, no se mueve nada.
- **Batería de cierre tras CUALQUIER cambio:** suite GUT + suites de protocolo + selftest de integración + `--check-only` de los `.gd` + **detener el editor** (`tasklist | grep -i godot` = 0 — los agentes lo dejan vivo sistemáticamente).

## GDScript quirks (4.7)

- `var x := null` es error de compilación (tipo explícito); `Object.set()` devuelve void; `plugin.cfg` → `script=` es relativo a la carpeta del addon.
- Headless NO renderiza (capturas requieren ventana); preferir `get_tree().process_frame` sobre `frame_post_draw`; `_init()+quit()` puede colgar — usar `_initialize()` + `--quit-after` en scripts sueltos.

## Referencias

- Análisis completo del undo (fuente Godot + evidencia): `fleet-workspace/godot-plugin/docs/B3.1-undo-semantica.md` (documento del workspace fleet del host Windows, no incluido en este repo; las reglas vigentes son las de esta skill).
- Operación del portal de este host (comandos, recetas, ciclo de vida del editor): skill `godot-argos` (user-owned — si el mantenimiento automático se desea: `hermes curator adopt godot-argos`).
