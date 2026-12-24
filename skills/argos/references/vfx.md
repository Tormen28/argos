# VFX: partículas calibradas (Godot 4.8)

## Qué encapsula

`tools/argos_vfx.py` convierte una tabla de datos en un emisor listo para
usar. Un efecto completo son ~35 propiedades repartidas en tres objetos:

- `GPUParticles3D` (nodo): amount, lifetime, one_shot, explosiveness,
  local_coords, visibility_aabb, process_material, draw_pass_1.
- `ParticleProcessMaterial` (~30 props de simulación): direction, spread,
  initial_velocity_min/max, gravity, damping, scale_min/max + scale_curve,
  color_ramp, emission_shape/sphere_radius/box_extents, turbulence.
- `draw_pass_1 = QuadMesh` con `StandardMaterial3D` unshaded, transparencia
  alpha, `vertex_color_use_as_albedo` y `BILLBOARD_PARTICLES`; el color y
  el alpha vienen de un `Gradient` (color_ramp) y la escala de un `Curve`.

Patrón (idéntico a `tools/argos_lighting.py`): presets como datos Python →
builder GDScript temporal (`.argos_vfx_cfg.json` + `.argos_vfx_build.gd`) →
`godot --headless --script` → JSON `ARGOS_VFX {ok, out, preset}` →
`PackedScene`/`ResourceSaver` escribe el `.tscn` → limpieza de temporales.
Nunca se escriben `.tscn`/`.tres` a mano.

## Presets (los números)

| preset  | amount | life | one_shot | explo | vel min–max | gravity       | escala     | spread | emisión            | blend |
|---------|--------|------|----------|-------|-------------|---------------|------------|--------|--------------------|-------|
| impact  | 40     | 0.55 | sí       | 1.0   | 4–9         | (0,-9.8,0)    | .6→1.1 ↓   | 180°   | esfera r=.15       | add   |
| pickup  | 18     | 0.40 | sí       | 0.95  | 2.2–4.2     | (0,-3,0)      | .3→.8 ↓    | 35°    | esfera r=.10       | add   |
| smoke   | 26     | 2.4  | no       | 0.1   | 0.7–1.3     | (0,.35,0)     | .5→1.1 ↑   | 12°    | caja .25/.05/.25   | alpha |
| fire    | 64     | 0.45 | no       | 0.2   | 1.8–3.4     | (0,1.6,0)     | .4→.95 ↓   | 8°     | caja .12/.02/.12   | add   |
| dust    | 10     | 3.6  | no       | 0.0   | .15–.4      | (0,-.08,0)    | .12→.35    | 45°    | caja 1.6/.12/1.6   | alpha |
| sparkle | 22     | 1.4  | no       | 0.15  | .4–1.1      | (0,-.9,0)     | .10→.28    | 60°    | esfera r=.7        | add   |

Extras: `impact` lleva damping 1–3; `smoke` lleva turbulencia
(strength 1.0, scale 2.0 = "anemómetro"). Cada ramp de color tiene ≥3
puntos (sRGB, el builder los linealiza con pow 2.2): impact blanco→naranja
→rojo apagándose; pickup dorado brillante→transparente; smoke gris sube
alpha .55 y muere en 0; fire naranja→rojo oscuro; dust beige alpha .3;
sparkle crema con fade suave (4 puntos).

Reglas del pack: bursts (`one_shot`) van con `explosiveness >= 0.9` y
`local_coords=false` (emiten en global, no arrastran partículas al mover);
loops con `explosiveness <= 0.5` y `local_coords=true` (cuelgan de un nodo).
`scale_curve` siempre asignada junto a scale_min/max, y `visibility_aabb`
calculada del preset (alcance + caída + radio de emisión).

## Comandos

```bash
python3 tools/argos_vfx.py <proj> emit --preset impact [--out res://vfx/impact.tscn]
python3 tools/argos_vfx.py <proj> emit --preset fire
python3 tools/argos_vfx.py <proj> demo            # res://vfx_demo.tscn
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tools/test_vfx.py
```

`emit` guarda `res://vfx/<preset>.tscn` autocontenido (sin ext_resources).
`demo` escribe los 6 emisores separados sobre un suelo standard con sol,
labels y cámara; solo ahí los one_shot se loopean para que una captura
pille el burst. Salida de ambos: JSON `{ok, out, preset, code, preset_label}`.

## Uso en juego

```gdscript
var vfx: GPUParticles3D = load("res://vfx/impact.tscn").instantiate()
add_child(vfx)
vfx.global_position = hit_point
# one_shot (impact/pickup): el burst ya salió al instanciar. Para repetir:
vfx.restart()
```

- Repetir un burst: `restart()` reinicia emisión y lifetimes (pooling:
  instancia una vez, guarda la referencia, reposiciona + `restart()`).
- Parar un loop: `vfx.emitting = false`, o `queue_free()` tras esperar
  ~`lifetime` para que las partículas vivas no desaparezcan de golpe.
- Encadenar: `get_tree().create_timer(vfx.lifetime).timeout` para liberar
  un one_shot gastado (queda `emitting=false` tras disparar).

## Pitfalls (verificados en 4.8-stable)

1. **Sin `process_material` no se ve nada** (y sin `draw_pass_1` tampoco):
   el nodo emite sin simular ni dibujar. El pack siempre setea ambos.
2. **`vertex_color_use_as_albedo = true`** en el material del quad, o el
   COLOR del process material (color_ramp) nunca llega: quads blancos fijos.
3. **`visibility_aabb`** default recorta partículas en vuelo: el efecto
   "desaparece" a mitad de vida. El builder la calcula del preset.
4. **`local_coords`**: false para bursts en el mundo, true para loops
   colgados de un objeto que se mueve (antorcha, jugador).
5. **one_shot**: `emitting=true` al instanciar dispara ya; gastado queda en
   false. Reuso = `restart()`, no re-instanciar.
6. **Billboard**: `BILLBOARD_PARTICLES` (fija tamaño, acepta COLOR), no
   `BILLBOARD_ENABLED`. En `Label3D`, `billboard` es un enum de
   `BaseMaterial3D.BillboardMode`, no un bool.
7. **`max()`/`abs()` devuelven Variant** en 4.8: `:=` infiere Variant y el
   warning se trata como error de parse. Tipa explícito
   (`var x: float = max(...)`) o haz el clamp con floats puros.
8. Colores de preset en **sRGB**, convertidos a linear (pow 2.2) por el
   builder: editar a mano sin convertir lava el efecto.
9. `GPUParticles3D` + `ParticleProcessMaterial` siguen igual que 4.x: no
   inventes APIs. Antes de una propiedad nueva, listala con
   `get_property_list()` (así se calibró este pack).

## QA por captura A/B

1. `python3 tools/argos_vfx.py <proj> demo`.
2. ARGOS windowed → `argos_scene_open` de `res://vfx_demo.tscn` → captura
   con `argos_capture_scene`/`argos_capture_editor_2d` a una sesión PNG.
3. Edita números del preset en `PRESETS` → re-corre `demo` → captura de
   nuevo en la misma sesión (frame_NNN avanza solo, no pisa la A).
4. Qué mirar: impact = casquete cálido que sube y cae; pickup = chispa
   dorada que sube y apaga; smoke = columna gris que crece y se disipa;
   fire = cono corto naranja→rojo continuo; dust = motas escasas flotando;
   sparkle = puntos que nacen y mueren suaves. Nada debe cortarse antes de
   tiempo (AABB) ni verse lavado/negro (ramp sRGB→linear).
5. Tras el ajuste, re-emite solo el preset cambiado: `emit --preset X`.
