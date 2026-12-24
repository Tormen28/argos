# Reducir un GLB de terceros (Meshy / IA / escáner) para que entre en Godot

El otro mitad de la skill: no cargar el asset, sino **adelgazar un binario que llega de fuera**
para que quepa en el presupuesto del proyecto. El `.blend` de origen no existe o es del usuario,
así que todo se hace sobre el archivo.

Fase de medicion (`scripts/glb_header_probe.py` o la sonda de la SKILL.md) → geometría → texturas →
compatibilidad de importación → verificación.

## Por qué la textura domina el peso

Un export tipico de IA son **tres texturas JPEG de 8192²/4096²** ≈ 39 MB, y la geometría es una
sola malla. Bajar solo triángulos deja un archivo de 40 MB que sigue sin entrar. **Mide el reparto
antes de decidir**: si el asset tiene 1,1M tris pero 39 MB de texturas, el presupuesto de triángulos
no es el problema.

## Fase geometría — gltfpack

```bash
npx --yes gltfpack -i original.glb -o reduccion.glb -si <ratio> -vp 16 -vpf
```

- **`-si` es un RATIO (0–1), no un número de triángulos.** Objetivo ÷ actual. Pasar un entero falla
  con `Expected option, got 10 instead`; consulta `-h` antes de suponer las banderas.
- **`-vpf` (float32) es obligatorio para no romper el rango.** Sin él las posiciones se cuantizan a
  16 bits y el bounding box puede salir `16383 u` en vez de `1,8 u`. Verifica SIEMPRE el bbox después.
- **gltfpack no limpia los bufferViews que sobran.** Los accessors quedan en 1.128 verts pero el
  chunk BIN sigue midiendo 40 MB porque los bufferViews antiguos conservan sus offsets. Un archivo
  de 2.680 tris puede pesar 40 MB: eso es geometría reducida, no archivo reducido.

## Fase texturas — reescritura del binario

Reescala cada `images[]` (Pillow: `Image.open(...).resize((N,N))`, JPEG quality≈88) y **reconstruye
el chunk BIN** con los offsets recalculados.

- Filtra por los bufferViews **realmente referenciados** (accessors + images) y reescribe **todos**
  los offsets en orden compacto. Si dejas los bufferViews huérfanos con sus offsets viejos, Godot
  responde `bv->byte_offset + bv->byte_length > buffers[bi].size()` → `ERR_FILE_CORRUPT`.
- `struct.unpack` exige un búfer de tamaño EXACTO. Para leer filas de `float` empaquetados de un
  accessor usa `struct.iter_unpack`; con `unpack` falla con `requires a buffer of N bytes`.

## Fase compatibilidad — el que rompe el import

**`KHR_mesh_quantization` en `extensionsRequired` y Godot 4.x no la soporta.** El import falla con
`required extension 'KHR_mesh_quantization' is not supported`. Hay que quitar la extensión de
`extensionsRequired`/`extensionsUsed` **y** tener los accessors de posición en float32 (`5126`).

- `gltf-transform optimize --compress quantize=false` **no lo arregla**: solo mueve la extensión de
  sitio, el archivo sigue sin importar.
- `gltf-transform --texture-compress` **solo acepta** `ktx2|webp|avif|auto|false` — `jpeg` es
  inválido. Y `webp` tampoco sirve: Godot no soporta WebP embebido en GLB.
- **No borres `min`/`max` de los accessors.** Godot los usa para el encuadre; si desaparecen el bbox
  se lee `0.00` y el asset aparece sin tamaño.

## Verificación — `rc=0` no significa nada

`rc=0` solo dice que el comando corrió. Vuelve a pasar la **misma sonda** de la fase 1 y exige:
mismo bbox (dentro de margen pequeño), recuento de triángulos esperado, y `append_from_file() == OK`
en Godot. bbox `0.00` o `1126` = se perdió el accessor de posición o la escala está mal.

## Al decidir cuánto bajar: geometría ≠ textura

No son la misma decisión y el usuario debe elegir cada una.

- **Geometría** suele estar en el contrato del proyecto (ej. ≤3.000 tris por prop). Bajar aquí es
  noticeably visible: flores, hojas y piedras pequeñas desaparecen. Un ratio ×400 deja la pieza
  como manchas.
- **Textura** rara vez está en el contrato. Bajarla es casi gratis en peso (8192²→2048² es 39 MB →
  873 KB) y el usuario la echa de menos mucho más que los triángulos.

**Regla:** propón la cifra de cada una por separado y deja que elija. Reducir ×432 los triángulos y
dejar la textura a 1024 sin decir nada es tomar dos decisiones de arte que son suyas.

## Comparar renders: misma cámara o no compares

Un PNG de 3,6 KB es un lienzo negro, no un asset «distinto». Antes de concluir que un asset cambió:

1. **Mira el tamaño del PNG.** ~4 KB = vacío. ~200–900 KB = hay contenido.
2. **Renderiza el ORIGINAL con dos encuadres** antes de declarar una regresión. Si el original sale
   negro en vista larga y bien en cercana, el problema es tu encuadre, no el asset — y no tienes
   línea base, así que cualquier comparación es inventada.
3. **Nunca muestres el original y el procesado con escalas de cámara distintas** y llames «diferente»
   al resultado: es el mismo asset con otro zoom.

Y sobre lo que ves: **un asset con Millions de tris que se ve bien no es un tablero.** Describe lo
que hay (escenario, terreno, isla decorada) en vez de forzarlo a la categoría que el encargo pedía.
Si el encargo esperaba una superficie de juego y el archivo es decorado, dilo — cambiar el arte o el
diseño es decisión suya, no tuya.