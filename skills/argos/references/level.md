# level.md — Blockouts con dimensiones derivadas del feel

`tools/argos_level.py <proj> blockout --preset <p>` escribe un builder GDScript temporal, lo corre headless y salva la escena con `ResourceSaver` (patrón de `argos_lighting.py`; **nunca `.tscn` a mano**). Todo el contenido es `StaticBody3D` + `CollisionShape3D(BoxShape3D)` + `MeshInstance3D(BoxMesh)` con `StandardMaterial3D`, más un `Node3D` **Spawn**.

## Qué encapsula: dimensiones derivadas, no espaciado a ojo

El pack no coloca plataformas "a ojo": cada hueco sale del feel de salto (`gameqa.md` §7): apex 0.36 s, velocidad ~6 m/s, altura ~1.2 m.

- alcance de salto = 6·2·0.36 = **4.32 m** → hueco global capped a **4.0 m** (margen).
- escalón cómodo **≤ 1.0 m**; plataforma mínima **1.5 m** (el pack usa 2.4+).
- presupuesto por salto: `max_gap_for_step(step)` — balística real `t = (vy+√(vy²−2g·step))/g` con `g = 2·altura/apex²`, `vy = g·apex`:
  step 0 → 4.32 m · +0.8 → 3.41 m · +1.0 → 3.04 m · −0.6 → 4.80 m (cap 4.0).
- cada hueco usa **≤ 85 %** del presupuesto de su escalón (absorbe coyote 0.1 s / jump buffer 0.13 s imperfectos y arrancadas sin run-up completo).
- consecuencia acoplada: **hueco 3.6 m con escalón +1.0 m NO es saltable** (solo aclara ~3.0 m). El pack nunca genera esa combinación; espaciar a ojo sí.

## Presets

| preset | contenido | números clave | spawn | measurements (gap_max / step_max) |
| --- | --- | --- | --- | --- |
| `platforms` | 12 plataformas + **meta elevada** + suelo base; borde cálido en ambos cantos de salto | gaps 2.4–3.6 (≤ presupuesto por escalón), steps ≤ 1.0, meta +0.8 sobre la última | (0, 1, 0) sobre el pad inicial | 3.6 / 1.0 |
| `arena` | recinto 30×30, muros 3 m, 3 coberturas, 2 rampas bajas, **centro libre** | coberturas top 1.0–1.2 (1.2 = altura máxima de salto; rampa para hacerlo cómodo) | (0, 1, 0) centro | 0.0 / 1.2 |
| `corridor` | 4 segmentos de ancho 4 m (total ~40 m), 3 codos, **techo abierto**, pilar con tope cálido por codo | apertura de codo 3.65 m tras pilar | (1.5, 1, 0) inicio | 0.0 / 0.0 |

Materiales: grises base (`floor`/`platform`/`wall`/`cover`), cálido para bordes y rampas (`edge`/`ramp`), meta cálida **emisiva** (`goal`) para que se lea a distancia. Albedos en sRGB; el builder convierte a linear (pow 2.2).

## Cómo abrir/cargar

```bash
python3 tools/argos_level.py <proj> blockout --preset platforms   # -> res://levels/platforms.tscn
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tools/test_level.py # validación pura + smoke
```

- Editor: abrir `res://levels/<preset>.tscn` (ARGOS windowed para capturas).
- Desde código: `var ps: PackedScene = load("res://levels/platforms.tscn")` → `add_child(ps.instantiate())`; el spawn es el nodo `Spawn` (`Node3D`): `root.get_node("Spawn").global_position`.
- Como main scene: `application/run/main_scene="res://levels/platforms.tscn"` en `project.godot`.
- `--out res://otra.tscn` para variantes; el builder crea el directorio si falta.

## Salida

JSON `{ok, out, preset, measurements:{gap_max, step_max}, counts}` en stdout, rc 0/1. `measurements` se declara en Python (única fuente de verdad) y `tools/test_level.py` la **recomputa desde las cajas** — si divergen, falla.

## Pitfalls

- **Espaciado a ojo rompe el feel**: hueco y escalón están acoplados por balística. Cambiar un `top` a mano sin recomputar su hueco rompe la saltabilidad silenciosamente.
- **Colisión ≠ malla**: rota el `StaticBody3D`, nunca solo el `MeshInstance3D`; si no, el `BoxShape3D` deja de casar con la malla (rampas traicioneras). El builder aplica `rotation_degrees` al body.
- **sRGB → linear**: los albedos se autoran en sRGB y el builder convierte; saltarse la conversión lava los materiales (lección 4.8).
- `ResourceSaver` **no crea directorios**: el builder hace `make_dir_recursive_absolute("res://levels")` antes de salvar; si escribes el `.tscn` por otra vía, crea la carpeta primero.
- Coyote/buffer son del **jugador**, no del nivel: con margen 0.85 del presupuesto el pack tolera input imperfecto; si tu jugador cambia apex/velocidad, regenera el blockout (los números derivados cambian).
- `char(0)` en el builder rompe la carga del script en 4.8 — el builder es generado, no editado a mano; si lo tocas, `godot --headless --check-only --script`.

## QA

1. **Captura**: abrir el proyecto con ARGOS (windowed) y `capture-scene` a PNG. Mirar: la meta emisiva se lee desde el pad inicial; cada borde cálido telegrafía su salto; en `corridor` los topes cálidos marcan los codos.
2. **Play-test con el jugador real si existe** (si no, queda pendiente explícito): cruzar `platforms` de punta a punta sin caer; en `arena` subir cada cobertura (salto o rampa); en `corridor` recorrer hasta el fondo cerrado.
3. Evidencia de salto (gameqa.md §7): PNG a paso fijo del **último paso con soporte y el primero sin él**, jinete + plataforma + cámara en el mismo instante.
4. `tools/test_level.py` verde: hueco ≤ 4.3, escalón ≤ 1.0, plataforma ≥ 1.5, presupuesto balístico por par, invariantes de arena/corridor, CLI y smoke headless (se salta sin godot).
