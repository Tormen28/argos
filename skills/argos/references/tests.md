# tests — suite GDScript headless sin GUT (ARGOS)

> Pack: `tools/argos_tests.py` (+ `tools/test_tests.py`). Patrón SceneTree tomado
> de `bsk-godot/ag-godot-gdscript-headless-testing` (ver esa skill para awaits,
> timers y señales). Probado con Godot 4.8 headless en esta máquina.

## 0. Por qué un runner propio

- `tools/argos_gut.py` corre GUT 9.x, pero GUT es un addon externo: solo sirve a
  proyectos que ya lo traen instalado. Este pack es **autocontenido**: el runner
  es un único `.gd` que vive en el propio proyecto (`res://tests/run_tests.gd`)
  — cero dependencias, cero addons, cualquier Godot 4.x headless (filosofía del
  dueño: todo dentro).
- Motivación de fondo: **`godot --headless` puede terminar con exit 0 aunque
  fallen aserciones, salten errores de runtime o no se recolecte ni un test.**
  El exit de godot NO es un veredicto; el resumen que imprime el runner sí.

## 1. Estructura de un test

```gdscript
# res://tests/test_algo.gd
extends RefCounted

func test_algo() -> bool:
    var v := compute(2)
    assert(v == 4, "compute(2) debe dar 4, dio %s" % str(v))
    return true          # SIEMPRE la última línea
```

- Archivo `test_*.gd`, `extends RefCounted` (sin nodos, sin escena, sin `.tscn`).
- Cada `func test_*() -> bool`: aserciones con `assert(cond, "mensaje")`.
- **La última línea es `return true`.** Un `assert` fallido aborta solo esa
  función: `call()` devuelve el valor por defecto (`false`) y el runner lo
  cuenta como FAIL — sin saltos silenciosos ni proceso colgado. Un error de
  runtime (p. ej. método sobre null) corre la misma suerte.
- Nunca un `assert` suelto **dentro del runner mismo**: abortaría
  `_initialize()` antes del `quit()` y el proceso quedaría colgado hasta el
  timeout. La aserción va en el test, protegida por el patrón `-> bool`.

## 2. El runner (res://tests/run_tests.gd)

- `extends SceneTree`, todo en `_initialize()` (corre antes del primer frame;
  no requiere escena principal).
- Descubre `res://tests/` con `DirAccess` filtrando el patrón (default
  `test_*.gd`), ordena, hace `load()` + `.new()` de cada script y llama a sus
  métodos `test_*` de `get_script_method_list()`.
- Cuenta `passed`/`failed` él mismo, imprime `PASS/FAIL <archivo>.<test>`, una
  línea final `ARGOS_TESTS {json}` y sale con `quit(0 if ok else 1)`.
- **0 tests recolectados = ROJO**: una suite ausente no es verde (misma regla
  fail-loud que `argos_gut.py` LOW-4).
- Un script que no carga (parse error) o sin funciones `test_*` = FAIL, no skip:
  un archivo que matchea el patrón pero no es test rompe el verde a propósito.

## 3. Ejecución y wiring a CI

    python tools/argos_tests.py scaffold <proj>        # una vez (idempotente)
    python tools/argos_tests.py run <proj> [--pattern test_*.gd]

- `run` lanza `godot --headless --path <proj> --script res://tests/run_tests.gd`
  con `--timeout` (default 60 s) y **decide su propio exit 0/1 a partir del
  resumen parseado**, no del exit de godot: exit 0 de godot con fallos en
  `ARGOS_TESTS` sigue siendo ROJO; y al revés, resumen verde con exit ≠ 0
  también se marca ROJO (no se fía de ninguna dirección sola).
- Contrato de CI: stdout termina en una línea
  `{"ok":…,"total":…,"passed":…,"failed":…,"failures":[…]}`; la salida cruda de
  godot va a stderr como log humano (`ARGOS_QUIET=1` la silencia). Un paso de CI
  solo necesita `run` y su exit code; sin parseo extra en el YAML.
- Checkout fresco con `class_name` o recursos importados: correr antes
  `godot --headless --path <proj> --import` (el cache `.godot/` no se versiona).
  Para tests de lógica pura como los del scaffold no hace falta.

## 4. Pitfalls

- **Exit 0 mintiendo** → cubierto dos veces: el runner llama `quit(1)` él
  mismo, y además el tool decide por el resumen (el exit de godot nunca basta).
- **`assert` fallido aborta la función, no el proceso** → patrón `-> bool` +
  `return true`: el default de una función bool abortada es `false`, y
  `call()` lo entrega al runner como FAIL.
- **0 tests = falso verde** → el runner imprime FAIL y `verdict()` lo marca
  ROJO aunque el JSON dijera ok.
- **`await` que nunca llega** → cuelga el runner hasta el `--timeout` del tool
  (o el `timeout-minutes` del CI). Para timers/señales: `await process_frame`
  primero (en `_initialize()` root aún no está en tree); patrón 2 de la skill
  bsk-godot headless-testing.
- **stdout vs stderr** → `print()` (PASS/FAIL + `ARGOS_TESTS`) va a stdout;
  `push_error`/`SCRIPT ERROR` a stderr. El tool combina ambos antes de parsear.
- **Patrón demasiado ancho** (p. ej. `*.gd`) intentaría instanciar el propio
  runner como test; quédate con `test_*.gd`. El patrón filtra archivos, no
  nombres de funciones.
- **Estado compartido** → cada archivo se instancia una vez y sus tests corren
  en orden alfabético; los tests no deben depender del orden ni mutar autoloads
  sin restaurarlos.
