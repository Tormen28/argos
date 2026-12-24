# QA visual: capturas multi-toma, verificación por píxeles y encuadre ortográfico

Recetas verificadas al iterar el encuadre de un escenario 2.5D (SubViewport dentro de un panel de UI).

## Capturas multi-toma en UNA sola corrida (con ventana)

- Script temporal `extends SceneTree` en `tests/`; instancia la escena principal y espera señales de OBJETO (paneles/gestores no nulos), nunca estados numéricos.
- **Para fotografiar un estado de UI entra por el CAMINO DEL JUGADOR** (el handler interno del botón: `_on_jugar()` + cerrar modales + N frames). Asignar `state`/banderas a mano NO cambia la capa visible: las tomas salen de OTRA pantalla. Síntoma exacto: **N tomas idénticas byte a byte** — compáralas con `md5sum`; idénticas ⇒ no estás fotografiando lo que crees, no «el cambio no se ve».
- Captura por toma: `vp.get_texture().get_image()` (SubViewport directo = recorte limpio del escenario, sin UI encima) **y** `root.get_texture().get_image()` (ventana completa). Guarda con `save_png`; tras cada cambio de cámara/geometría espera varios `process_frame` + `RenderingServer.frame_post_draw`.
- Fuerza `vp.render_target_update_mode = SubViewport.UPDATE_ALWAYS` durante la sesión de tomas (el `UPDATE_WHEN_VISIBLE` de producción no garantiza refresco en tomas encadenadas).
- **Fixture determinista**: si el contenido es aleatorio por corrida (surtidos, rosters), FUERZA un set fijo — y que sea el PEOR CASO del catálogo (los N de mayor extensión). Cambia la palanca en vivo y toma varias fotos del MISMO contenido: la diferencia entre tomas es solo lo que moviste. Sin esto, comparar corridas = comparar contenidos distintos.
- Los temporales de medición/captura se borran al cerrar el trabajo; si el guard de escritura bloquea sobrescribir un temporal ya parcheado, escribe el siguiente con OTRO nombre.
- En scripts de medición, tipa los retornos de `Callable.call()` (`float(x.call(...))`): devuelven Variant y `var y := ...` falla el parseo.

## «¿Está cortado?» se decide por PÍXELES, no por visión

- **Cortado ⟺ píxeles que TOCAN la fila del borde** (p. ej. y=0 del recorte del viewport). Escaneo PIL por ranuras: primer píxel no-fondo por franja → holgura en px; mínimo 0 = corte; ≥ N px = libre. Test binario y definitivo.
- La visión LLM se contradice en esto: en la misma serie de tomas puede decir «completo» con +9 px de holgura y «cortado» con +5 px, o «cortados» donde el escaneo prueba que nada toca el borde. **La visión propone, el píxel decide**; úsala solo como pase suave final sobre la captura completa.
- Pase final SIN exclusiones de color: un filtro que excluye azules (para saltar fondos) puede ocultar partes azules cortadas; repite con «cualquier píxel no-fondo no-oro» antes de declarar libre.
- Medir el RENDER, no solo el modelo: un medidor de vértices sobre el nodo raíz puede subestimar el corte real (hay partes fuera del árbol medido, p. ej. burbujas/efectos colgados de otro nodo). La fuente de verdad es el escaneo de píxeles de la captura.

## Encuadre ortográfico: el muro 1:1 y la palanca de crecer el marco hacia arriba

Contexto: cámara ortográfica fija sobre un escenario; el contenido debe entrar COMPLETO por arriba y mantener su anclaje por abajo (pies/plataforma) sin invadir la UI inferior.

- **Todas las palancas de TRASLACIÓN son 1:1 entre techo y base**: subir/bajar la cámara, mover el contenido en Y o mover el marco en pantalla — ganar N px de aire arriba cuesta N px abajo. Cambiar el pitch también es ~1:1 sobre techo/base (y además altera la banda de suelo visible).
- **La única palanca que rompe el 1:1: crecer el contenedor del viewport HACIA ARRIBA** (`cont.offset_top` negativo, `vp.size.y += h'`, `cam.size` proporcional si es KEEP_HEIGHT) y **compensar la cámara** para devolver la base a su sitio. Con pitch −16° los coeficientes medidos: `ganancia = 0.52·h' + δ_px`, `base = −0.48·h' + δ_px`; fijando la base en +F: `δ_px = F + 0.48·h'` y **`ganancia = F + h'`**. (Los 0.52/0.48 dependen del pitch: derívalos o calíbralos con una toma de prueba.)
- **Con `transparent_bg = true` el «vacío» del escenario es transparente**: el marco puede extenderse sobre el encabezado sin tapar el título (se ve a través); lo que sí pisa es el contenido OPACO (personajes altos). Si algo alto asoma en la zona del encabezado, dale `z_index` mayor al contenedor del encabezado para que texto/botones pinten ENCIMA.
- **La info anclada al pie** de una carta (`PRESET_BOTTOM_WIDE` + `offset_top`/`offset_bottom`) baja N px sumando N a ambos offsets: es la forma de comprar presupuesto para la base (F) sin rediseñar la carta — y conserva el aire info↔base si bajas base e info juntas.
- Presupuesta ANTES de implementar: `F` máximo = espacio libre hasta la primera fila de UI inferior; `h'` máximo = espacio hasta donde llega el contenido alto (con transparencia, el encabezado no bloquea). Con ambos queda `ganancia = F + h'` — compárala con el corte del peor caso del catálogo.
- Validación de cierre: tomas con el peor caso forzado (imprime la holgura mínima por ranura) + captura REAL con roll aleatorio + batería de smokes + visión como pase suave.
