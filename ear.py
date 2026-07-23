import audioop
import threading
import time
import unicodedata
from queue import Queue

import speech_recognition as sr

from config import (
    WAKE_WORD, WAKE_PHRASES, MICROPHONE_NAME,
    LISTEN_TIMEOUT, COMMAND_TIMEOUT, COMMAND_PHRASE_LIMIT,
    AMBIENT_NOISE_DURATION, STT_LANGUAGE, MIN_ENERGY_THRESHOLD, DEBUG_EAR
)


class Ear:
    """Escucha el micrófono, detecta la wake word y transcribe el comando.

    Flujo tipo Alexa/Google:
    1. Escucha pasivamente esperando 'Hey MIA' (bajo consumo)
    2. Al detectar wake word → si el comando ya viene incluido en la misma
       frase ("Hey MIA qué hora es"), lo procesa directo sin pedir confirmación
    3. Si no venía incluido, entra en modo activo y captura el siguiente comando
    4. Vuelve a modo pasivo

    audio_queue también recibe texto inyectado directamente desde el
    push-to-talk de la interfaz web o la API (server.py), sin pasar por audio real.

    Anti-eco: se silencia automáticamente cuando MIA está hablando (set_mute_check).
    """

    def __init__(self, socketio=None):
        self.recognizer = sr.Recognizer()
        self.socketio = socketio

        # Umbral de silencio relajado: a los 0.6s de silencio se detiene la escucha,
        # para no cortar a media frase.
        self.recognizer.pause_threshold = 0.6
        # Desactivado el ajuste dinámico: con música/ruido de fondo constante,
        # subiría el umbral progresivamente y dejaría sorda a MIA.
        self.recognizer.dynamic_energy_threshold = False
        self.recognizer.energy_threshold = MIN_ENERGY_THRESHOLD

        self.microphone = self._find_microphone()

        self.audio_queue = Queue()
        self.is_activated = False
        self.is_running = False

        self._mute_check = lambda: False
        self._wake_callback = None
        self._no_understand_callback = None
        self._thread = None

        self._calibrate()

    # ------------------------------------------------------------------
    # Setup
    # ------------------------------------------------------------------

    @staticmethod
    def _find_microphone():
        device_index = None
        if MICROPHONE_NAME:
            try:
                names = sr.Microphone.list_microphone_names()
                for idx, name in enumerate(names):
                    if MICROPHONE_NAME.lower() in str(name).lower():
                        device_index = idx
                        print(f"🎤 Micrófono encontrado: '{name}' (índice {idx})")
                        break
                if device_index is None:
                    print(f"⚠️ No se encontró micrófono '{MICROPHONE_NAME}', usando el predeterminado del sistema")
            except Exception as e:
                print(f"⚠️ Error listando micrófonos: {e}")

        return sr.Microphone(device_index=device_index)

    def set_mute_check(self, fn):
        """Registra una función sin argumentos que retorna True cuando Ear debe ignorar el audio."""
        self._mute_check = fn

    def set_wake_callback(self, fn):
        """Registra la función a llamar cuando se detecta la wake word (sin comando inline)."""
        self._wake_callback = fn

    def set_no_understand_callback(self, fn):
        """Registra la función a llamar cuando no se entendió el comando (para pedir que repita)."""
        self._no_understand_callback = fn

    def _calibrate(self):
        try:
            with self.microphone as source:
                print(f"🎤 Calibrando ruido ambiente ({AMBIENT_NOISE_DURATION}s)...")
                self.recognizer.adjust_for_ambient_noise(source, duration=AMBIENT_NOISE_DURATION)
            # No dejar que la calibración baje el umbral por debajo del mínimo conocido
            if self.recognizer.energy_threshold < MIN_ENERGY_THRESHOLD:
                self.recognizer.energy_threshold = MIN_ENERGY_THRESHOLD
            # Ni que se dispare tan alto que quede sorda en ambientes ruidosos
            if self.recognizer.energy_threshold > 4000:
                self.recognizer.energy_threshold = 4000
            print(f"🎤 Micrófono calibrado (umbral: {self.recognizer.energy_threshold:.0f})")
        except Exception as e:
            print(f"⚠️ Error calibrando micrófono: {e}")
            self.recognizer.energy_threshold = MIN_ENERGY_THRESHOLD

    # ------------------------------------------------------------------
    # Transcripción
    # ------------------------------------------------------------------

    def _transcribe(self, audio):
        """Transcribe con Google Speech-to-Text (gratis, sin API key)."""
        try:
            return self.recognizer.recognize_google(audio, language=STT_LANGUAGE).strip()
        except sr.UnknownValueError:
            return None
        except sr.RequestError as e:
            print(f"❌ Error de conexión con Google STT: {e}")
            time.sleep(2)  # Evitar spam si no hay internet
            return None

    # ------------------------------------------------------------------
    # Detección de wake word
    # ------------------------------------------------------------------

    @staticmethod
    def _normalize(text):
        text = (text or "").lower().strip()
        text = unicodedata.normalize("NFD", text)
        return "".join(c for c in text if unicodedata.category(c) != "Mn")

    def _contains_wake_word(self, text):
        text_normalized = self._normalize(text)
        for phrase in WAKE_PHRASES:
            if self._normalize(phrase) in text_normalized:
                return True
        return WAKE_WORD in text_normalized

    def _extract_command_after_wake(self, text):
        """Extrae el comando que viene después del wake word en la misma frase.

        Ejemplo: 'Hey MIA qué hora es' → 'qué hora es'. None si no hay nada después.
        """
        for phrase in WAKE_PHRASES:
            idx = text.lower().find(phrase.lower())
            if idx != -1:
                remaining = text[idx + len(phrase):].strip(" ,.:;")
                if remaining:
                    return remaining
        return None

    # ------------------------------------------------------------------
    # Captura de audio con detección de energía en tiempo real
    # ------------------------------------------------------------------

    def _listen_once(self, timeout, phrase_limit=None):
        """Escucha una sola frase, deteniéndose por silencio o límite de tiempo.

        Reimplementación de recognizer.listen() para poder reaccionar en el
        momento exacto en que la energía supera el umbral (en vez de esperar
        a que termine toda la frase para saber si hubo habla).
        """
        assert isinstance(self.microphone, sr.Microphone)

        seconds_per_buffer = self.microphone.CHUNK / self.microphone.SAMPLE_RATE
        pause_buffer_count = int(self.recognizer.pause_threshold / seconds_per_buffer)
        timeout_buffer_count = int(timeout / seconds_per_buffer) if timeout is not None else None

        phrase_audio_data = bytearray()
        silent_chunks = 0
        listening_for_phrase = False
        elapsed_buffers = 0

        try:
            with self.microphone as source:
                while True:
                    elapsed_buffers += 1
                    buffer = source.stream.read(source.CHUNK)
                    if len(buffer) == 0:
                        break

                    if not listening_for_phrase and timeout_buffer_count is not None and elapsed_buffers > timeout_buffer_count:
                        raise sr.WaitTimeoutError("Timeout: no se detectó habla")

                    energy = audioop.rms(buffer, source.SAMPLE_WIDTH)
                    is_speech = energy > self.recognizer.energy_threshold

                    if is_speech and not listening_for_phrase:
                        listening_for_phrase = True
                        if self.socketio:
                            self.socketio.emit("escuchando")

                    if listening_for_phrase:
                        phrase_audio_data.extend(buffer)
                        if is_speech:
                            silent_chunks = 0
                        else:
                            silent_chunks += 1
                            if silent_chunks > pause_buffer_count:
                                break

                    current_phrase_time = len(phrase_audio_data) / (source.SAMPLE_RATE * source.SAMPLE_WIDTH)
                    if phrase_limit and current_phrase_time > phrase_limit:
                        break

            if len(phrase_audio_data) > 0:
                return sr.AudioData(bytes(phrase_audio_data), source.SAMPLE_RATE, source.SAMPLE_WIDTH)

        except sr.WaitTimeoutError:
            return None
        except Exception as e:
            print(f"❌ Error capturando audio en _listen_once: {e}")
            return None

        return None

    # ------------------------------------------------------------------
    # Loop principal
    # ------------------------------------------------------------------

    def _listen_loop(self):
        print(f"👂 Ear escuchando — di 'Hey {WAKE_WORD.upper()}' para activarme")
        was_muted = False

        while self.is_running:
            try:
                # Anti-eco: no escuchar mientras MIA habla o está ocupada respondiendo
                if self._mute_check():
                    was_muted = True
                    time.sleep(0.2)
                    continue
                elif was_muted:
                    print(f"👂 MIA lista de nuevo — Di 'Hey {WAKE_WORD.upper()}' para activarme")
                    was_muted = False

                # --- Reposo: esperando la wake word ---
                audio = self._listen_once(timeout=LISTEN_TIMEOUT, phrase_limit=8)
                if audio is None:
                    if DEBUG_EAR:
                        print("🎤 [DEBUG] Silencio (nada capturado en este ciclo)")
                    continue

                if self._mute_check():  # Pudo empezar a hablar mientras se capturaba
                    continue

                text = self._transcribe(audio)
                if DEBUG_EAR:
                    print(f"🎤 [DEBUG] Escuché: {text}" if text else "🎤 [DEBUG] Audio capturado pero no se entendió nada")

                if not text or not self._contains_wake_word(text):
                    continue

                print(f"👂 ¡Wake word detectada en: '{text}'!")

                # Si el comando ya viene en la misma frase, procesarlo directo
                inline_command = self._extract_command_after_wake(text)
                if inline_command:
                    print(f"👤 Comando inline: {inline_command}")
                    self.audio_queue.put(inline_command)
                    continue

                # Si no, confirmar (bloqueante: el callback espera a que MIA termine
                # de hablar antes de que sigamos, para no grabar su propia voz) y
                # esperar el comando en la siguiente frase.
                self.is_activated = True
                if self._wake_callback:
                    self._wake_callback()

                # Hasta 2 reintentos pidiendo que repita si no se entendió nada,
                # antes de rendirse y volver a esperar la wake word.
                max_attempts = 2
                command_text = None
                for attempt in range(max_attempts + 1):
                    command_audio = self._listen_once(timeout=COMMAND_TIMEOUT, phrase_limit=COMMAND_PHRASE_LIMIT)
                    command_text = self._transcribe(command_audio) if command_audio is not None else None

                    if command_text:
                        break

                    if attempt < max_attempts:
                        print("👂 No entendí, pidiendo que repita...")
                        if self._no_understand_callback:
                            self._no_understand_callback()
                    else:
                        print("👂 No entendí tras varios intentos, vuelvo a esperar la wake word")

                self.is_activated = False

                if command_text:
                    print(f"👂 Comando capturado: {command_text}")
                    self.audio_queue.put(command_text)

            except Exception as e:
                print(f"❌ Error en Ear: {e}")
                time.sleep(1)

    def start_listening_thread(self):
        if self.is_running:
            return
        self.is_running = True
        self._thread = threading.Thread(target=self._listen_loop, daemon=True, name="MIA-Ear")
        self._thread.start()

    def stop_listening(self):
        self.is_running = False
        self.is_activated = False
        if self._thread:
            self._thread.join(timeout=3)
