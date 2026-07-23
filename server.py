import re
import sys
import threading
import time

from flask import Flask, render_template, request, jsonify
from flask_socketio import SocketIO

from assistant import VoiceAssistant

# Fix consola Windows UTF-8 (Método seguro para Python 3.7+)
try:
    sys.stdout.reconfigure(encoding='utf-8')
except AttributeError:
    pass

app = Flask(__name__)
# Inicializar SocketIO usando threading estándar para evitar alertas de obsolescencia
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading')

mia = None

_WAKE_WORD_PREFIX = re.compile(r'^(hey mia|ey mia|m mia|oye mia|hola mia|mia)\b\s*,?\s*', re.IGNORECASE)


def _clean_command_text(text):
    """Quita la muletilla/wake word del inicio para no ensuciar el prompt de Gemini."""
    text = _WAKE_WORD_PREFIX.sub('', text or '').strip()
    return text or "Hola"


def _interrupt_and_queue(text):
    """Si MIA estaba hablando, la interrumpe, y encola el nuevo comando."""
    if mia and hasattr(mia, 'voice') and mia.voice:
        mia.voice.clear_queue()
    socketio.emit('stop_audio')

    queue = mia.ear.audio_queue if mia.ear else mia.audio_queue
    queue.put(text)
    mia.set_state("listening")


def start_mia_backend():
    """Inicia MIA en un hilo separado"""
    global mia
    mia = VoiceAssistant(socketio)

    # Cada vez que MIA cambia de estado, se emite al Socket
    def on_mia_state_change(new_state, data=None):
        if new_state == "audio_payload_chunk":
            # MP3 en base64 de Edge-TTS (chunk de streaming)
            socketio.emit('play_audio_chunk', {
                'text': data['text'],
                'audio_b64': data['audio']
            })
            # No bloqueamos aquí para permitir que los chunks fluyan asíncronamente a la UI
        else:
            socketio.emit('state_update', {
                "state": new_state,
                "text": data if data else ""
            })

    mia.on_state_change = on_mia_state_change
    mia.start()


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/command', methods=['POST'])
def handle_api_command():
    """Recibe comandos de texto desde una app externa (celular, automatización, etc.)"""
    if not mia:
        return jsonify({"status": "error", "message": "MIA offline"}), 400

    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()
    if not text:
        return jsonify({"status": "error", "message": "Falta el campo 'text'"}), 400

    print(f"📱 Comando API recibido: {text}")
    text = _clean_command_text(text)
    _interrupt_and_queue(text)
    return jsonify({"status": "success", "message": "Command received"}), 200


@socketio.on('audio_finished')
def handle_audio_finished():
    """El navegador web avisa que terminó de reproducir toda la cola de audios"""
    if mia:
        mia.audio_playback_done.set()


@socketio.on('request_state')
def handle_request_state():
    """El cliente pide el estado actual de MIA (al conectar o reconectar)"""
    if mia:
        socketio.emit('state_update', {'state': mia.state, 'text': ''})
    else:
        socketio.emit('state_update', {'state': 'idle', 'text': ''})


@socketio.on('user_command')
def handle_text_command(data):
    """Comandos enviados desde el PTT de la página web"""
    if not mia:
        return
    text = (data.get("text") or "").strip()
    if not text:
        return

    print(f"🎧 Recibido PTT Web: {text}")
    text = _clean_command_text(text)
    _interrupt_and_queue(text)


@socketio.on('request_vision')
def handle_request_vision(data=None):
    """Botón explícito de 'Analizar Entorno' desde el navegador.

    Si el frontend manda una imagen en base64 (celular/webcam del navegador),
    se usa esa en vez de la cámara local conectada a la máquina que corre MIA.
    """
    if not mia:
        return

    print("🌐 Solicitud Manual de Visión recibida")
    if data and isinstance(data, dict) and "image" in data:
        mia.latest_frontend_image = data["image"]
        print("📸 Recibida imagen en Base64 desde el Frontend")
    else:
        mia.latest_frontend_image = None
        print("📸 No se recibió imagen desde el Frontend. Se usará la cámara local.")

    queue = mia.ear.audio_queue if mia.ear else mia.audio_queue
    queue.put("mira esto y dime qué ves")
    mia.set_state("listening")


if __name__ == '__main__':
    mia_thread = threading.Thread(target=start_mia_backend, daemon=True)
    mia_thread.start()

    time.sleep(2)
    print("\n" + "=" * 50)
    print("🌐 SERVIDOR SOCKET.IO INICIADO")
    print("👉 Abre http://[IP_DE_TU_LAPTOP]:5000 en tu celular o ingresa en localhost:5000 en el navegador")
    print("=" * 50 + "\n")

    socketio.run(app, host='0.0.0.0', port=5000, debug=False, use_reloader=False, allow_unsafe_werkzeug=True)
