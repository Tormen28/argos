# save — ArgosSave: guardado con slots, autosave y settings

`tools/argos_save.py` NO construye recursos: GENERA el autoload `res://autoload/argos_save.gd` y lo registra como `ArgosSave` en `project.godot` (cirugía de texto idempotente: si ya hay un `ArgosSave=` en `[autoload]` no lo toca ni duplica; dos installs dejan el archivo byte-idéntico). Regenerar reescribe el script: no editar a mano los cambios que el generador pueda pisar.

## 1. Instalar y verificar

```bash
python tools/argos_save.py <proj> install --mode slots|autosave|settings [--encrypted]
python tools/argos_save.py <proj> probe        # QA headless, sin editores
```

- `install` responde `{ok, autoload:"ArgosSave", script:"res://autoload/argos_save.gd", mode, encrypted, registered}`.
- `probe` escribe `res://.argos_save_probe.gd` (SceneTree), instancia el autoload con `preload(...).new()`, ejecuta `save_slot(1) -> load_slot(1) == original -> list_slots -> delete_slot(1)`, imprime `ARGOS_SAVE_PROBE {"ok": true, "mode": ..., "encrypted": ..., "slot": 1, "roundtrip": true, "listed": true, "deleted": true}` y limpia el temporal. Exit 0 solo si todo dio true; `user://` funciona headless, verificado.

`mode` solo decide el bloque extra: `autosave` añade `autosave()` + señal `autosaved(slot)`. La API de slots y settings se genera SIEMPRE (slots = intención de saves manuales, settings = solo opciones).

## 2. API

| Llamada (desde cualquier script) | Devuelve | Comentario |
|---|---|---|
| `ArgosSave.save_slot(n, dict)` | `bool` | `false` si falló la escritura: avísale al jugador, no sigas como si nada. |
| `ArgosSave.load_slot(n)` | `Dictionary` | `{}` si no existe, es ilegible o viene de una build más nueva. |
| `ArgosSave.has_slot(n)` | `bool` | cierto también si solo queda el `.bak` de un crash. |
| `ArgosSave.delete_slot(n)` | `bool` | limpia `slot_<n>.cfg`, `.tmp` y `.bak`. |
| `ArgosSave.list_slots()` | `Array[int]` | escanea `user://argos_save/`, solo archivos `slot_<n>.cfg`. |
| `ArgosSave.save_settings(dict)` / `load_settings()` | `bool` / `Dictionary` | `user://argos_save/settings.cfg`. |
| `ArgosSave.autosave(dict, slot=0)` | `bool` | solo modo `autosave`; emite `autosaved(slot)`. |

Formato: `user://argos_save/slot_<n>.cfg` (ConfigFile: secciones `meta.version` y `data.payload`). Escritura atómica: `.tmp` → anterior a `.bak` → rename. Un crash deja el save viejo o el nuevo, nunca uno a medias; si el principal queda corrupto, `_read_cfg` reintenta con el `.bak`.

## 3. Ejemplo: capturar datos planos, reconstruir al cargar

```gdscript
# guardar en una FRONTERA SEGURA (checkpoint / fin de nivel), nunca en mitad
# de una acción. Modo slots: save_slot(1, {...}); modo autosave: autosave({...})
ArgosSave.save_slot(1, {
    "pos": [player.position.x, player.position.y],
    "hp": player.hp,
    "items": inventory.to_array(),        # ids + counts, no nodos Item
    "flags": {"met_guard": world.met_guard},
    "seed": world.seed,                    # lo procedural se REGENERA, no se guarda
})

# cargar: reconstruye objetos desde los datos, nunca al revés
var data := ArgosSave.load_slot(1)
if data.is_empty():
    _new_game()
    return
player.hp = data.get("hp", 3)
player.position = Vector2(data["pos"][0], data["pos"][1])
world.met_guard = data["flags"].get("met_guard", false)
```

Settings: `ArgosSave.save_settings({"volume": 0.8, "fullscreen": false})` al salir del menú; `load_settings()` (vacío = defaults) en `_ready` de tu menú.

## 4. Versionado de saves (SAVE_VERSION)

Cada `.cfg` lleva `meta/version`. Cuando cambies QUÉ/CÓMO se guarda: bump de `SAVE_VERSION` en el autoload generado y añade la rama `v -> v+1` en `_migrate()` (el esqueleto con ejemplo comentado ya está dentro). Los saves viejos se migran AL LEER en pasos puros y en orden; los de una build más nueva se rechazan (`{}` + warning: hacia atrás no se adivina).

```gdscript
const SAVE_VERSION := 2   # era 1

match v:                    # dentro de _migrate()
    1:
        data["dificultad"] = data.get("dificultad", "normal")  # 1 -> 2
```

Reglas: migra en pasos pequeños y puros; cada campo nuevo con default para los viejos; nunca reescribas el pasado.

## 5. Cifrado: OFUSCACIÓN, no seguridad

`--encrypted` usa `ConfigFile.save_encrypted_pass/load_encrypted_pass` con `_PASSPHRASE := "argos-save-v1-<modo>"` — la clave vive en texto plano DENTRO del autoload y por tanto del binario exportado. Evita miradas y edits casuales; un jugador determinado la extrae en minutos. El cliente es del jugador: no guardes secretos ni datos sensibles, y jamás trates un save local como autoridad (mucho menos en multiplayer). Los `.cfg` solo se leen con el mismo `ENCRYPTED` con que se escribieron: alternar la const a mano tras un cambio deja los viejos como `{}`. Cambiar `_PASSPHRASE` (o regenerar con otro `--mode`) invalida igualmente los cifrados anteriores.

## 6. Qué NO guardar

- **Nodes, Objects, Resources, NodePaths, Callables**: el save queda atado a la estructura de la escena (renombrar un nodo rompe todo) y cargar objetos puede ejecutar script embebido. Datos planos + reconstrucción.
- **Lo procedural entero**: guarda la `seed` y regenera el mundo.
- **Referencias a escena/recursos con rutas frágiles**: prefiere ids estables que tú resuelves.
- **Binarios grandes** (screenshots, audio): archivos aparte en `user://`, no dentro del `.cfg`.

## 7. QA automatizable (gate)

```bash
python tools/argos_save.py <proj> install --mode autosave --encrypted
python tools/argos_save.py <proj> probe          # exigir "ok": true
python tools/argos_check.py <proj> res://autoload/argos_save.gd   # --check-only
ARGOS_SAVE_SMOKE=1 python tools/test_save.py     # cirugía de project.godot + smoke godot
```

El gate mínimo de un cambio de guardado: `probe` ok:true + `argos_check` limpio. `tools/test_save.py` (unittest puro) valida sin Godot: registro `[autoload]` con/sin sección previa, idempotencia doble-install, plantilla por modo; el smoke instala y sondea slots/autosave-cifrado/settings.

## 8. Límites

- `install` SOBREESCRIBE `res://autoload/argos_save.gd`: tus ediciones manuales (nuevas migraciones, defaults) se pierden al regenerar — reaplicalas o edita el generador.
- Si `[autoload]` ya tiene `ArgosSave=` apuntando a OTRO script, `install` no lo cambia (no duplica): revisa `project.godot` a mano.
- `probe` usa el slot 1 REAL del proyecto y lo borra al terminar; `settings.cfg` no lo toca. Si ese slot guarda datos que importan, cópialos antes de sondear.
- Un slot que quedó solo como `.bak` no aparece en `list_slots()` (pero `load_slot()` sí lo recupera).
- `delete_slot` no migra nada: borrar es borrar. Y `--encrypted` es ofuscación (§5), no una barrera real.
