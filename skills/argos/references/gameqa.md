# gameqa — QA visual de juegos 3D con ARGOS

> **Crédito:** adaptado con permiso de [ndragun92/gamedev-craft](https://github.com/ndragun92/gamedev-craft) (MIT, © 2026 Nemanja Dragun), commit `7a85bc13fb0fb1f7b204b708a34e40b99a67e4a5`. Texto parafraseado al flujo ARGOS; los números técnicos (0.45 s, 0.88, 2:1, 1000÷Hz) son hechos reutilizables del original. Las capturas de ese repo están **fuera** del MIT: no copiarlas; recrear los ejemplos con capturas propias.

## 0. Alcance

Cómo se audita y pule un juego 3D cuando tus manos son ARGOS: escribir → check → editor → captura → visión → iterar. La regla madre: **correr el juego da evidencia más fuerte que leerlo**, y una captura PNG prueba visibilidad, no latencia.

## 1. El loop

Cada cambio es de dos clases: (a) fuente en disco (`.gd`, `.tscn`, `project.godot`) → `argos_fs_scan` + `argos_check`; (b) nodos/props → `argos_action_batch` (≤64 ops, un undo) + `argos_scene_save`. Después de cualquier cambio, **capturar en sesión `qa` antes de declarar un hallazgo "observado"**.

## 2. Etiquetas de evidencia y tiers

- **Observed** = pasó en una captura/run (`argos_capture_scene`, `argos_run_play` + `argos_runtime_capture`). **Traced** = se siguió el código sin correr (`argos_check`, lectura de `.gd`). **Inferred** = paso asumido. **Untested** = sin datos.
- Tiers por lo que le pasa al jugador: **Blocker / High / Medium / Polish**. La confianza se declara aparte del tier: *la prueba débil no baja el tier*.
- Nunca inventar reacciones/mediciones de jugador; sin datos → Untested.

## 3. Checklist de captura

Fijar **pose, cámara, tiempo, seed y exposición** (diagnóstico comparable). Sesión PNG en `.argos/captures/<session>/` sin pisar archivos. Registrar build, ruta y condiciones de la máquina junto a la captura. Para A/B: misma cámara, mismos settings, mismo input.

## 4. Las 15 preguntas de playtest que una captura puede responder

(de `docs/lessons.md` de gamedev-craft, filtradas)

| # | Pregunta | Cómo se comprueba con ARGOS |
|---|---|---|
| Q2 | ¿Lo que parece sólido es sólido? | captura + `argos_check` del collider |
| Q7 | ¿Un promedio suave esconde una parada visible? | grabación a paso fijo (`argos_record.py`) |
| Q12 | ¿El primer uso de un efecto cuelga? | repetir la acción dos veces en dos grabaciones (frío/caliente) |
| Q15 | ¿El estado difícil se reproduce desde arranque limpio? | `argos_run_play` + `argos_runtime_capture` |
| Q17 | ¿Se puede predecir el peligro con el atacante tras terreno? | captura del telegraph |
| Q18 | ¿Jinete y plataforma se dibujan en el mismo instante? | PNG a paso fijo del frame en cuestión |
| Q20 | ¿El bloom no borra la acción ni sus bordes? | captura con glow del preset activo |
| Q23 | ¿La escenografía está anclada al suelo al rodearla? | captura de cámara girando (sesión) |
| Q27 | ¿En escena oscura el contraste esencial se lee? | preset **night** como backdrop |
| Q32 | ¿El borde caminable hace lo que debe? | captura del step-up |
| Q35 | ¿Cuál etiqueta sobrevive al hacinamiento? | A/B sobre el mismo evento |
| Q45 | ¿Qué rasgo visual sobrevive la implementación barata a distancia de juego? | captura a escala real de juego |
| Q49 | ¿La pose de referencia se lee tras deformar? | captura a distancia de juego |
| Q55 | ¿El pacing se lee en pantalla real con cámara en movimiento? | rt-capture en movimiento |
| Q57 | ¿La recuperación de calidad oscila? | secuencia PNG a paso fijo |

Lo que exige jugador humano (loot, coop, audio, onboarding) se marca **Untested** si ARGOS no lo produce.

## 5. Iluminación y legibilidad

- Partir de preset: `python tools/argos_lighting.py <proj> env --preset day|sunset|interior|night` y `lookdev` para la escena de guías.
- Validar con la **regla de las 3 guías**: esfera oscura con forma, blanca sin clipping, espejo reflejando el cielo. Cada preset env es el backdrop de un test A/B.
- **Un significado por color**: reservar un color de peligro y uno de objetivo; marcas de peligro **sobre** los efectos y **debajo** de los personajes. Tonemap neutral/exposición 1.0 con umbral de bloom alto (~0.88). Rim-light en bordes que se deben rastrear (ojos del enemigo); hazards con tratamiento de superficie propio.
- A/B: 2-3 alternativas sobre el **mismo** evento capturado, variando **una** propiedad; decidir sobre fondo gris, claro y oscuro.
- Recuerda: los presets de `argos_lighting.py` se escriben en **sRGB** y el builder los convierte a linear (pow 2.2). Si el cielo sale "lavado", revisa ese espacio de color antes de mover números.

## 6. Perf y stutters

- `ms/frame = 1000 ÷ Hz`. Reportar **mediana, p95, p99, peor intervalo, racha de misses** — un pico en 100 puede escapar al p99 nearest-rank.
- Hitches de primer uso: **misma acción dos veces** + arranque frío; warm-up detrás del título.
- Evidencia: `argos_record.py` a paso fijo (secuencia PNG lossless). Las capturas estáticas **no** miden timing.

## 7. Movimiento y salto (feel verificable)

- Separar: posición autoritativa (reglas), shape de colisión, pose mostrada, cámara — y quién actualiza cada una.
- Del feel deseado: `gravedad = 2·altura ÷ apex²`, `velocidad = gravedad · apex`. Partida ~0.36 s al apex; coyote ~0.1 s; jump buffer ~0.13 s; release temprano conserva ~45 % de la velocidad ascendente.
- Cámara: seguimiento exponencial `1 − e^(−rate·dt)` (invariante al frame rate).
- QA: PNG a paso fijo del **último paso con soporte y el primero sin él**; jinete+plataforma+cámara en el mismo instante.

## 8. Combate legible

- Wind-up mínimo: ~0.45 s enemigos normales, ~0.9 s bosses; trackear al objetivo la primera mitad y luego commit. El telegraph se rellena **exacto hasta el frame del golpe**.
- Tokens simultáneos: ~2-3 melee + 1 ranged por jugador, ~0.3 s entre arranques.
- Hit-stop: 0.04-0.05 s leve, 0.075-0.09 fuerte, 0.12 kill (nunca sumar).
- En la captura de una derrota marcar: primer cue perceptible → lock → primer daño → último daño → recuperación → siguiente respuesta legal.

## 9. Scoping del demo

El demo se define con **un verbo y una consecuencia** ("recoge y llega" es testable; "explora un mundo rico" aún no). El slice mínimo trae incertidumbre, una acción, consecuencias legibles y una forma de reintentar. Primera sesión marcada: primera elección, primera consecuencia, primera recuperación, primer repeat voluntario. **Calidad final, alcance estrecho**: los primeros ~15 min a barra final antes de sumar amplitud. Cada feature llega con su jump-to-state y su check.

## 10. Roles: ARGOS como visual lead

Un solo responsable de la experiencia, la integración y la decisión de parar. Cola de tareas con **owner, dependencia, resultado esperado y evidencia**. Brief por tarea (8 campos): objetivo del jugador, cambios permitidos, restricciones, versión de input, test de aceptación, condición de parada, dependencia, dueño/paths. El worker devuelve: paths tocados, pasos de reproducción, evidencia, incertidumbres. Review: **antes/después con la misma cámara, settings e input** (capturas ARGOS idénticas). Regla de oro: un aviso visible en el render pero que llega tras cerrar la ventana de esquive **falla en juego** — captura estática + run, siempre el par.

## 11. Formato de informe

Veredicto + blockers → hallazgos numerados con *Observed/Traced/Inferred*, causa, siguiente movimiento y **pass condition** → cobertura y fortalezas → roadmap → **una tarea lista-para-usar** para el siguiente ciclo.
