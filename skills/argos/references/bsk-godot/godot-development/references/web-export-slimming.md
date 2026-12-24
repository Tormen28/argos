# Web export: qué viaja de verdad y cómo adelgazarlo

Recetas verificadas adelgazando un build Godot 4.7 web real (descarga de 1ª visita: ~430 MB → 237 MB → ~97 MB). El orden importa: primero MEDIR, después RECORTAR, después COMPRIMIR.

## 1. Medir uso en runtime antes de recortar

- Instrumentación temporal: prints `[USE]`/`[USEX]` en cada punto de carga real (texturas, props, audio, FX, modelos, UI) y correr TRES veces: boot completo, arnés que instancie todas las variantes (cuerpos/clases), y una corrida larga del juego real. La unión = lo usado.
- Recortar solo lo que no aparece en ninguna corrida; re-verificar el keep-list contra la corrida MÁS LARGA (faltantes del keep = 0).
- Revertir la instrumentación al cerrar (grep de los marcadores = 0) — el árbol del dueño queda limpio.

## 2. El .pck del export ya lleva los assets importados

- El `.pck` del export contiene las formas IMPORTADAS de todo lo que pasa el filtro del preset: `.ctex` (texturas), `.sample` (audio), `.scn` (modelos). El runtime carga **ResourceLoader-primero** → en la web lee de ahí; los CRUDOS duplicados en los chunks de assets son peso muerto.
- Solo lo EXCLUIDO de la importación (`.gdignore`, p. ej. addons de packs 3D) necesita chunks crudos.
- **Prueba obligatoria antes de quitar**: construir los chunks «solo lo crudo-necesario» y correr el E2E completo — el juego debe cargar logo/retratos/menú/audio con 0 avisos de assets. Y sonda de ruta para lo dudoso (audio): print temporal en la rama ResourceLoader vs la cruda (`[PATHRES]`/`[PATHRAW]`) + boot headless + revertir. Caso real: música y efectos iban por ResourceLoader aunque el WAV crudo existiera.

### Listar el contenido real de un .pck (método motor, no parseo binario)

Proyecto vacío temporal + script `list_pck.gd`:

```gdscript
extends SceneTree
func _initialize() -> void:
	var ok := ProjectSettings.load_resource_pack("<RUTA_ABSOLUTA>.pck", false)
	print("PCK_LOAD ", ok)
	for f in _scan("res://", 0):
		var fa := FileAccess.open(f, FileAccess.READ)
		var sz := 0
		if fa != null:
			sz = fa.get_length()
			fa.close()
		print("PCKFILE\t", sz, "\t", f)
	quit()

func _scan(path: String, depth: int) -> Array:
	var out: Array = []
	if depth > 6:
		return out
	var d := DirAccess.open(path)
	if d == null:
		return out
	d.list_dir_begin()
	var f := d.get_next()
	while f != "":
		if d.current_is_dir():
			out.append_array(_scan(path.path_join(f), depth + 1))
		else:
			out.append(path.path_join(f))
		f = d.get_next()
	d.list_dir_end()
	return out
```

`<godot_console> --headless --path <proyecto_temp> --script res://list_pck.gd` → agregar por carpeta en Python. (El parseo binario directo es posible — índice al FINAL del archivo, entradas `[len][path][off u64][size u64][md5 16][flags]` — pero se desincroniza fácil; el motor no.)

## 3. Brotli sobre los chunks (el último tramo grande)

- Medido: chunks con GLB → **~30%** (`brotli -q 9`, ~10 s por archivo de 33 MB); PNG → 99%; `.pck` de `.ctex`/`.sample` → ~95% (no vale comprimir).
- Servir el `.br` cuando el cliente lo acepte: `Content-Encoding: br` + `Vary: Accept-Encoding`, Content-Type del original, fallback al crudo. Cloudflare comprime wasm/js solo, pero NO `.pck` — worker en la skill `cloudflare-r2-deploy`.
- Dev server local con la MISMA lógica = banco de pruebas antes de tocar el worker (verificado: el navegador acepta br y el juego carga idéntico).
- **Verificar bytes reales en el navegador**: `performance.getEntriesByType('resource')` → `transferSize` vs `decodedBodySize` por archivo (br: transfer ≈ 30% del decoded). El log del servidor confirma qué variante sirvió (`[br]`/`[raw]`).

## 4. Estructura del index.html del export: 3 listas

`fileSizes` (objeto) + `const EXTRA_PACKS = [...]` + las líneas `engine.preloadFile(...)` del `Promise.all`. Parchear las TRES juntas o quedan chunks fantasma (el juego pide archivos que no existen); verificar por conteo (`preloadFile` = 1 + nº de chunks).

## 5. E2E web sin GPU ni tocar el navegador del dueño

- Edge headless propio: `--headless=new --remote-debugging-port=<p> --enable-unsafe-swiftshader --use-angle=swiftshader --user-data-dir=<perfil propio> --window-size=1280,720`.
- Cliente CDP en Python (websocket): `Target.createTarget` → `attachToTarget(flatten)` → `Runtime.enable`+`Page.enable`+`Log.enable`; captura de consola **en vivo con flush por línea** (los runs mueren por WS caído; el log en vivo sobrevive y la evidencia queda).
- Clic sintético al canvas: `Input.dispatchMouseEvent` mousePressed+mouseReleased con coordenadas medidas una vez.
- Limpieza: matar solo procesos propios con filtro estricto (`Name -eq 'msedge.exe' -and CommandLine -like '*<puerto>*'`) — un filtro solo por CommandLine mata tus propios bash.
- La 2ª visita no re-descarga si cada chunk queda < ~40 MB (límite de caché de Chromium).

## 6. Números de calibración (caso real, para dimensionar)

| Familia | Antes | Después | Nota |
|---|---|---|---|
| Addon 3D en chunks | 245.7 MB | 162.5 MB | solo lo usado en runtime (225 de 3664 archivos) |
| Crudos duplicados | ~69 MB | 0 | ya viajaban importados en el pck |
| `.pck` duplicado (fix de caché) | 37 MB | 0 | un solo index.pck |
| Chunks con brotli | 162.7 MB | 52.7 MB | 32% medido |
| Descarga 1ª visita | 365.7 MB | ~97 MB | wasm/js ya van br por CF |
