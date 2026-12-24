# argos_ui — HUD y menús legibles (Godot 4.8)

`tools/argos_ui.py` genera escenas de UI listas para instanciar, con el
mismo patrón que `argos_lighting.py`: presets como datos + builder GDScript
temporal (`.argos_ui_cfg.json` / `.argos_ui_build.gd`) corrido headless;
`ResourceSaver` escribe el `.tscn` — nunca se edita un `.tscn` a mano.
Salida JSON `{ok, out, preset}`.

## Qué encapsula

- **Anchors/offsets**: asignación directa de `anchor_*` y `offset_*`
  (nada de `set_anchors_preset`, que resetea offsets). Layout calibrado
  para 1600x900 con margen 24-32: nada queda cortado.
- **Containers**: HBox (corazones), VBox (título+botones), PanelContainer
  (panel centrado con StyleBoxFlat oscuro semitransparente).
- **Theme**: `theme_override_font_sizes/font_size` (>= 24),
  `theme_override_constants/outline_size` (outline negro 6-8) y colores
  como `Color` **directas** — la UI NO convierte sRGB->linear (a
  diferencia de presets 3D; verificado: se guarda `Color(1, 1, 1, 1)`).
- **Focus**: botones con `focus_mode` default (FOCUS_ALL) y neighbors
  declarados: vertical `NodePath("../Hermano")`, laterales `NodePath(".")`
  — el menú se recorre solo arriba/abajo.
- **Nombres únicos**: nodos clave llevan `unique_name_in_owner`, accesible
  como `%Score`, `%Hearts`, `%Jugar`, etc.

## Presets

| Comando | Preset | Salida por defecto | Estructura |
| --- | --- | --- | --- |
| `hud` | `minimal` | `res://ui/hud_minimal.tscn` | CanvasLayer `HUD_minimal` + Label `Marker` "◆ 00" sup-izq |
| `hud` | `score` | `res://ui/hud_score.tscn` | CanvasLayer `HUD_score` + Label `Score` "PUNTOS 0" grande centrado arriba |
| `hud` | `hearts` | `res://ui/hud_hearts.tscn` | CanvasLayer `HUD_hearts` + HBox `Hearts` con 5 Labels `♥`/`♡` (3 llenos) + Label `LivesText` "VIDAS" |
| `menu` | `title` | `res://ui/menu_title.tscn` | Control full-rect `Menu_title` + Backdrop + Panel centrado + "MI JUEGO" + Jugar/Opciones/Salir |
| `menu` | `pause` | `res://ui/menu_pause.tscn` | Ídem `Menu_pause` + "PAUSA" + Reanudar/Reiniciar/Salir |
| `demo` | — | `res://ui_demo.tscn` | CanvasLayer `UI_Demo` con HUD score + menú title superpuesto (para captura única) |

Botones: mínimo 280x48, `custom_minimum_size`, fuente 28. Paneles:
760x620 (title) / 640x520 (pause), anchors 0.5 + offsets simétricos.

```bash
python3 tools/argos_ui.py <proj> hud --preset score
python3 tools/argos_ui.py <proj> menu --preset pause --out res://ui/mi_menu.tscn
```

## Cómo cargar y tocar

```gdscript
# HUD: como hijo de la escena de juego (CanvasLayer ya incluido).
var hud = load("res://ui/hud_score.tscn").instantiate()
add_child(hud)
hud.get_node("%Score").text = "PUNTOS 42"

# Corazones: Heart1..Heart5 son hermanos dentro de %Hearts.
var hearts = load("res://ui/hud_hearts.tscn").instantiate()
add_child(hearts)
for i in range(5):
    hearts.get_node("%Hearts/Heart%d" % (i + 1)).text = "♥" if i < vidas else "♡"

# Menú: añádelo para pausar, quítalo para reanudar (root STOP = modal).
var menu = load("res://ui/menu_pause.tscn").instantiate()
add_child(menu)
menu.get_node("%Reanudar").pressed.connect(_reanudar)
menu.get_node("%Salir").pressed.connect(func(): get_tree().quit())
```

## Pitfalls (verificados contra 4.8-stable)

- **anchors_preset vs offsets**: `set_anchors_preset()` con
  `keep_offsets=false` (default) PISA los offsets; si mezclas preset +
  posición obtienes layouts que "se mueven solos". El builder asigna
  `anchor_*`/`offset_*` a mano — haz igual al retocar.
- **mouse_filter**: el menú root usa STOP (modal: bloquea clicks al
  juego); Backdrop y labels usan IGNORE. Un Panel/PanelContainer default
  es STOP: si quieres click-through detrás de un panel, cámbialo a
  IGNORE o te comes la entrada del juego.
- **Escalado**: el layout está calibrado a 1600x900. Con
  `canvas_items` stretch (default) los anchors mantienen esquinas y
  centrado; con `disabled` y ventanas menores, títulos de 72px pueden
  no caber — baja `title_size` o escala el panel.
- **Glifos**: `♥/♡/◆` NO existen en la fuente por defecto (Open Sans
  SemiBold, `fallbacks=0`): saldrían tofu. El builder aplica un
  `SystemFont` (DejaVu Sans / Noto Sans Symbols 2...) como override en
  labels con símbolos. Si tu máquina/distribución no los tiene, esas
  líneas se ven tofu.
- **Colores theme**: van directos, sin pow 2.2 — solo lo 3D convierte.
- **Headless cuelga si el builder tiene error de script**: un SCRIPT
  ERROR aborta `_init` y `quit()` nunca corre; el runner mata por
  `--timeout`. Si un build "no termina", sintaxis del builder, no
  captura.
- **ResourceSaver no crea directorios**: el lado Python pre-crea
  `res://ui/` antes de lanzar godot.

## QA

1. `python3 tools/argos_ui.py <proj> demo` y revisa el JSON `{ok: true}`.
2. Editor ARGOS windowed + `argos_fs_scan`, abre `res://ui_demo.tscn` y
   captura con `argos_capture_editor_2d` (PNG a `.argos/captures/`); o
   `argos_run_play` + `argos_runtime_capture` si quieres input real.
3. Mira el PNG: score arriba legible (outline), panel centrado con
   botones dentro, corazones rojos con contorno. **No confíes en que se
   ve antes de capturar** — dos rondas de captura son lo normal.
4. Smoke sin editor: cargar headless e instanciar (`load(...).instantiate()`
   + `has_node("%Score")`) prueba el .tscn sin abrir nada (lo hace
   `tools/test_ui.py` en su suite de smoke).

Regresión: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tools/test_ui.py`
(29 tests: tablas, builder, argparse; smoke godot se salta si no hay binario).
