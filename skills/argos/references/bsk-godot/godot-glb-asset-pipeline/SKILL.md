---
name: godot-glb-asset-pipeline
description: Use when measuring, reducing or rendering GLB in Godot.
motor: godot
version_motor: 4.7
fuente: propia
probado: no-probado
licencia: MIT
---

# GLB pipeline para Godot 4.7

Trucos verificados midiendo archivos reales en esta maquina (Godot 4.7.2, Windows/MSYS).
Cada uno costo un intento fallido; comprobar antes de suponer.

## 1. Medir la cabecera sin cargar en GPU

Un `.glb` de 200 MB se mide en milisegundos leyendo el chunk JSON:

- Cabecera: 12 bytes (`magic` `version` `length`), luego chunk `0x4E4F534A` (`JSON`) y `0x004E4942` (`BIN`).
- La **longitud del chunk JSON** esta en el offset **12**, NO en el 8 (el 8 es la del archivo). Leerla mal da «longitud de chunk invalida».
- Con cabecera de 20 bytes el JSON empieza en `buf[20:20+len]` — **no** aplicar un `.slice(4)` que venia de una cabecera de 16.
- De los `accessors` salen vertices/triangulos/materiales y el AABB real (`min`/`max`).

Un `.gltf` (JSON sin binario) se parsea como texto normal.

## 2. Godot NO soporta `KHR_mesh_quantization`

`gltfpack` la anade y la marca en `extensionsRequired` → Godot responde
`required extension 'KHR_mesh_quantization' is not supported` y **el archivo no carga**.
Hay que quitar la extension del JSON **y des-cuantizar los accessors** que la usen:

- `5120`/`5121`/`5123` (enteros, a menudo normalizados) → `5126` (float).
- Al pasar de entero normalizado a float: `v_real = v_entero / 65535` si es `USHORT` normalizado.
- **Cuidado:** si los UV venian en 16-bit normalizados y el material trae
  `KHR_texture_transform` with `scale` ≈ 16, esa escala esta ahi para compensar la compresion.
  Dividir bien mantiene el mosaico; dividir mal lo reduce 16x.
- **Reescribir tambien `min`/`max`** de los accessors: Godot los usa para el encuadre y sin
  ellos el AABB sale `0.00` o desbordado (`65534 u`).
- Recalcular los `byteOffset` de todos los `bufferViews` al reempaquetar: si no, Godot da
  `bv->byte_offset + bv->byte_length > buffers[bi].size()`.

**`gltf-transform --compress quantize=false` NO des-cuantiza** — solo deja de cuantizar lo que
genera el. Si el archivo ya viene de gltfpack, hay que hacerlo a mano.

## 3. Cargar un GLB fuera de `res://`

`load()`/`ResourceLoader` solo funcionan dentro del proyecto. Para un `.glb` del usuario
(en `Downloads`, etc.):

```gdscript
var doc := GLTFDocument.new()
var st := GLTFState.new()
if doc.append_from_file(ruta_absoluta, st) != OK:
    return null          # 7 = ERR_FILE_CANT_OPEN (fichero no existe)
return doc.generate_scene(st)
```

`append_from_file` **no** acepta ruta MSYS (`/c/Users/...`); hay que pasar `C:/Users/...`.

## 4. Capturar un render en headless (la receta que funciona)

El fallo clasico: esperar frames y capturar sale **negro**. Importa:

1. Usar un **`SubViewport` propio** con `render_target_update_mode = UPDATE_ALWAYS`.
   El `root` de un `SceneTree` en `--script` no dibuja la escena 3D.
2. Anadir la escena **al arbol** (`root.add_child(vp)`) antes de capturar.
3. `cam.look_at()` falla con «Node not inside tree» → usar
   **`cam.look_at_from_position(pos, objetivo, Vector3.UP)`**.
4. Esperar **8+ frames** despues de anadir, no 3.
5. En headless sigue habiendo render (Vulkan disponible). Si sale negro del todo, es que
   falta el paso 1 o el 4.

Para un bucle con varios renders: maquina de estados en `_process(_d) -> bool` (devolver
`true` mata el bucle) — un `_initialize` con `await` no basta.

## 5. API que cambia en 4.x (consultar `ClassDB.class_has_method`, no suponer)

- `ArrayMesh.surface_get_aabb(i)` **ya no existe**. Usar `Mesh.get_aabb()` (sin argumentos).
- `Transform3D * AABB` cae en el operator generico de `Variant`: el `:=` no puede inferir y
  Godot lo trata como error. Anotar `var b: AABB = ...` explicitamente. Igual con `AABB.merge()`
  cuando la llamada viene de una variable sin tipo.
- `abs`, `min`, `max`, `clamp` son **funciones globales**: usarlas como nombre de variable
  las pisa y rompe la compilacion en lugares lejanos.
- `Transform3D` en una variable inferida desde `Variant` → warning tratado como error en este
  proyecto.

## 6. Reducir geometria sin reventar el peso

`gltfpack -i in.glb -o out.glb -si <ratio 0-1> -sa -vp 16 -vpf`

- `-si` es un **ratio** (0-1), no un numero de triangulos. Para ~2.700 tris desde 1,15 M,
  el ratio es ~0,0026.
- `-sa` es agresivo pero **no acepta numero**.
- `-vp N` bits de cuantizacion de posiciones; `-vpf` fuerza float (evita el desbordado de rango
  a 65534 u que aparece si no).

**El peso casi nunca es geometria:** un export de Meshy trae texturas de 8192²/4096² en JPEG
(30-40 MB). Reescalar a 1024-2048 con Pillow y reempaquetar el `.glb` (quitando los
`bufferViews` huerfanos) es lo que de verdad baja el archivo.

Verificar SIEMPRE con la cabecera despues de cada transform: si el tamano sale absurdo
(16383 u, 65534 u, `0.00`), es cuantizacion desbordada, no el asset.

## 7. Regla de decision sobre reducir arte del usuario

Ver `references/optimizar-vs-original.md`: reducir no es siempre lo que quiere el dueno.
Preguntar antes de tocar la resolucion/texturas, y nunca declarar la entrega hasta tener un
render que se haya MIRADO.