# Web con threads (multi-hilo) — verificación real, de punta a punta

Godot 4.7.2. Un export «threads» solo corre multi-hilo si las TRES capas están bien: plantilla threads usada en el export, headers COOP/COEP en el servidor, y el navegador cargando los archivos NUEVOS (caché). Esta receta verifica cada capa sin adivinar.

## Las piezas (qué es cada cosa)

- **Plantilla**: `%APPDATA%/Godot/export_templates/<ver>/web_release.zip` = threads; `web_nothreads_release.zip` = sin. El preset la elige con `variant/thread_support` (1 línea en `export_presets.cfg`; el flip NO re-exporta solo — hay que re-exportar).
- **En 4.7.2 NO hay `index.worker.js` separado**: el worker pthread se crea desde el propio `index.js` (`new Worker(_scriptName, {name:"em-pthread"})`, vía `PThread.initMainThread` → `allocateUnusedWorker()` × `emscriptenPoolSize` — el pool se pre-crea en el init del módulo, NO es lazy).
- **Identidad del build sin ejecutar**: `index.js` del build vs el del zip de la plantilla → byte-idénticos. Chequeo barato: `grep -c pthread` / `em-pthread` en el js — el threads los tiene decenas (pthread, PThread, threadPoolSize); el nothreads, cero.
- **`GODOT_CONFIG` del `index.html` NO lleva campo `threads`** (no lo busques): lleva `emscriptenPoolSize` (8) y `godotPoolSize` (4). El gate real es template + headers.
- **Headers**: `Cross-Origin-Opener-Policy: same-origin` + `Cross-Origin-Embedder-Policy: require-corp` en todas las respuestas (página y assets). Sin `crossOriginIsolated` no hay `SharedArrayBuffer` y el build threads no arranca o queda degradado.

## Verificación en runtime (en orden)

1. **Caché limpia PRIMERO** (si el servidor sirve js/wasm `immutable`, el navegador cargaría el build ANTERIOR): por CDP `Network.enable` + `Network.clearBrowserCache` antes de navegar. Si el print dice «single-threaded» cuando esperas threads → sospecha la caché antes que nada.
2. **Print del motor**: consola `Build configuration: Emscripten X, multi-threaded, …` — fiable CON archivos frescos (viene de `has_feature("threads")` del runtime).
3. **Prueba definitiva — hookear `Worker` antes de que cargue la página** (`Page.addScriptToEvaluateOnNewDocument`, y luego navegar):

   ```js
   window.__workers=[]; window.__wcount=0;
   (function(){var _W=window.Worker;
     function W(u,o){window.__wcount++;
       window.__workers.push(String(u).slice(0,80)+(o&&o.name?(' name='+o.name):''));
       return new _W(u,o);}
     W.prototype=_W.prototype; window.Worker=W;})();
   ```

   Con threads: `__wcount` = `emscriptenPoolSize` (8) y las URLs son `<base>/index.js name=em-pthread`. **0 workers con archivos frescos = threads NO activo.**
4. **`/json/list` de CDP no es fiable para ver los pthread workers** — no lo uses como prueba; el hook del punto 3 es la evidencia.
5. Señales de apoyo (necesarias, no suficientes): `crossOriginIsolated === true`, `typeof SharedArrayBuffer === 'function'`.

## Pitfalls

- Re-exportar un build cambia `index.js` + `index.wasm`: **regenerar los comprimidos** (`brotli -f -k -q 11 index.wasm` + `gzip -f -9 -k index.wasm`) o el servidor sirve el `.br`/`.gz` viejo con el js nuevo — mezcla fatal de compilaciones.
- `thread_support=true` sin COOP/COEP = no arranca/degrada; COOP/COEP sin template threads = no hace nada. Verifica las tres capas por separado.
- Al servir tras un túnel/CDN (infra que no controlas), confirma los headers de RESPUESTA reales antes de prometer threads.
