import random
import re
import threading
import time
from queue import Empty, Queue

from eye import Eye
from ear import Ear
from voice import Voice
from brain import Brain
from robot_control import RobotControl
from config import (
    VISUAL_COMMENT_COOLDOWN, VISION_CHECK_INTERVAL,
    VISION_POST_COMMENT_PAUSE, HEALTH_CHECK_INTERVAL,
    PROACTIVE_VISION, VISION_KEYWORDS, ENABLE_BACKEND_MIC,
    MIA_NO_UNDERSTAND_PHRASES
)


class VoiceAssistant:
    """Orquesta visión, audio, respuestas de MIA y el hardware del Bartender 3.0.

    Flujo:
    - Thread de audio: escucha 'Hey MIA' (o recibe texto de PTT web/API) →
      captura comando → responde → si corresponde, dispara robot_control.py
    - Thread de visión (opcional): detecta cambios visuales → comenta
    - Emociones: brain.py etiqueta cada respuesta con [EMOCIÓN:...]; este
      módulo la extrae del texto y la emite a la UI web (socketio) sin
      leerla en voz alta.

    Anti-eco: El oído se silencia mientras MIA habla.
    Cámara on-demand: Solo se enciende cuando se necesita (o se usa la
    imagen que mande el frontend, si la hay).
    """

    def __init__(self, socketio=None):
        print("=" * 50)
        print("🤖 Inicializando MIA...")
        print("=" * 50)

        self.socketio = socketio
        self.audio_queue = Queue()  # Cola principal si Ear está apagado (ENABLE_BACKEND_MIC=False)

        self.eye = Eye()
        self.ear = Ear(socketio=self.socketio) if ENABLE_BACKEND_MIC else None
        if not ENABLE_BACKEND_MIC:
            print("🎧 Escucha por micrófono físico DESACTIVADA (ENABLE_BACKEND_MIC=False). Solo PTT web / API.")

        self.voice = Voice()
        self.brain = Brain()
        self.robot = RobotControl()

        self.is_running = False
        self._last_visual_comment = 0
        self._threads = []

        # Estado del sistema (para la UI Web)
        self.state = "idle"
        self.on_state_change = None

        # Lock para evitar que MIA hable de visión mientras responde al usuario
        self._speaking_lock = threading.Lock()

        # Sincronización con el frontend: la UI web avisa cuando terminó de
        # reproducir toda la cola de audio (ver server.py, evento 'audio_finished')
        self.audio_playback_done = threading.Event()

        # Imagen capturada por el navegador/celular para el próximo pedido de visión
        self.latest_frontend_image = None

        if self.ear:
            # Anti-eco y prevención de conflictos de audio:
            self.ear.set_mute_check(lambda: self._speaking_lock.locked() or self.voice.is_speaking)

            # Al detectar "Hey MIA" (sin comando inline), se presenta y explica qué
            # hace en cada activación. Bloqueante a propósito: Ear no debe empezar
            # a grabar el comando hasta que MIA termine de hablar (evita que se
            # escuche a sí misma como si fuera el pedido del usuario).
            self.ear.set_wake_callback(self._on_wake_detected)

            # Si el STT no entendió el comando, se lo hace saber y pide que repita
            # (también bloqueante, por la misma razón de anti-eco).
            self.ear.set_no_understand_callback(self._on_no_understand)

        print("=" * 50)
        print("✅ MIA lista para funcionar")
        print("=" * 50)

    # ------------------------------------------------------------------
    # Thread: Visión proactiva (OPCIONAL)
    # ------------------------------------------------------------------

    def _react_to_vision(self):
        """Monitorea cambios visuales y comenta automáticamente.
        Solo se ejecuta si PROACTIVE_VISION = True en config.
        """
        print("👁️ Thread de visión proactiva iniciado")

        while self.is_running:
            try:
                time.sleep(VISION_CHECK_INTERVAL)

                if not self.is_running:
                    break

                if time.time() - self._last_visual_comment < VISUAL_COMMENT_COOLDOWN:
                    continue

                if self._speaking_lock.locked() or self.voice.is_speaking:
                    continue

                if not self.eye.detect_change():
                    continue

                image_base64 = self.eye.capture_image()
                if not image_base64:
                    continue

                visual_desc = self.eye.describe_image(image_base64)
                if not visual_desc:
                    continue

                with self._speaking_lock:
                    mia_comment = self.brain.think_about_vision(visual_desc)
                    if mia_comment:
                        self.voice.speak_async(mia_comment)
                        self._last_visual_comment = time.time()
                        time.sleep(VISION_POST_COMMENT_PAUSE)

            except Exception as e:
                print(f"❌ Error en thread de visión: {e}")
                time.sleep(10)

    def _needs_vision(self, text):
        """Determina si el comando requiere usar la cámara.

        'Hey MIA di hola' → False (solo hablar, rápido)
        'Hey MIA mira esto' → True (usar cámara + Gemini Vision)
        """
        text_lower = text.lower()
        return any(kw in text_lower for kw in VISION_KEYWORDS)

    def set_state(self, new_state, data=None):
        """Actualiza el estado de MIA y notifica a los listeners (servidor web)"""
        self.state = new_state
        if self.on_state_change:
            self.on_state_change(new_state, data)

    # ------------------------------------------------------------------
    # Callbacks de voz de Ear (bloqueantes: Ear espera a que retornen antes
    # de empezar a grabar, para no captar la propia voz de MIA)
    # ------------------------------------------------------------------

    def _on_wake_detected(self):
        """Se llama al detectar 'Hey MIA' sin comando incluido en la misma frase."""
        self.set_state("listening")
        greeting = self.brain.greeting_text()
        self.voice.speak_async(greeting)
        self.voice.wait_until_done()

    def _on_no_understand(self):
        """Se llama cuando el STT no entendió el comando, para pedir que lo repita."""
        phrase = random.choice(MIA_NO_UNDERSTAND_PHRASES)
        self.voice.speak_async(phrase)
        self.voice.wait_until_done()

    # ------------------------------------------------------------------
    # Filtrado de la respuesta de brain.py: emoción + comando de robot
    # ------------------------------------------------------------------

    def _clean_response_stream(self, raw_response_gen, on_robot_command):
        """Recorre los chunks de brain.py, extrae [EMOCIÓN:x] y [ROBOT:PREPARAR:x],
        y yield-ea el texto limpio para hablar/mostrar.

        brain.py ya entrega chunks del tamaño de una oración (o la etiqueta del
        robot como chunk final propio), así que no hace falta acumular texto
        entre chunks para encontrar las etiquetas completas.
        """
        for chunk in raw_response_gen:
            text = chunk

            match_emotion = re.search(r'\[EMOCI[OÓ]N:\s*([A-Za-zÁÉÍÓÚáéíóúÑñ]+)\]', text, re.IGNORECASE)
            if match_emotion:
                emotion_val = match_emotion.group(1).strip().lower()
                if self.socketio:
                    self.socketio.emit('emotion_update', {'emotion': emotion_val})
                print(f"🎭 Emoción detectada: {emotion_val}")
                text = re.sub(r'\[EMOCI[OÓ]N:\s*[A-Za-zÁÉÍÓÚáéíóúÑñ]+\]', '', text, flags=re.IGNORECASE)

            match_robot = re.search(r'\[ROBOT:PREPARAR:([^\]]+)\]', text, re.IGNORECASE)
            if match_robot:
                on_robot_command(f"PREPARAR:{match_robot.group(1).strip()}")
                text = re.sub(r'\[ROBOT:PREPARAR:[^\]]+\]', '', text, flags=re.IGNORECASE)

            cleaned = text.strip()
            if cleaned:
                yield cleaned

    def _listen_for_commands(self):
        """Escucha comandos del usuario activados por wake word 'Hey MIA', o
        recibidos por PTT web / API.

        Routing inteligente:
        - Comando con palabra visual (mira, observa, etc.) → cámara + cerebro
        - Comando normal (di hola, cuéntame, etc.) → solo cerebro (rápido)
        - Si brain.py detecta intención de preparar un trago del menú real,
          incluye [ROBOT:PREPARAR:<trago>] en la respuesta; este método lo
          extrae y dispara robot_control.py.
        """
        print("🎤 Thread de procesamiento de comandos iniciado")

        if self.ear:
            self.ear.start_listening_thread()
            print("🎧 Sistema Híbrido Activado: Escuchando micrófono y Web PTT/API simultáneamente.")
        else:
            print("🎧 Escucha física desactivada. MIA solo responde a Web PTT / API.")

        while self.is_running:
            try:
                queue_to_read = self.ear.audio_queue if self.ear else self.audio_queue
                user_input = queue_to_read.get(timeout=1)

                print(f"👤 Usuario dice: {user_input}")

                with self._speaking_lock:
                    visual_context = ""

                    if self._needs_vision(user_input):
                        self.set_state("vision", data=user_input)
                        print("👁️ Modo VISIÓN activado")

                        if self.latest_frontend_image:
                            image_base64 = self.latest_frontend_image
                            self.latest_frontend_image = None
                            print("📸 Usando la imagen enviada por el frontend")
                        else:
                            image_base64 = self.eye.capture_image()

                        if image_base64:
                            visual_context = self.eye.describe_image(image_base64)
                    else:
                        print("⚡ Modo RÁPIDO (sin cámara)")

                    self.set_state("thinking", data=user_input)
                    raw_response_gen = self.brain.respond_to_user(user_input, visual_context)

                    robot_command = None

                    def on_robot_command(cmd):
                        nonlocal robot_command
                        robot_command = cmd

                    response_gen = self._clean_response_stream(raw_response_gen, on_robot_command)

                    self.audio_playback_done.clear()

                    is_first = True
                    for chunk_text in response_gen:
                        if is_first:
                            self.set_state("speaking", data={"text": chunk_text})
                            is_first = False

                        def push_audio_chunk(text_resp, b64_audio):
                            self.set_state("audio_payload_chunk", {"text": text_resp, "audio": b64_audio})

                        self.voice.on_audio_ready = push_audio_chunk
                        self.voice.speak_async(chunk_text)

                    if is_first:
                        fallback_text = (
                            "Claro, ya estoy preparando tu pedido."
                            if robot_command else
                            "Perdón, no pude construir una respuesta clara. Intenta de nuevo."
                        )
                        self.set_state("speaking", data={"text": fallback_text})

                        def push_audio_chunk(text_resp, b64_audio):
                            self.set_state("audio_payload_chunk", {"text": text_resp, "audio": b64_audio})

                        self.voice.on_audio_ready = push_audio_chunk
                        self.voice.speak_async(fallback_text)

                    # Esperar a que el worker de voz termine de sintetizar/reproducir todo
                    self.voice.wait_until_done()
                    self.set_state("all_audio_sent")

                    thanks_text = None
                    if robot_command:
                        readable_name = robot_command.replace("PREPARAR:", "", 1).strip()
                        thanks_text = f"Tu {readable_name} está listo. ¡Muchas gracias por tu preferencia!"

                        self.set_state("preparing_drink", data=readable_name)
                        print(f"⚙️ Acción de Robot: {robot_command}")
                        self.robot.send_drink_command(robot_command)

                    # Bloquear hasta que el navegador/celular confirme que terminó de sonar
                    self.audio_playback_done.wait(timeout=60.0)

                    if robot_command:
                        self.robot.wait_for_drink_ready(timeout=120)

                        self.set_state("speaking", data={"text": thanks_text})
                        self.audio_playback_done.clear()

                        def push_audio_chunk(text_resp, b64_audio):
                            self.set_state("audio_payload_chunk", {"text": text_resp, "audio": b64_audio})

                        self.voice.on_audio_ready = push_audio_chunk
                        self.voice.speak_async(thanks_text)
                        self.voice.wait_until_done()
                        self.set_state("all_audio_sent")
                        self.audio_playback_done.wait(timeout=10.0)

                    self.set_state("idle")

            except Empty:
                if self.state == "listening" and (not self.ear or not self.ear.is_activated):
                    self.set_state("idle")
                continue
            except Exception as e:
                print(f"❌ Error en thread de audio: {e}")
                time.sleep(1)

    # ------------------------------------------------------------------
    # Control del asistente
    # ------------------------------------------------------------------

    def start(self):
        """Inicia todos los threads de MIA"""
        if self.is_running:
            print("⚠️ MIA ya está en ejecución")
            return

        self.is_running = True
        print("\n🟢 MIA activada — Di 'Hey MIA' para hablarme\n")

        thread_targets = [
            ("Audio", self._listen_for_commands),
        ]

        if PROACTIVE_VISION:
            thread_targets.insert(0, ("Vision", self._react_to_vision))
            print("👁️ Visión proactiva ACTIVADA")
        else:
            print("👁️ Visión en modo ON-DEMAND (solo cuando hablas)")

        for name, target in thread_targets:
            t = threading.Thread(target=target, daemon=True, name=f"MIA-{name}")
            t.start()
            self._threads.append(t)

        # Presentación inicial (una vez por sesión). En un hilo aparte para no
        # bloquear start() con la llamada a Gemini ni la síntesis de voz.
        threading.Thread(target=self._speak_introduction, daemon=True, name="MIA-Intro").start()

    def _speak_introduction(self):
        """MIA se presenta al arrancar: quién es y qué puede hacer (ver Brain.introduce)."""
        try:
            intro = self.brain.introduce()
            self.set_state("speaking", data={"text": intro})
            self.voice.speak_async(intro)
            self.voice.wait_until_done()
            self.set_state("all_audio_sent")
            self.set_state("idle")
        except Exception as e:
            print(f"❌ Error en la presentación inicial: {e}")

    def stop(self):
        """Detiene MIA y libera todos los recursos"""
        print("\n🔴 Deteniendo MIA...")
        self.is_running = False

        if self.ear:
            self.ear.stop_listening()
        self.voice.stop()
        self.eye.cleanup()
        self.robot.cleanup()

        for t in self._threads:
            t.join(timeout=3)

        self._threads.clear()
        print("✅ MIA desactivada\n")

    def run_interactive(self):
        """Ejecución interactiva con control por teclado"""
        self.start()

        try:
            while self.is_running:
                cmd = input(
                    "\n📋 Comandos: 'salir' | 'estado' | 'historial' | 'memoria' | 'enseñar' | 'recuerdos'\n> "
                ).strip().lower()

                if cmd == "salir":
                    self.stop()
                    break
                elif cmd == "estado":
                    connected = self.brain.is_connected()
                    active = len([t for t in self._threads if t.is_alive()])
                    mem_stats = self.brain.get_memory_stats()
                    print(f"  🧠 Gemini: {'Conectado' if connected else 'Desconectado'}")
                    print(f"  🧵 Hilos activos: {active}/{len(self._threads)}")
                    print(f"  📷 Cámara: On-demand ({'proactiva' if PROACTIVE_VISION else 'solo al hablar'})")
                    ear_status = ('escuchando comando' if self.ear.is_activated else 'esperando Hey MIA') if self.ear else 'DESACTIVADO (solo Web/API)'
                    print(f"  🎤 Wake word: {ear_status}")
                    print(f"  🔇 Anti-eco: {'MUTED (MIA hablando)' if self.voice.is_speaking else 'escuchando'}")
                    print(f"  🤖 Robot: {'Activo' if self.robot.enabled else 'Desactivado'}"
                          f"{' — ocupado' if self.robot.enabled and self.robot.is_busy else ''}")
                    print(f"  🧬 Memoria: {'Activa' if mem_stats['enabled'] else 'Desactivada'}"
                          f" — {mem_stats['conversations']} conversaciones, {mem_stats['knowledge']} conocimientos")
                elif cmd == "historial":
                    history = self.brain._format_history()
                    if history:
                        print(f"\n📜 Historial de sesión:\n{history}")
                    else:
                        print("📜 Sin historial en esta sesión")
                elif cmd == "memoria":
                    stats = self.brain.get_memory_stats()
                    if stats["enabled"]:
                        print(f"\n🧬 Memoria a largo plazo:")
                        print(f"  📝 Conversaciones almacenadas: {stats['conversations']}")
                        print(f"  📚 Conocimientos almacenados: {stats['knowledge']}")
                    else:
                        print("⚠️ Memoria a largo plazo desactivada")
                elif cmd.startswith("enseñar") or cmd.startswith("ensenar"):
                    fact = input("📚 ¿Qué quieres que MIA recuerde? > ").strip()
                    if fact:
                        category = input("📂 Categoría (preferencia/dato_personal/general/instruccion) [general] > ").strip() or "general"
                        if self.brain.learn_fact(fact, category):
                            print("✅ MIA recordará esto permanentemente")
                        else:
                            print("❌ No se pudo guardar")
                elif cmd.startswith("recuerdos"):
                    query = input("🔍 ¿Qué quieres buscar en la memoria? > ").strip()
                    if query and self.brain.memory:
                        memories = self.brain.memory.recall_conversations(query, n_results=5)
                        if memories:
                            print(f"\n🧬 {len(memories)} recuerdos encontrados:")
                            for i, mem in enumerate(memories, 1):
                                print(f"  {i}. Usuario: \"{mem['user_message']}\"")
                                print(f"     MIA: \"{mem['mia_response']}\"")
                        else:
                            print("🧬 No encontré recuerdos relacionados")
                    elif not self.brain.memory:
                        print("⚠️ Memoria no disponible")
                elif cmd:
                    print("❓ Comando no reconocido")

        except KeyboardInterrupt:
            print("\n⏹️ Interrupción del usuario")
            self.stop()
