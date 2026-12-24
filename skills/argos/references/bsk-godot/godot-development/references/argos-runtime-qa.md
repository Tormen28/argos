# QA del runtime en vivo vía ARGOS (capturas del juego)

Cuándo: hay que verificar UI/gameplay de un juego Godot CORRIENDO sin depender de la ventana ni de screen-grabs del SO (la ventana está tapada, o el dueño tiene su propia partida abierta).

## Herramientas

- `mcp__argos__argos_runtime_info` — prueba de vida: fps, escena activa, tamaño de ventana.
- `mcp__argos__argos_runtime_capture` — PNG del frame REAL del juego (framebuffer propio).
- El portal ARGOS de este host vive en la skill `godot-argos`; el runtime solo existe en builds debug/dev o con `--argos` — los exports release no abren puertos.

## Reglas verificadas

- La captura sale del framebuffer del juego ⇒ **funciona aunque la ventana esté tapada por otras**. Los screen-grab del SO ahí fallan: `SetForegroundWindow` puede estar bloqueado y `PrintWindow` devuelve un frame viejo/gris.
- **Una sola instancia atiende el runtime** (el proyecto escucha en `ws://127.0.0.1:9091`): si el dueño tiene SU partida abierta, la captura muestra la sesión DEL DUEÑO — no la leas como tu corrida de prueba; y tu segunda instancia no atenderá el portal.
- Los `mcp__argos__*` son **tools locales para `tool_call`: una por invocación** (no se batchean entre sí ni con otras tools).

## Liveness de un render 3D (¿modelo vivo o imagen fija?)

Una captura estática no lo distingue. Receta:

1. Dos capturas del mismo estado con `wait_frames` distintos (p. ej. 2 y ~45) → `a.png`, `b.png`.
2. Diff con PIL+numpy: `d = np.abs(np.asarray(a, int) - np.asarray(b, int))`; cuenta píxeles con `d.max(axis=-1) > umbral` (~24).
3. Regiones: la zona del modelo 3D debe cambiar (Idle animando); incluye una región de CONTROL fija (rótulo, marco) — debe dar ≈ 0, para no confundir un cambio de pantalla con animación.

Interpretación: modelo animando ⇒ su región cambia y el control queda en ~0; imagen fija ⇒ ambas ~0.
