extends Node
## ARGOS Runtime v1.3.0 — servidor WebSocket DENTRO del juego para captura QA en vivo.
## Activo solo en debug builds o con el flag --argos (los exports release lo ignoran).
## Localhost + token compartido (.argos/token). Escribe .argos/runtime_port al arrancar.
##
## Tanda 3 — evidencia en vivo:
##   runtime.errors — consola del juego en streaming: hook de la clase Logger
##                    (OS.add_logger, Godot 4.5+) hacia un ring buffer de 200
##                    entradas {kind, text, file, line, ms}.
##   runtime.input  — inyección DEV-ONLY de input (polled Input.action_press o
##                    evento InputEventAction; ver nota en _input_inject).

const Codec := preload("res://addons/argos/argos_codec.gd")

const PORT_FIRST := 9091
const PORT_LAST := 9100

# F6 (auditoria ciclo 2): mismos topes que el plugin del editor.
const MAX_PEERS := 16
const MAX_MSG_BYTES := 8388608
const AUTH_TIMEOUT_MS := 10000
const HANDSHAKE_TIMEOUT_MS := 10000

var _tcp: TCPServer
var _port := -1
var _token := ""
var _peers: Dictionary = {}
var _next_id := 1

# Tanda 3: ring de consola + logger enganchado al motor.
var _ring: RingLog = null
var _logger: RtLogger = null


## Ring buffer puro (pool de CAP dicts preasignados: cero alloc por push).
## Helper aislado para poder razonar la semántica FIFO + tope por separado.
class RingLog:
	extends RefCounted
	const CAP := 200

	var _pool: Array = []
	var _head := 0  # próximo slot a escribir (== más viejo cuando está lleno)
	var _count := 0

	func _init() -> void:
		for i in range(CAP):
			_pool.append({"kind": "log", "text": "", "file": "", "line": 0, "ms": 0})

	func push(kind: String, text: String, file: String, line: int, ms: int) -> void:
		var e: Dictionary = _pool[_head]
		e["kind"] = kind
		e["text"] = str(text)
		e["file"] = str(file)
		e["line"] = int(line)
		e["ms"] = int(ms)
		_head = (_head + 1) % CAP
		if _count < CAP:
			_count += 1

	## Orden cronológico (más viejo primero); since_ms >= 0 filta por antigüedad.
	func entries(since_ms: int = -1) -> Array:
		var out: Array = []
		for i in range(_count):
			var e: Dictionary = _pool[(_head - _count + i + CAP) % CAP]
			if since_ms < 0 or int(e["ms"]) >= since_ms:
				out.append(e.duplicate())
		return out

	func clear() -> void:
		_head = 0
		_count = 0

	func size() -> int:
		return _count


## Logger custom (clase Logger, Godot 4.5+). Firmas EXACTAS verificadas contra
## el ClassDB de 4.8.stable.official:
##   _log_message(message: String, error: bool)
##   _log_error(function: String, file: String, line: int, code: String,
##     rationale: String, editor_notify: bool, error_type: int, script_backtraces: Array)
## Evidencia del probe en vivo: print -> _log_message(msg, false);
## printerr -> _log_message(msg, true); push_error/push_warning -> _log_error
## con el texto humano en `code` (rationale vacío) y error_type de
## Logger.ERROR_TYPE_{ERROR=0, WARNING=1, SCRIPT=2, SHADER=3}.
## NUNCA print() desde aquí: el motor detecta recursión y escupe ruido.
class RtLogger:
	extends Logger
	var ring: RingLog = null
	var _bt_re: RegEx

	func _init(ring_ref: RingLog) -> void:
		ring = ring_ref
		_bt_re = RegEx.new()
		_bt_re.compile("\\((res://[^:()]+):(\\d+)\\)")

	func _log_message(message: String, error: bool) -> void:
		if ring:
			ring.push("error" if error else "log", message, "", 0, Time.get_ticks_msec())

	func _log_error(function: String, file: String, line: int, code: String, rationale: String, editor_notify: bool, error_type: int, script_backtraces: Array) -> void:
		if not ring:
			return
		var kind := "warning" if error_type == Logger.ERROR_TYPE_WARNING else "error"
		# push_error/push_warning ponen el texto humano en `code` con rationale
		# vacío; los errores nativos traen code corto + rationale humano.
		var text := str(rationale).strip_edges()
		if text.is_empty():
			text = str(code)
		# file/line del engine apuntan a variant_utility.cpp; el backtrace trae
		# la ubicación REAL del script de usuario: "(res://foo.gd:123)".
		var file_out := str(file)
		var line_out := int(line)
		for bt in script_backtraces:
			var m := _bt_re.search(str(bt))
			if m:
				file_out = m.get_string(1)
				line_out = int(m.get_string(2))
				break
		ring.push(kind, text, file_out, line_out, Time.get_ticks_msec())


func _ready() -> void:
	var active := OS.is_debug_build() or ("--argos" in OS.get_cmdline_args())
	if not active:
		set_process(false)
		return
	_ring = RingLog.new()
	_logger = RtLogger.new(_ring)
	OS.add_logger(_logger)  # hook de TODA la consola del motor
	_load_token()
	_start_server()

func _load_token() -> void:
	if FileAccess.file_exists("res://.argos/token"):
		_token = FileAccess.get_file_as_string("res://.argos/token").strip_edges()

func _start_server() -> void:
	for p in range(PORT_FIRST, PORT_LAST + 1):
		var srv := TCPServer.new()
		if srv.listen(p, "127.0.0.1") == OK:
			_tcp = srv
			_port = p
			break
	if _port < 0:
		push_warning("[ARGOS-RT] sin puerto libre en %d-%d" % [PORT_FIRST, PORT_LAST])
		return
	var dir := DirAccess.open("res://")
	if dir and not dir.dir_exists(".argos"):
		dir.make_dir(".argos")
	var fp := FileAccess.open("res://.argos/runtime_port", FileAccess.WRITE)
	if fp:
		fp.store_string(str(_port))
	print("[ARGOS-RT] escuchando ws://127.0.0.1:%d (juego en vivo)" % _port)

func _exit_tree() -> void:
	if _logger:
		OS.remove_logger(_logger)
		_logger = null
	if _tcp:
		_tcp.stop()
		_tcp = null

func _process(_delta: float) -> void:
	if _tcp == null:
		return
	while _tcp.is_connection_available():
		var conn := _tcp.take_connection()
		if conn:
			if _peers.size() >= MAX_PEERS:
				conn.disconnect_from_host()
				continue
			var ws := WebSocketPeer.new()
			ws.inbound_buffer_size = MAX_MSG_BYTES * 2
			ws.outbound_buffer_size = MAX_MSG_BYTES * 2
			if ws.accept_stream(conn) == OK:
				_peers[_next_id] = {"ws": ws, "authed": false, "born_ms": Time.get_ticks_msec()}
				_next_id += 1
	var dead: Array = []
	var now_ms := Time.get_ticks_msec()
	for pid in _peers.keys():
		var ws: WebSocketPeer = _peers[pid]["ws"]
		ws.poll()
		var st := ws.get_ready_state()
		if st == WebSocketPeer.STATE_OPEN:
			while ws.get_available_packet_count() > 0:
				_handle(pid, ws.get_packet().get_string_from_utf8())
			if _peers.has(pid) and not _peers[pid]["authed"] \
					and now_ms - int(_peers[pid].get("born_ms", now_ms)) > AUTH_TIMEOUT_MS:
				ws.close()
		elif st == WebSocketPeer.STATE_CLOSED:
			dead.append(pid)
		elif _peers.has(pid) and now_ms - int(_peers[pid].get("born_ms", now_ms)) > HANDSHAKE_TIMEOUT_MS:
			ws.close()
	for pid in dead:
		_peers.erase(pid)

func _handle(pid: int, txt: String) -> void:
	if not _peers.has(pid):
		return
	var peer: Dictionary = _peers[pid]
	if txt.length() > MAX_MSG_BYTES:
		_send(pid, _err(0, "payload_too_large", "%d bytes" % txt.length()))
		return
	var msg = JSON.parse_string(txt)
	if typeof(msg) != TYPE_DICTIONARY:
		_send(pid, _err(0, "bad_json"))
		return
	var rid = msg.get("id", 0)
	if not peer["authed"]:
		if _token != "" and str(msg.get("token", "")) == _token:
			peer["authed"] = true
		else:
			_send(pid, _err(rid, "auth", "token invalido"))
			peer["ws"].close()
			return
	match str(msg.get("action", "")):
		"runtime.ping":
			_send(pid, _ok(rid, {"pong": true, "pid": OS.get_process_id()}))
		"runtime.info":
			var cs := get_tree().current_scene
			var wsz := DisplayServer.window_get_size()
			_send(pid, _ok(rid, {
				"godot": Engine.get_version_info()["string"],
				"fps": Engine.get_frames_per_second(),
				"frames": Engine.get_frames_drawn(),
				"scene": (cs.scene_file_path if cs != null else ""),
				"window": [wsz.x, wsz.y],
				"headless": DisplayServer.get_name() == "headless",
			}))
		"runtime.capture":
			_capture(pid, rid, msg)
		"runtime.errors":
			_errors_query(pid, rid, msg)
		"runtime.input":
			_input_inject(pid, rid, msg)
		_:
			_send(pid, _err(rid, "unknown_action"))

func _capture(pid: int, rid: Variant, msg: Dictionary) -> void:
	var session := str(msg.get("session", ""))
	var out_path := str(msg.get("out", ""))
	if session.strip_edges().is_empty() and not out_path.to_lower().ends_with(".png"):
		_send(pid, _err(rid, "bad_out", "expected a .png path"))
		return
	var gate := Codec.check_capture_request(out_path, session)
	if str(gate.get("error", "")) != "" or str(gate.get("res_path", "")).is_empty():
		var code := str(gate.get("error", "bad_out"))
		if code.is_empty():
			code = "bad_out"
		_send(pid, _err(rid, code, str(gate.get("detail", ""))))
		return
	if DisplayServer.get_name() == "headless":
		_send(pid, _err(rid, "headless", "corre el juego CON ventana para capturar"))
		return
	var frames := clampi(int(msg.get("wait_frames", 2)), 1, 120)  # B1: clamp 1..120
	for i in range(frames):
		await get_tree().process_frame
	var img := get_viewport().get_texture().get_image()
	if img == null or img.get_width() == 0:
		_send(pid, _err(rid, "empty_image"))
		return
	var res_path := str(gate["res_path"])
	Codec.prepare_capture_dir(res_path)
	var err := img.save_png(res_path)
	if err != OK:
		_send(pid, _err(rid, "save_failed", str(err)))
		return
	_send(pid, _ok(rid, {"path": res_path, "w": img.get_width(), "h": img.get_height(), "fps": Engine.get_frames_per_second()}))

# --- runtime.errors ------------------------------------------------------------
# Consola del juego en streaming. Params opcionales {clear: bool, since_ms: int}
# -> {entries: [...], count, buffered}. `clear` drena: devuelve el snapshot y
# vacía el ring (count = entradas devueltas, buffered = tamaño tras el clear).
func _errors_query(pid: int, rid: Variant, msg: Dictionary) -> void:
	var since := -1
	var since_v = msg.get("since_ms", null)
	if since_v != null and str(since_v).is_valid_int():
		since = int(since_v)
	var entries := _ring.entries(since)
	if bool(msg.get("clear", false)):
		_ring.clear()
	_send(pid, _ok(rid, {
		"entries": entries,
		"count": entries.size(),
		"buffered": _ring.size(),
	}))

# --- runtime.input (DEV-ONLY) --------------------------------------------------
# Inyección de input para QA LOCAL. El gate es el del runtime entero: solo
# corre en debug builds / --argos, en 127.0.0.1 y tras autenticar con el token
# de .argos/token; un export release NI arranca este servidor. Aun así, nunca
# apuntes esto a un juego que no controles: simula manos del jugador.
#
# Dos rutas DISJUNTAS (motivo del flag event_as_action):
#   false (polled): Input.action_press/release — actualiza el estado consultado
#     (Input.is_action_pressed / is_action_just_pressed) PERO NO genera
#     InputEvents: nunca llega a _input/_gui_input/unhandled_input.
#   true (eventos): InputEventAction + Input.parse_input_event — atraviesa el
#     pipeline (_input -> gui -> unhandled) y TAMBIÉN actualiza el estado polled.
# 'tap' hace down, espera `frames` process_frame (patrón de _capture) y up.
func _input_inject(pid: int, rid: Variant, msg: Dictionary) -> void:
	var mode := str(msg.get("mode", "tap"))
	# El nombre de InputMap viaja como 'action_name': la clave 'action' del
	# sobre ES el nombre del RPC (colision demostrada en vivo: si se reusa,
	# el dispatch cae en unknown_action). MCP/CLI siguen exponiendo 'action'.
	var action := str(msg.get("action_name", ""))
	var strength := clampf(float(msg.get("strength", 1.0)), 0.0, 1.0)
	var event_route := bool(msg.get("event_as_action", false))
	var frames := clampi(int(msg.get("frames", 3)), 1, 60)
	if mode == "mouse":
		_mouse_inject(pid, rid, msg, frames)
		return
	if not ["down", "up", "tap"].has(mode):
		_send(pid, _err(rid, "bad_mode", "esperaba down|up|tap|mouse, vino '%s'" % mode))
		return
	if action.strip_edges().is_empty():
		_send(pid, _err(rid, "bad_action", "mode '%s' requiere 'action' (InputMap)" % mode))
		return
	if not InputMap.has_action(action):
		_send(pid, _err(rid, "unknown_action", "'%s' no esta en el InputMap" % action))
		return
	if mode == "down":
		_press(action, strength, true, event_route)
		_send(pid, _ok(rid, _input_result(mode, action, 0, event_route, strength)))
		return
	if mode == "up":
		# up = liberar YA (sin re-presionar ni esperar frames).
		_press(action, strength, false, event_route)
		_send(pid, _ok(rid, _input_result(mode, action, 0, event_route, strength)))
		return
	# tap: presionar, esperar frames, liberar.
	_press(action, strength, true, event_route)
	for i in range(frames):
		await get_tree().process_frame
	_press(action, strength, false, event_route)
	_send(pid, _ok(rid, _input_result(mode, action, frames, event_route, strength)))

func _press(action: String, strength: float, pressed: bool, event_route: bool) -> void:
	if event_route:
		var ev := InputEventAction.new()
		ev.action = action
		ev.pressed = pressed
		ev.strength = strength
		Input.parse_input_event(ev)
		Input.flush_buffered_events()
	elif pressed:
		Input.action_press(action, strength)
	else:
		Input.action_release(action)

# mouse:.motion + click (down, N frames, up) en pos=[x,y]; button opcional (1=izq).
func _mouse_inject(pid: int, rid: Variant, msg: Dictionary, frames: int) -> void:
	var pos_v = msg.get("pos", null)
	if typeof(pos_v) != TYPE_ARRAY or (pos_v as Array).size() != 2:
		_send(pid, _err(rid, "bad_pos", "mode 'mouse' requiere pos=[x,y]"))
		return
	var pos_a: Array = pos_v
	var pos := Vector2(clampf(float(pos_a[0]), -1000000.0, 1000000.0), clampf(float(pos_a[1]), -1000000.0, 1000000.0))
	var button := clampi(int(msg.get("button", 1)), 1, 32)
	var motion := InputEventMouseMotion.new()
	motion.position = pos
	Input.parse_input_event(motion)
	Input.flush_buffered_events()
	var down := InputEventMouseButton.new()
	down.button_index = button
	down.position = pos
	down.pressed = true
	Input.parse_input_event(down)
	Input.flush_buffered_events()
	for i in range(frames):
		await get_tree().process_frame
	var up := InputEventMouseButton.new()
	up.button_index = button
	up.position = pos
	up.pressed = false
	Input.parse_input_event(up)
	Input.flush_buffered_events()
	_send(pid, _ok(rid, {
		"mode": "mouse", "action": "", "frames_waited": frames,
		"pos": [pos.x, pos.y], "button": button,
	}))

func _input_result(mode: String, action: String, frames_waited: int, event_route: bool, strength: float) -> Dictionary:
	return {
		"mode": mode,
		"action": action,
		"frames_waited": frames_waited,
		"event_as_action": event_route,
		"strength": strength,
	}

func _ok(rid: Variant, result: Variant) -> Dictionary:
	return {"ok": true, "id": rid, "result": result}

func _err(rid: Variant, code: String, detail: String = "") -> Dictionary:
	return {"ok": false, "id": rid, "error": code, "detail": detail}

func _send(pid: int, data: Dictionary) -> void:
	if not _peers.has(pid):
		return
	var ws: WebSocketPeer = _peers[pid]["ws"]
	if ws.get_ready_state() == WebSocketPeer.STATE_OPEN:
		var se := ws.send_text(JSON.stringify(data))
		if se != OK:
			push_warning("[ARGOS-RT] send_text fallo (%d)" % se)
