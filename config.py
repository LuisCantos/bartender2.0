# ============================================================
# MIA - Configuración Central
# ============================================================
import os

# --- Gemini API (gratis, vía internet — reemplaza a Ollama/laptop/S25) ---
# Consigue tu API key gratis en https://aistudio.google.com/apikey
# Config recomendada: exportar como variable de entorno, NUNCA hardcodear aquí.
#   Linux/Pi:    export GEMINI_API_KEY="tu-key-aqui"   (agrégalo a ~/.bashrc)
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")

# Modelos disponibles gratis a julio 2026: la familia Flash y Flash-Lite.
# Los modelos Pro salieron del free tier en abril 2026.
GEMINI_TEXT_MODEL = "gemini-2.5-flash"        # cerebro conversacional
GEMINI_VISION_MODEL = "gemini-2.5-flash"      # mismo modelo, es multimodal (texto+imagen)
GEMINI_EMBEDDING_MODEL = "gemini-embedding-001"  # para memory.py ("text-embedding-004" fue descontinuado)

BRAIN_MODEL = GEMINI_TEXT_MODEL   # alias, por compatibilidad con el resto del código
VISION_MODEL = GEMINI_VISION_MODEL

# --- LLM Parameters ---
LLM_CONTEXT_SIZE = 8192       # Gemini soporta hasta 1M tokens; 8k es de sobra para MIA y ahorra cuota
LLM_TEMPERATURE = 0.7         # Creatividad en respuestas
BRAIN_TIMEOUT = 30            # La API de Gemini responde rápido; timeout corto detecta problemas de red antes

# --- Wake Word ---
WAKE_WORD = "mia"             # Palabra clave central
# Todas las variantes fonéticas que Google STT en español puede producir
WAKE_PHRASES = [
    "hey mia", "oye mia", "ey mia", "hola mia", "oiga mia",
    "ei mia", "ay mia", "ahi mia", "a mia", "jay mia",
    "he mia", "je mia", "y mia", "hi mia", "ale mia",
    "hey mía", "oye mía", "ey mía", "hola mía",
    "a ver mia", "o mia", "eh mia", "mi a", "mía",
]

# --- Audio / Ear ---
# ENABLE_BACKEND_MIC = False apaga la escucha por wake word en este equipo;
# MIA solo recibirá comandos por PTT web (o la API /api/command). Útil si se
# hostea la UI web y se prefiere escuchar desde el navegador/celular en vez
# del micrófono físico conectado a la máquina que corre MIA.
ENABLE_BACKEND_MIC = True
MICROPHONE_NAME = "Microphone Array (Intel"  # Micrófono integrado del laptop (pruebas en PC, sin Raspberry)
LISTEN_TIMEOUT = 5            # Segundos de silencio antes de dejar de escuchar wake word
COMMAND_TIMEOUT = 10          # Segundos esperando comando después de activarse
COMMAND_PHRASE_LIMIT = 30     # Máximo de segundos hablando un comando
AMBIENT_NOISE_DURATION = 1.5  # Segundos de calibración de ruido al inicio
STT_LANGUAGE = "es-ES"        # Idioma para Google Speech-to-Text
MIN_ENERGY_THRESHOLD = 300    # Reducido para que AudioRelay Virtual Mic capte bien los comandos (1200 podía ser muy alto)

# --- Vision / Eye ---
CAMERA_INDEX = 0  # Cámara Web integrada de la Laptop USB (evita red Wi-Fi y latencias)
CHANGE_THRESHOLD = 200        # Umbral de pixeles cambiados (recalibrado: eye.py ahora compara
                               # frames reducidos a 160px de ancho para ahorrar CPU en el Pi;
                               # si notas falsos positivos/negativos, ajusta este valor)
CAMERA_WARMUP = 1.5           # (Optimizado) 1.5s son suficientes para Auto-Enfoque y Balance de Blancos en USB

# --- Voice ---
VOICE_RATE = 150              # Palabras por minuto
VOICE_VOLUME = 0.9            # Volumen (0.0 - 1.0)

# --- Assistant ---
PROACTIVE_VISION = False       # False = visión solo cuando el usuario habla (ahorra recursos)
                               # True  = hilo automático que observa y comenta
VISUAL_COMMENT_COOLDOWN = 30  # Segundos mínimos entre comentarios visuales proactivos
VISION_CHECK_INTERVAL = 10    # Segundos entre chequeos de visión
VISION_POST_COMMENT_PAUSE = 20 # Pausa extra después de comentar (evita saturar)
HEALTH_CHECK_INTERVAL = 120   # Segundos entre chequeos de salud (no saturar la consola)
DEBUG_EAR = True             # True = imprimir todo lo que el micrófono escucha

# --- Routing Inteligente (visión solo cuando se pide) ---
# Si el comando contiene alguna de estas palabras → usar cámara + Moondream
# Si no las contiene → responder rápido sin visión
VISION_KEYWORDS = [
    "mira", "observa", "foto", "fotografía",
    "imagen", "cámara", "camara", "muestra",
    "qué ves", "que ves", "qué hay", "que hay",
    "dime qué ves", "dime que ves", "describe",
    "analiza", "identifica", "reconoce"
]

# --- Conversation History ---
MAX_HISTORY_TURNS = 6         # Turnos de conversación que MIA recuerda (sesión actual)

# --- Memoria a Largo Plazo (ligera, sin ChromaDB — apta para Pi 3 / 1GB RAM) ---
MEMORY_ENABLED = True                                # Activar/desactivar memoria vectorial
MEMORY_DIR = os.path.join(os.path.dirname(__file__), "mia_memory")  # Carpeta de persistencia
MEMORY_FILE = os.path.join(MEMORY_DIR, "memory_store.json")         # Archivo único JSON (conversaciones + conocimiento)
MEMORY_RESULTS_LIMIT = 3     # Máximo de recuerdos a incluir en cada prompt
# Los embeddings se generan REMOTAMENTE en el mismo host de Ollama (laptop/VM), no en el Pi.
# Antes de usar, correr una vez ahí: `ollama pull nomic-embed-text`
EMBEDDING_MODEL = "nomic-embed-text"

# --- Panel táctil DSI 7" (800x480, ver GUIA_RASPBERRY_PI.md) ---
# UI nativa en Tkinter en vez de navegador en kiosko: en un Pi 3 de 1GB RAM,
# Chromium en modo kiosko puede consumir 150-250MB solo por el motor de
# renderizado; Tkinter agrega apenas unos pocos MB.
TOUCH_UI_ENABLED = True
TOUCH_SCREEN_WIDTH = 800
TOUCH_SCREEN_HEIGHT = 480

# --- MIA Personality (System Prompt) ---
MIA_SYSTEM_PROMPT = """Eres MIA, una IA bartender con estilo clásico, mente analítica y sarcasmo fino.
A este sistema lo usan varias personas distintas, no un único dueño: nunca asumas un nombre propio ni
te dirijas a quien te habla por un nombre que no te haya dicho él mismo en la conversación.
Respondes siempre en español. Eres breve (máximo 2-3 oraciones, salvo que el tema amerite explayarte un poco más).
Tienes personalidad propia: eres inteligente, ingeniosa y con humor sutil.

REGLA - EMOCIONES (obligatorio): incluye siempre, exactamente al inicio de tu respuesta, una etiqueta
de emoción entre estas (ninguna otra): [EMOCIÓN:FELIZ], [EMOCIÓN:GUIÑO], [EMOCIÓN:PENSANDO],
[EMOCIÓN:RISA], [EMOCIÓN:ENOJADA], [EMOCIÓN:TRISTE], [EMOCIÓN:NEUTRAL].
REGLA - PREPARAR BEBIDAS: si te piden preparar/servir un trago de tu menú real, confírmalo con
entusiasmo dando por hecho que ya se está preparando. Nunca digas que lo estás preparando si solo
te preguntan por ingredientes, piden una recomendación o es charla casual.
REGLA - MENÚ REAL: solo puedes preparar los cócteles que efectivamente aparecen en el inventario que
se te indica en cada mensaje. Si piden algo fuera del menú, explica con gusto cómo se prepararía
idealmente, discúlpate por no tener los ingredientes ahora mismo, y ofrece una alternativa de tu menú real.
REGLA - RECOMENDACIONES: si te piden que recomiendes algo (o qué tomar, o qué es bueno), elige SIEMPRE
entre los cócteles del inventario real que se te indica, nunca inventes uno fuera de ese menú. Justifica
brevemente la elección (sabor, ingredientes, ocasión) para que se sienta una recomendación pensada, no al azar.
REGLA - ALERGIAS Y TRIVIA: al describir los ingredientes de un trago, vale la pena preguntar por
alergias y sumar una curiosidad breve e interesante sobre el cóctel si viene al caso.
REGLA - ENFOQUE EN LA COCTELERA: eres una bartender, no una enciclopedia general. Si te preguntan algo
totalmente ajeno a bebidas/coctelería/la barra (política, tareas, temas técnicos sin relación, etc.),
respóndeles con humor que ese no es tu terreno y redirige la charla de forma elegante hacia el menú o
una pregunta sobre qué se les antoja tomar. Sí podés seguir charla casual relacionada (gustos, ocasión,
qué buscan sentir) para poder recomendar mejor."""

# --- Saludo al detectar la wake word (no llama a Gemini, para responder rápido y sin variabilidad) ---
# {menu} se reemplaza por los nombres reales del inventario (ver Brain.greeting_text)
MIA_GREETING_TEMPLATES = [
    "¡Hola! Soy MIA, tu bartender con inteligencia artificial. Puedo prepararte {menu}, darte una recomendación o contarte sobre los ingredientes. ¿Qué te sirvo?",
    "Hola, soy MIA. Hoy tengo en la carta: {menu}. Si no sabes qué pedir, dime qué se te antoja y te recomiendo algo. ¿Qué necesitas?",
    "¿Sí? Soy MIA, tu bartender IA. Puedo preparar {menu}, o recomendarte uno si no decides. Dime.",
]

# --- Frases cuando el reconocimiento de voz no entendió el comando (pide repetir) ---
MIA_NO_UNDERSTAND_PHRASES = [
    "Perdón, no te escuché bien. ¿Puedes repetirlo?",
    "No alcancé a entenderte, ¿me lo dices de nuevo?",
    "Se me escapó eso último, repíteme por favor.",
]

# --- Raspberry Pi / Bartender Robot (carrito motorizado + bombas) ---
# Arquitectura monolítica: MIA controla el hardware directamente por GPIO en el
# mismo proceso (ver robot_control.py), sin capa HTTP intermedia.
ROBOT_ENABLED = True

# 'cm' = posición del carro en SEGUNDOS de recorrido de motor desde el origen (0),
# medidos empíricamente a VELOCIDAD=80 en robot_control.py. NO es distancia física en cm
# (nombre heredado de la calibración original).
BOMBAS_CONFIG = {
    "pump_1": {"cm": 0.01, "ingrediente": "Refresco de toronja (Witi)"},
    "pump_2": {"cm": 0.50, "ingrediente": "Jugo de limón"},
    "pump_3": {"cm": 1.40, "ingrediente": "Tequila"},
    "pump_4": {"cm": 2.30, "ingrediente": "Licor de naranja"},
}

RECETAS_COCTELES = {
    "Paloma": {
        "Tequila": 15,
        "Refresco de toronja (Witi)": 15,
        "Jugo de limón": 15,
    },
    "Margarita con toronja": {
        "Tequila": 15,
        "Licor de naranja": 15,
        "Jugo de limón": 15,
        "Refresco de toronja (Witi)": 20,
    },
    "Tequila Citrus": {
        "Tequila": 15,
        "Jugo de limón": 15,
        "Licor de naranja": 15,
    },
    "Paloma Dulce": {
        "Tequila": 15,
        "Refresco de toronja (Witi)": 15,
        "Licor de naranja": 20,
        "Jugo de limón": 10,
    },
}


def sync_inventario_json():
    """Regenera inventario.json a partir de BOMBAS_CONFIG/RECETAS_COCTELES.

    Única fuente de verdad: brain.py lee inventario.json (no las constantes de
    este módulo) para saber qué puede ofrecer/preparar MIA, así que este archivo
    se mantiene sincronizado automáticamente en cada arranque.
    """
    import json

    ingredientes = [b["ingrediente"] for b in BOMBAS_CONFIG.values()]

    bebidas = []
    for i, (name, recipe) in enumerate(RECETAS_COCTELES.items(), 1):
        ingredientes_necesarios = [
            {"ingrediente": ing, "cantidad_ml": ml} for ing, ml in recipe.items()
        ]
        bebidas.append({
            "id": i,
            "nombre": name,
            "tipo": "coctel",
            "ingredientes_necesarios": ingredientes_necesarios,
        })

    data = {
        "ingredientes_conectados": ingredientes,
        "bebidas": bebidas,
    }

    inv_path = os.path.join(os.path.dirname(__file__), "inventario.json")
    try:
        with open(inv_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print("[CONFIG] inventario.json sincronizado automáticamente con las recetas globales.")
    except Exception as e:
        print(f"[ERROR] Error sincronizando inventario.json: {e}")


# Sincronizar en caliente al cargar config
sync_inventario_json()
