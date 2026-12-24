# shaders — pack de 4 shaders de juego para Godot 4.8

> Herramienta: `python3 tools/argos_shaders.py <proj> mat --preset <p>` escribe
> `res://shaders/<p>.gdshader` (texto directo, sin editor). `demo` arma una
> escena QA headless. Crédito de las trampas 4.x: skill `sc-godot-shaders`
> (BSK-studio, MIT), templates `hit_flash.gdshader` / `dissolve.gdshader`.

## 1. Qué encapsula

Cuatro efectos de juego comunes como **texto** (no VisualShader): se pueden
diff-ear, versionar y editar sin abrir el editor. El tool valida llaves al
escribir, pone defaults usables (0 = material neutro en hit_flash/dissolve) y
genera material + escena demo por builder headless (`ResourceSaver`, nunca
`.tres` a mano). Cada uniform de color lleva `source_color` (sRGB→linear
automático) y cada slider `hint_range`.

## 2. Presets y parámetros

| Preset | Efecto | Uniforms (default) | Notas |
|---|---|---|---|
| `hit_flash` | flash de daño aditivo | `flash_color` (naranja), `flash_amount` 0..1 (0), + `albedo_color`/`albedo_texture`/`roughness` | `ALBEDO += flash_color*amount` + `EMISSION`: se lee con poca luz; anima `flash_amount` 0.85→0 en ~0.15 s |
| `outline` | contorno casco invertido | `outline_color` (azul-negro), `outline_width` 0..0.2 (0.03 m) | `unshaded, cull_front`; `VERTEX += NORMAL*width` en espacio objeto |
| `dissolve` | disolución con ruido | `dissolve` 0..1 (0), `noise_scale` (3), `edge_width` (0.08), `edge_color`, `edge_emission` (4) | value-noise 3D propio (hash sin `sin()`), corte `ALPHA` + `ALPHA_SCISSOR_THRESHOLD` |
| `rim` | rim light fresnel | `rim_color` (celeste), `rim_energy` 0..8 (1.5), `rim_power` (3) | `pow(1-dot(NORMAL,VIEW), power)` a `EMISSION`; energía >1 + glow = halo anime |

## 3. Cómo aplicar

```gdscript
# Material en un MeshInstance3D (el shader ya está en res://shaders/).
var mat := ShaderMaterial.new()
mat.shader = load("res://shaders/hit_flash.gdshader")
mat.set_shader_parameter("flash_amount", 0.85)  # floats: lineal directo
$Mesh.get_active_material(0)  # o material_override = mat
# Animar (Tween/AnimationPlayer): setea UNA VEZ antes de tweenear;
# un valor nunca seteado se lee null y el Tween truena "Nil vs float".
```

- `outline`: pon el material en un MeshInstance3D **duplicado sobre el
  original** (misma pose) o como `next_pass` del material base — solo, se lee
  como una bola sólida.
- `dissolve`/`hit_flash` con material **compartido**: los valores por objeto
  van en `instance uniform` + `set_instance_shader_parameter` (o la ruta
  `instance_shader_parameters/<n>` para AnimationPlayer).

## 4. Pitfalls (4.x)

- **VisualShader no: texto sí.** Los graphs no diffean ni versionan bien;
  para efectos paramétricos este pack es texto. OJO: `load()` de un
  `.gdshader` en `--headless` **no valida el lenguaje** (probe: un shader
  roto carga sin errores; el driver dummy se salta el parseo). El `demo`
  headless valida generación de recursos, no compilación.
- **`cull_front` es el truco del outline**: dibuja solo las caras traseras
  expandidas. Con `cull_back` (default) el casco tapa el mesh entero.
- **Outline en BoxMesh se parte** en las aristas (normales duras): usar mallas
  suaves (Sphere/Capsule/personajes).
- **`source_color` en cada color**, nunca en máscaras/normales; Godot convierte
  sRGB→linear al setear. Al setear **colores por código** (luz, albedo base),
  convierte tú mismo: `Color(pow(c,2.2),...)` — sin eso los tonos salen lavados.
- **`ALPHA` sin scissor** mueve el material a la cola transparente (pierde
  sombra/orden). Por eso dissolve usa `ALPHA_SCISSOR_THRESHOLD`: queda opaco y
  la sombra se disuelve con el mesh. Sigue siendo alpha-test: pierde early-Z,
  así que monta el material solo durante el efecto.
- Nada de nombres Godot 3 (`SCREEN_TEXTURE`, `hint_color`, `WORLD_MATRIX`);
  los tests (`tools/test_shaders.py`) lo bloquean junto a llaves/hints.

## 5. QA con captura A/B

1. `python3 tools/argos_shaders.py <proj> demo` → `res://shaders_demo.tscn`
   (4 esferas con defaults vivos: flash 0.85, dissolve 0.45, rim 2.5, outline
   sobre esfera base) + `res://shaders/<p>.tres` por preset.
2. Abre la escena con ARGOS (windowed) y captura (`argos_capture_scene`).
3. **A/B**: misma cámara/settings, varía solo el uniform
   (`set_shader_parameter("dissolve", 0.0)` vs `0.8`); captura dos veces.
   Gate: el diff debe ser monótono (dissolve avanza), el borde del corte sigue
   el ruido y brilla, el outline es continuo, el rim aparece en silueteado.
4. Headless **no** valida el GLSL: un probe con shader roto carga sin errores
   (driver dummy). Lo que sí valida: estructura (unittest), load + .tres +
   .tscn round-trip. La compilación y el **look** solo se firman con captura
   windowed (ARGOS) en una máquina con GPU/display.
