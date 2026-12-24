# juice — ArgosJuice: juicidad calibrada (Godot 4.8)

> Pack de `tools/argos_juice.py`. `install` escribe `res://scripts/argos_juice.gd`
> (librería estática `class_name ArgosJuice`) y `demo` construye
> `res://juice_demo.tscn` para QA visual. Los números salen de `gameqa.md` §7-8.

## Qué encapsula

- La API de Tween 4.x (`create_tween` / `tween_property` / `set_trans` / `set_ease`
  / `set_parallel` / `set_loops`): cada fx es UNA llamada estática que devuelve el
  Tween creado (o `null`), lista para `kill()` si hay que reiniciar.
- La elección de tipo por familia de nodo (Vector2 en `Node2D`/`Control`,
  Vector3 en `Node3D`) vía el helper interno `_Kind` — el juego nunca ve eso.
- Restauración de la base al terminar (`pickup`/`shake` devuelven el nodo a su
  estado para poder re-disparar: loops de QA, respawn).
- Hit-stop con guard anti-apilamiento y timer en tiempo real (§8: "nunca sumar").
- Colores autorados en sRGB convertidos a linear (pow 2.2), lección 4.8.

## Tabla de funciones (números y por qué)

| función | números | por qué (gameqa) |
| --- | --- | --- |
| `pop(node, dur=0.18, escala=1.12)` | 0.18 s, overshoot BACK | §7: el apex de salto lee a ~0.36 s; el pop es "medio salto" |
| `hit(node, dur=0.09)` | squash a 0.88 y rebote | §8: banda fuerte 0.075-0.09 s; punch sin congelar la lectura |
| `pickup(node, dur=0.30, rise=24)` | x1.35, sube 24 px, alpha→0 | §9: arco corto del verbo "recoger"; restaura la base |
| `land(node, dur=0.22)` | squash 0.72/1.18 + rebote | §7: el aterrizaje se lee en 2 fases (impacto + rebote) |
| `shake(node, strength=6.0, dur=0.25)` | offset = strength·trauma² | trauma al cuadrado: un golpe fuerte pesa más que dos leves |
| `flash(node, color, dur=0.12)` | on 0.036 s / off 0.084 s | §5: tinte por encima de otros efectos, 1 significado por color |
| `fade(node, from_a=1, to_a=0, dur=0.25)` | SINE ease-in | salida estándar de UI; CanvasItem o `GeometryInstance3D` |
| `hitstop(tree, dur=0.05)` | time_scale→0.05, timer real | §8: leve 0.04-0.05; fuerte 0.075-0.09; kill 0.12; nunca sumar |

El default de `flash` es blanco cálido sRGB (1.0, 0.9, 0.75) YA convertido a
linear: `Color(1.000, 0.793, 0.531)`. Si autoras tus propios colores de flash,
pásalos por `pow(c, 2.2)` o se verán más brillantes de lo que esperabas.

## Uso

Ejemplo 1 — golpe con hit-stop (idéntico en 2D y 3D):

```gdscript
func _on_hurt_area_entered(_who: Node) -> void:
	ArgosJuice.hit($Sprite2D)                          # punch visual 0.09 s
	ArgosJuice.flash($Sprite2D, Color(1.0, 0.3, 0.2))  # tinte de daño
	ArgosJuice.hitstop(get_tree())                     # leve 0.05 s, no apila
```

Ejemplo 2 — coleccionable + HUD (tolerancia Node2D/Control):

```gdscript
func _on_pickup_body_entered(body: Node2D) -> void:
	ArgosJuice.pickup(body)            # arco, se apaga y restaura la base
	ArgosJuice.pop($Hud/Counter)       # el contador (Control) hace pop
	score += 1
```

El demo del pack dispara `pop/hit/pickup/shake` en bucle sobre 3 `Polygon2D`
cada ~0.9 s: `python3 tools/argos_juice.py <proj> demo` (o `--fx shake` para
un solo fx). `install` imprime el usage de 2 líneas al terminar.

## Pitfalls (lecciones 4.8 verificadas)

- **El Tween de Godot 3 NO existe**: nada de nodos `Tween` ni
  `interpolate_property()`/`start()`; la API 4.x es `node.create_tween()` +
  `tween_property` con constantes en `Tween.TRANS_*` / `Tween.EASE_*`.
- **No crees tweens en `_process`**: cada `create_tween()` acumula y se come
  el frame. Dispara por evento; para re-disparar guarda el retorno y haz
  `_tw.kill()` antes.
- **Liberar al terminar**: los tweens mueren solos con su nodo (bind), pero no
  dispares sobre un nodo que se libera a mitad del tween; los callbacks del
  pack chequean `is_instance_valid` antes de restaurar.
- **hitstop nunca se apila**: guard por marca de tiempo; llámalo en el frame
  del golpe, no en el del botón. El painel fuerte se pide a mano:
  `ArgosJuice.hitstop(tree, 0.08)`.
- **Límites de tipo**: `flash` solo `CanvasItem`; `fade` solo `CanvasItem`
  (modulate:a) o `GeometryInstance3D` (`transparency`). Otros devuelven `null`
  silencioso: si "no pasa nada", revisa la familia del nodo.
- **shake usa `position`**: para la cámara, envuélvela en un `Node2D` holder o
  aplica sobre un padre; la posición base se restaura exacta al final.

## QA recomendado

1. `install` ya corre `--check-only` (fail-loud). Si tocas el `.gd`, re-verifica:
   `python tools/argos_check.py <proj> res://scripts/argos_juice.gd`.
2. QA visual: `demo` → correr `juice_demo.tscn`. Con ARGOS: `argos_run_play` +
   `argos_runtime_capture` en sesión `qa`; una etiqueta **Observed** exige
   captura, no lectura de código (gameqa §1-2).
3. Hit-stop y timings NO se leen en un PNG: usa el par captura+run (regla de
   oro §10) o grabación a paso fijo (`tools/argos_record.py`).
4. A/B una sola propiedad por tanda sobre el mismo evento capturado (§5):
   p. ej. `strength` 4/6/9 en `shake`, mismo frame del golpe.
5. Repite cada acción dos veces (frío/caliente, §6 Q12) antes de dar por bueno
   un feel; el primer uso puede colgar un frame.

## Límites conocidos

- `hitstop` no está en `--fx` del demo (se dispara junto a `hit`).
- `install` no toca `project.godot`; el `class_name` se registra al abrir el
  editor. En proyectos sin editor usa
  `const Juice = preload("res://scripts/argos_juice.gd")`.
- El demo deja `juice_demo.gd` + `juice_demo.tscn` persistentes en el proyecto
  (no son temporales); bórralos si solo querías la librería.
