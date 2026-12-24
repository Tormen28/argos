# ai — Enemigos FSM con telegraphs calibrados (argos_ai)

> `python3 tools/argos_ai.py <proj> enemy --preset chaser|melee|ranged`
> genera GDScript FSM puro sobre CharacterBody3D (sin dependencias de escena)
> + `.tscn` empaquetada por builder headless (ResourceSaver, nunca a mano).
> Números desde `gameqa.md` §8.

## 1. Qué genera

| Preset | Rol | speed | detect | attack | windup | recover | hit_radius |
|---|---|---|---|---|---|---|---|
| chaser | perseguidor de contacto | 5.5 | 14.0 | 1.5 | **0.45** | 0.5 | 1.9 |
| melee  | alcance de arma        | 4.0 | 10.0 | 2.2 | **0.45** | 0.8 | 2.5 |
| ranged | a distancia, boss-like | 3.0 | 16.0 | 14.0| **0.9**  | 1.2 | 1.6 |

Por enemigo: `res://ai/enemy_<preset>.gd` (FSM) y `res://ai/enemy_<preset>.tscn`
(CharacterBody3D + Collider cápsula + Body con emisión + Label3D "!" oculto).
`demo` arma `res://ai_demo.tscn` (suelo colisionable + 1 melee + 1 chaser);
sin jugador quedan en PATROL y basta para captura.

## 2. API del export

```
speed, detect_range, attack_range, windup_s, recover_s   # gameplay, en metros/segundos
hit_radius    # área efectiva medida desde el punto COMMIT (no desde el jugador)
patrol_speed, patrol_radius                             # ping-pong sobre el eje X del spawn
body_path = NodePath("Body"), telegraph_path = NodePath("Telegraph")  # cues
```

Estados: `enum State { IDLE, PATROL, CHASE, WINDUP, ATTACK, RECOVER }`.
Señales: `hit_landed(target: Node)` y `state_changed(old_state, new_state)`.
En una escena propia reapunta `body_path`/`telegraph_path`; sin esos nodos el
FSM sigue funcionando (solo pierde el cue visual).

## 3. Conectar hit_landed (el juego aplica daño e hit-stop)

```gdscript
# El enemigo NO mata: telegrafía, compromete y emite. El daño vive afuera.
enemy.hit_landed.connect(func(target): target.take_damage(10.0))
# hit-stop en el receptor, gameqa §8: 0.04-0.05 leve, 0.075-0.09 fuerte,
# 0.12 kill — NUNCA sumar encadenados. state_changed.connect(print) para QA.
```

## 4. Cómo lo usa el juego

- El jugador se registra con `add_to_group("player")` en su `_ready`; el FSM
  lo descubre con `get_tree().get_first_node_in_group("player")` — sin
  acoplamiento a ninguna escena de jugador.
- Tokens simultáneos (gameqa §8): **2-3 melee + 1 ranged** por jugador, con
  ~0.3 s entre arranques. El stagger lo decide el spawner (retrasa cada
  `_ready` o el primer WINDUP), no el FSM.
- Ranged es boss-like: trackea la primera mitad del windup y al COMMIT lockea
  la **posición** del jugador; el golpe cae si al frame exacto sigue a
  ≤ hit_radius de ese punto (esquivar = moverse >1.6 m en la segunda mitad).
  Melee/chaser lockean su **propia** posición y golpean a su alrededor.

## 5. Números y por qué (gameqa §8)

- Windup mínimo **0.45 s** normales / **0.9 s** ranged: menos no se lee como
  peligro; más invita a kiting. El tracking cubre solo la primera mitad;
  el COMMIT posterior abre la ventana de esquive real (0.225 / 0.45 s).
- El telegraph se rellena `p = state_time / windup_s` → llega a **1.0
  exacto en el frame del golpe**; `ATTACK` dura 0.08 s de flash y `RECOVER`
  castiga (0.5/0.8/1.2) para que el contragolpe exista.
- CHASE solta con histéresis `detect_range * 1.15`: sin ella, en el borde de
  detección el FSM parpadea CHASE/PATROL.

## 6. Pitfalls (aprendidos en QA real)

- **ChangeState no reentrante**: `_enter_state` jamás transiciona; las
  transiciones viven solo en los `_tick_*` de `_physics_process`. Llamar
  `_change_state` desde `_enter_state` recursiona y duplica transiciones.
- **No `await` en `_physics_process`**: await suspende la llamada mientras
  la física sigue → FSM desincronizado y golpes fuera del frame exacto.
  Timers = `state_time` acumulado (determinista al tick).
- **Telegraph tapado**: el Label3D lleva `billboard = FIXED_Y` y
  `no_depth_test = true` para que ni el giro ni el propio cuerpo lo corten;
  marcas de peligro SOBRE efectos y DEBAJO del personaje, un color reservado
  de peligro (gameqa §5).
- **Material compartido**: la escena comparte su `StandardMaterial3D` entre
  instancias; sin `duplicate()` en `_ready` la emisión de un enemigo encendería
  el telegraph de todos.
- **Suelo del demo**: un MeshInstance3D visual no frena a nadie — el ground
  es `StaticBody3D` + BoxShape3D (sin collider, los enemigos caen al vacío y
  jamás patrullan; lo cazó el runtime probe del test).
- **`look_at()` en builders detached falla silencioso** (ERROR solo a stderr,
  rotación identity en el `.tscn`): usar `look_at_from_position()` y verificar
  la transform leyendo el `.tscn` guardado.
- **char(0) en un `.gd` es compile error** en 4.8 y las llamadas responden
  "Nonexistent function"; el tool y el test revisan NUL antes de escribir.

## 7. QA (capturas y timing)

1. `python3 tools/argos_ai.py <proj> demo` → `ai_demo.tscn`; `argos_run_play`
   + `argos_runtime_capture` (sesión `qa`): los dos enemigos patrullan y el
   "!" nunca aparece sin jugador.
2. Con un jugador de prueba en el grupo `"player"`: captura del telegraph al
   50 % y al 100 % — el relleno debe llegar **lleno exacto al frame del golpe**,
   nunca antes ni después.
3. Timing con `argos_record.py` a paso fijo: el ÚLTIMO frame con relleno
   parcial es el frame anterior al golpe; 0.45 s medidos entre WINDUP y
   `hit_landed` (los runtime probes del test ya lo miden headless).
4. Tras tocar cualquier cosa: `argos_fs_scan` + `argos_check.py <proj>
   res://ai/enemy_<preset>.gd` (exit 0) y `python3 tools/test_ai.py` (21 tests,
   ~8 s). Regenerar: `argos_ai.py <proj> enemy --preset <p>` · `argos_ai.py
   <proj> demo`.
