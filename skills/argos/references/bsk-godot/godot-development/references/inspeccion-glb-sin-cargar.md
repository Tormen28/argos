# Inspeccionar un GLB/gltf SIN cargarlo (cabecera JSON)

Receta para responder «qué tiene dentro este modelo» — triángulos, vértices, materiales,
animaciones, bounding box — de un archivo de cientos de megas, en headless y en
milisegundos. No toca la GPU ni la VRAM: lee solo el chunk JSON.

**Por qué importa:** un export generado por IA (Meshy, Tripo, Hunyuan…) llega como
geometría CRUDA: una sola malla, un solo material, millones de triángulos. Cargarlo para
contarlo cuesta decenas de segundos; leerlo cuesta un instante. El número que sale de
aquí es el que decide si el asset entra al juego o hay que reducirlo primero.

## Cabecera del GLB (offsets exactos)

```
0..3    magic        "glTF"  (0x46546C67 little-endian)
4..7    version      2
8..11   longitud TOTAL del archivo
12..15  longitud del CHUNK JSON      <-- la que se necesita
16..19  tipo de chunk "JSON" (0x4E4F534A)
20..    DATOS del chunk JSON (relleno con espacios hasta múltiplo de 4)
```

`FileAccess.get_buffer(20)` + `get_buffer(chunk_len)` y `JSON.parse_string()` sobre el
resultado. El búfer empieza YA en el JSON: no hay cabecera que recortar después de leer
los 20 bytes.

**El fallo que cuesta una ronda:** leer la longitud del ARCHIVO (offset 8) donde va la
del CHUNK (offset 12) da un entero enorme y el error delata el desplazamiento — si el
JSON que sale truncado nombra una palabra clave cortada por la mitad, ya sabes por dónde
vas:

| Error de parse | Palabra nombrada | Offset de más |
|---|---|---|
| `Expected 'true','false','null', got 'cessors'` | `accessors` | 4 bytes tarde (queda `.slice(4)` viejo) |
| `… got 'set'` | `offset` / `asset` | 8 bytes tarde |
| `… got 'ene'` | `generator` |窗口 desalineado |

Corregir la cabecera y OLVIDAR quitar el recorte que compensaba la cabecera anterior es
el mismo bug dos veces: tras pasar de 12 a 20 bytes, el `.slice(4)` que se gulpaba el
prefijo `glTF` pasa a comerse los primeros caracteres del JSON. Al migrar el tamaño de
cabecera, quita el recorte compensatorio en el MISMO commit.

## `.gltf` (JSON sin binario) — misma API

Sin cabecera: es texto. Se lee con `FileAccess.get_file_as_string()` y se pasa a
`JSON.parse_string()` directo. El inspector debe aceptar ambas extensiones y ambas rutas
(`res://` vía `ProjectSettings.globalize_path()`, absoluta tal cual) — el mismo catálogo
de un proyecto mezcla assets del repo con creaciones que viven fuera.

## Qué sacar del JSON

`accessors` (conteo por `count`,元素的 tipo en `componentType`) · `meshes`/`primitives`
(mallas, y `mode` 4 = triángulos) · `materials` · `animations` · `nodes` (el
`translation`/`scale` del nodo raíz da el tamaño real si no hay accessor POSITION
min/max). Devuélvelo en un objeto con `ok`, `error`, y los campos; `error` con el motivo
en texto — un `push_warning` por asset ilegible es el ruido honesto, no una excepción.

## Verificarlo contra un asset ya medido

El truco que da confianza: asertar contra un asset del que ya conoces el número por otra
fuente (el registro del proyecto, una medición previa). Si el inspector devuelve 2196
tris donde el registro dice 2196, el lector es de fiar para los otros ocho.

```
RESULTADO: 9 ok, 0 falla
ASERCIONES: 4/4 PASS     exit 0
```

## El runner que NO se cuelga

**`assert()` en un runner `extends SceneTree` aborta ANTES de llegar a `quit()` y el
proceso se queda vivo hasta que lo mata el `timeout` (exit 124).** El síntoma es un
`Command timed out` que parece un cuelgue del motor cuando en realidad es tu test
muriendo en la primera aserción — y esconde todos los fallos posteriores. Acumula los
fallos en un array, imprímelos al final, y cierra siempre con
`quit(0 if fallos.is_empty() else 1)`:

```gdscript
var fallos: Array[String] = []
var iso = insp.inspeccionar(ruta)
if not iso.ok:
    fallos.append("cabecera ilegible: %s" % iso.error)
else:
    if iso.triangulos != 2196:
        fallos.append("tris: esperado 2196, obtenido %d" % iso.triangulos)
for f in fallos: printerr("  FALLA %s" % f)
print("ASERCIONES: %d/%d PASS" % (4 - fallos.size(), 4))
quit(0 if fallos.is_empty() else 1)
```

Mismo motivo para `load_threaded_get_status()`: si el aserto de arriba además se dispara,
el bucle de carga con `await get_tree().process_frame` queda esperando frames que nunca
llegan porque la corrutina ya no existe.

## El resto de las trampas de este tipo de código

- **Alcance entre funciones:** un `var` local declarado en `cargar()` y usado dentro de
  `_cargar_geometria()` da «Identifier not declared in the current scope». Para pasar un
  token de cancelación entre funciones, va **por parámetro**, no por closure.
- **`Transform3D * AABB` y `AABB.merge()` caen en el operator genérico de `Variant`**, así
  que `:=` no puede inferir: «Cannot infer the type of "b" variable». Anota el destino —
  `var b: AABB = transform * aabb` y `var mb: AABB = total.merge(b)`.
- **`ArrayMesh.surface_get_aabb(i)` no existe en 4.7**: el AABB por superficie se quitó.
  Usa el global `mesh.get_aabb()` (sin argumentos), que es justo lo que necesita un
  encuadre. No adivines nombres de API: pruébalos con un probe de una línea —
  `ClassDB.class_has_method("ArrayMesh", "surface_get_aabb")` imprime la verdad en
  headless y cuesta menos que un ciclo de compilación fallido.

## Carga diferida:Instanciar el asset pesado es un segundo paso

Contar con la cabecera es instantáneo; carregar la geometría no. Son dos fases
separables, y esa separación es lo que permite pintar el HUD con las medidas reales
mientras el modelo todavía baja. Pide la escena en hilo con
`ResourceLoader.load_threaded_request(ruta, "PackedScene")` y muestra el progreso; una
carga síncrona de 200 MB congela la ventana.