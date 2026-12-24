---
name: godot-3d-asset-pipeline
description: Use when loading a GLB or glTF in Godot, or when load() returns null for a file sitting outside res://.
when_to_use: Any task that loads, inspects, previews, reduces or ships 3D assets (GLB/glTF, AI-generated meshes) into a Godot 4.x project — including files that live outside res://, huge meshes, and building an in-editor 3D viewer.
motor: godot
version_motor: 4.7
fuente: propia
probado: no-probado
licencia: MIT
---

# Godot 3D Asset Pipeline

Loading and judging 3D assets in Godot — including the case that breaks everything else: **the file is not inside the project**.

Trigger keywords: GLB, glTF, mesh, 3D asset, visor 3D, asset viewer, Meshy/Tripo/Hunyuan export, triangle count, bounding box, load model in Godot.

## The one rule that decides your whole approach

Godot's importer only exists inside `res://`. A `.glb` sitting in `Downloads/` — which is where every AI-generated 3D export lands — returns `null` from `load()` and `ResourceLoader`. It is not broken; you are asking the wrong API.

| Asset location | How to load |
|---|---|
| Inside the project (`res://…`) | `ResourceLoader.load_threaded_request(ruta, "PackedScene")` + `load_threaded_get_status` loop with `await get_tree().process_frame` |
| Anywhere on disk (`C:/…`) | `GLTFDocument.append_from_file(ruta_abs, state)` → `doc.generate_scene(state)` |

`GLTFDocument` reads any path the OS can open, including files your project never imported.

**Verified signatures (Godot 4.7):**
- `append_from_file(ruta, state) -> Error` — `OK`=0, `ERR_FILE_CANT_OPEN`=7 (file genuinely gone), 12 from `append_from_dir` misuse
- `append_from_buffer(bytes, ruta, state) -> Error` — **three** arguments; the second is the path, not the state
- `append_from_dir(dir, state) -> Error` — a *directory*, so passing a file returns 12

## Inspect without loading (for meshes of 100+ MB)

Never load a 220 MB mesh just to count triangles. The GLB container is a 12-byte header (`magic`, `version`, `length`) followed by chunks, each with an 8-byte prefix (`chunkLength`, `chunkType`). The first chunk is JSON and carries `accessors`, `meshes`, `materials`, `animations` — everything except the vertex data itself. Reading that one chunk yields triangles, vertices, material count, animation count and the bounding box **without touching the GPU**.

Two off-by-N traps, both of which produce a mangled JSON error rather than a wrong number:
- With a **12-byte** header the chunk payload starts at byte 20 *after* also consuming the 8-byte chunk prefix — a leftover `.slice(4)` mangles the JSON (`Expected 'true'... got 'cessors'` is a truncated `"accessors"`).
- If the chunk header length field is read at the wrong offset you get the **file** length instead of the **chunk** length, and every parse fails with a nonsense size.

Validate the count against an independent source when one exists (a `registry.json`, a prior report, a value the human already quoted) before trusting it.

## Probe the API before you use it

Do not guess method names and do not search the web for them. Write a throwaway `extends SceneTree` and ask the engine:

```gdscript
extends SceneTree
func _init() -> void:
	for c in ["get_aabb", "surface_get_aabb", "get_surface_aabb"]:
		print("%s existe=%s" % [c, ClassDB.class_has_method("ArrayMesh", c)])
	quit(0)
```

Run it with `Godot_v4.7.2-stable_win64_console.exe --headless --script res://dev/<probe>.gd`. This costs twenty seconds and replaces a chain of parse errors — including cases where **the method you remembered simply no longer exists in this version** (`ArrayMesh.surface_get_aabb(i)` is gone in 4.7; use `Mesh.get_aabb()`).

Delete the probe when done.

## GDScript landmines this pipeline keeps hitting

- **Never name a local after a builtin**: `var abs := …` turns `abs` into a `Callable` for the rest of the scope, so `mi_funcion(abs)` passes the function, not the value — and the error surfaces as *"Cannot pass a value of type Callable as String"*. Same trap for `pos`, `dir`, `min`, `max`, `range`.
- **`:=` over a Variant result breaks under warnings-as-errors**: `var b := transform * aabb` and `var t := aabb.merge(other)` fail to infer. Declare the destination: `var b: AABB = transform * aabb`.
- **Scope is per-function**: a token or path computed in the caller does not exist in the callee — pass it as a parameter.
- **`get_children()` is untyped**: `var stack: Array[Node] = get_children()` infers Variant. Use `var stack: Array[Node] = []` then `stack.assign(...)`.
- **`PackedScene` is not a `Node`**: instantiate before assigning to a `Node` variable.

## Smokes that actually prove the asset loads

A smoke test that aborts on `assert()` **never reaches `quit()`** and the process hangs until the tool timeout — a hang with steps, not a failure. Collect failures in `Array[String]`, print them with `printerr`, count the passes, and always end in `quit(0|1)`.

Cover **every load path** you ship, not one. A smoke exercising only `res://` leaves the `GLTFDocument` path completely unverified while reporting green — the gap that let a broken viewer ship as "working".

## Before you report the viewer as ready

Green headless tests mean the code runs, not that the human can see it. Launch the scene with a real window, confirm the process is alive (`tasklist`, `ps`), and hand over the literal command:

```
<godot> --path <proyecto> res://dev/<visor>/<escena>.tscn
```

Re-verify absolute paths at launch: the human reorganises their folders mid-task, and a catalog built from earlier assumptions silently points at nothing. If a path that worked earlier now reports "not found", look for the moved file before suspecting your code.

## Judging whether an asset is usable

Report the real numbers and let the numbers decide — triangles, vertices, material count, file size and bounding box in game units. A mesh with millions of triangles and a single material is a sculpt, not a shippable asset; say so plainly instead of implying it is nearly done. If reduction is the next step, flag it as pending rather than optimising unasked.

## Reducing a third-party asset instead of just loading it

When the asset is too heavy to ship, the job is not loading — it is shrinking a binary you cannot
re-export. That is a separate lane with its own traps: `gltfpack` flags that take a ratio not a count,
`-vpf` being mandatory or the bounding box explodes to 16 383 u, gltfpack leaving dead bufferViews
behind (2 680 tris still weighing 40 MB), `KHR_mesh_quantization` being *required* and unsupported by
Godot, and `min`/`max` on accessors having to survive or the engine reads a zero-sized asset.

Full recipe in `references/reduccion-glb-terceros.md`.

## Encajar una pieza con la geometría que YA existe: mide el destino, calcula la escala

Cuando el dueño dice «que ocupe el tamaño de una banca» / «que cubra el tablero» / «que no se salga», la palabra «tamaño» es ambigua hasta que la mides. **Mide la pieza destino con el mismo AABB que usaste para el asset** (`ArrayMesh.get_aabb()` tras cargar) y deriva la escala; no elijas un número que «parezca pequeño».

- **Separa los ejes del destino.** Una banca es 1,69 u de fondo pero mucho más de ancho: encajar por la media de los ejes produce una pieza ancha o suspendida en el aire. Decide contra la dimensión que el dueño está mirando.
- **Ancla por el suelo, no por el centro.** La pieza se apoya sobre el destino: alinea su `min` del eje vertical al `max` del destino. Con un asset cuyo centro está descentrado, si usas `position` sinAdjustar, la pieza levita sobre el podio (y no se ve hasta que la miras de cerca).
- **Comprueba el hueco detrás antes de colocar al lado.** Al elegir *dónde* va una pieza hay una regla dura que se mide, no que se supone: la franja libre al norte/sur puede ser más estrecha que el *fondo* del asset (caso medido: 0,265 u de franja contra 1,494 u de fondo ⇒ detrás no cabe, hay que apoyarla encima). Si no cabe detrás, **«encima» es la única opción que funciona en ambos lados** — no fuerces el lado corto.
- **Verificación sin ventana: comprueba las N celdas contra el AABB escalado.** No hace falta raycast ni un cuerpo de colisión (un `MeshInstance3D` sin colisionador no colisiona). Afirma «las 64 casillas caen dentro de la silueta» + «la cara superior quedó en y = <valor>» y compara ese `y` con el `y` de apoyo de las unidades del juego: la coincidencia es la prueba. Si no coinciden, ajusta el `y` de anclaje por la diferencia y vuelve a medir.
- **Un render de comparación vale solo si la escena está bien montada.** Si el asset sale flotando o el banco recortado, es un fallo del probe, no un dato de tamaño: repáralo o cambia a la vía numérica (AABB), que no depende de encuadre.

## Quality loss is the user's decision, not yours

Reducing an asset always loses something, and **which** something is a judgment call that belongs to
the artist. Geometry and texture are separate budgets: the project's contract usually caps triangles
and almost never mentions texture resolution. State the loss per axis with the number ("2 680 tris is
×432 fewer; flowers and small stones flatten into blotches; texture goes 8192²→1024² and costs almost
nothing in bytes"), offer the user the cheaper upgrade, and let them pick each axis. Silently
downgrading a texture the contract never constrained is taking a decision that was never yours.

## Verify against a baseline you actually have

"Looks different from the original" needs a rendering of the original. Before believing a visual
regression: a ~4 KB PNG is a black frame, not a different asset; render the original at a second,
closer camera before blaming your pipeline; and never compare two assets shot at different camera
scales and call the result a difference. And describe what the asset *is* — millions of triangles
that render as a decorated floating island is a scenography piece, not a game board. If the brief
expected a play surface and the file is decor, say so; re-authoring or redesigning is the user's call.

## Supporting files

- `scripts/glb_header_probe.py` — read-only GLB/glTF header inspector (triangles, vertices, materials, animations, AABB) without Godot, for triage before touching the editor.
- `scripts/godot_api_probe.gd` — reusable `ClassDB` existence probe; edit the method list and run headless.
- `references/reduccion-glb-terceros.md` — full reduction recipe: texture-vs-geometry budget split, `gltfpack` flag semantics, BIN/bufferView rewriting, and the `KHR_mesh_quantization` import blocker.