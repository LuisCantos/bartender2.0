"""pump_controller.py — Control de bombas del "Bartender 3.0", portado del
proyecto original (bartender.py) a Python 3, sin navegación por botones/OLED.

MIA llama a make_drink(nombre) cuando detecta una intención de bebida en el
comando de voz. La decisión de qué bomba activar es un simple match de texto
contra pump_config.json — deliberadamente NO se delega al LLM, porque activar
relés de líquidos debe ser determinístico y auditable.
"""
import json
import os
import re
import time
import threading
import difflib

try:
    import RPi.GPIO as GPIO
    HARDWARE_AVAILABLE = True
except ImportError:
    # Sin Raspberry Pi conectado (ej. probando en PC): se simulan los pines
    # para poder probar el matching de bebidas y los tiempos de servido/limpieza
    # de punta a punta por voz o botones, sin hardware real.
    class _MockGPIO:
        BCM = "BCM"
        OUT = "OUT"
        HIGH = 1
        LOW = 0

        def setmode(self, mode):
            pass

        def setup(self, pin, mode, initial=None):
            pass

        def output(self, pin, value):
            estado = "ON (bomba activa)" if value == self.LOW else "OFF"
            print(f"🔧 [GPIO SIMULADO] Pin {pin} -> {estado}")

        def cleanup(self):
            pass

    GPIO = _MockGPIO()
    HARDWARE_AVAILABLE = False
    print("⚠️ RPi.GPIO no disponible — Bartender 3.0 corre en modo SIMULADO (sin bombas reales)")

from drinks import drink_list

PUMP_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "pump_config.json")

_REAL_FLOW_RATE = 60.0 / 100.0  # segundos por mL en hardware real, igual que el original
# Sin hardware real no hay líquido que fluya de verdad: acelerar el "servido"
# simulado para que probar por voz/botones no implique esperar ~90s por trago.
SIM_SPEEDUP = 8
FLOW_RATE = _REAL_FLOW_RATE if HARDWARE_AVAILABLE else _REAL_FLOW_RATE / SIM_SPEEDUP

GPIO.setmode(GPIO.BCM)


class PumpController:
    def __init__(self):
        self.pump_configuration = self._read_pump_configuration()
        for pump in self.pump_configuration.values():
            GPIO.setup(pump["pin"], GPIO.OUT, initial=GPIO.HIGH)
        self._busy_lock = threading.Lock()

    # ------------------------------------------------------------------
    # Configuración
    # ------------------------------------------------------------------

    @staticmethod
    def _read_pump_configuration():
        with open(PUMP_CONFIG_PATH) as f:
            return json.load(f)

    def _write_pump_configuration(self):
        with open(PUMP_CONFIG_PATH, "w") as f:
            json.dump(self.pump_configuration, f, indent="\t")

    def reload_configuration(self):
        """Vuelve a leer pump_config.json (por si se editó a mano)."""
        self.pump_configuration = self._read_pump_configuration()

    # ------------------------------------------------------------------
    # Matching de bebidas por voz
    # ------------------------------------------------------------------

    @staticmethod
    def _normalize(text):
        """Minúsculas y sin símbolos (el STT nunca transcribe '&', dice 'y'/'and'/nada)."""
        text = re.sub(r"[^\w\s]", " ", text.lower())
        return re.sub(r"\s+", " ", text).strip()

    @staticmethod
    def _best_window_ratio(name, text):
        """Compara 'name' contra ventanas deslizantes de 'text' del mismo largo.

        Comparar el nombre corto contra la FRASE COMPLETA (como se hacía antes)
        diluye la similitud con relleno normal del habla ("por favor", "oye",
        "porfa", etc.) y casi nunca pasa el cutoff. Deslizar una ventana del
        tamaño del nombre por el texto aísla la parte relevante, y de paso
        sigue tolerando variaciones del STT (ej. 'jintonic' -> 'gin tonic').
        """
        if len(text) <= len(name):
            return difflib.SequenceMatcher(None, name, text).ratio()
        best = 0.0
        for start in range(0, len(text) - len(name) + 1):
            window = text[start:start + len(name)]
            best = max(best, difflib.SequenceMatcher(None, name, window).ratio())
        return best

    def find_drink(self, spoken_text, cutoff=0.65):
        """Busca en drink_list el nombre más parecido a lo que dijo el usuario.

        Retorna el dict de la bebida o None si no hay match razonable.
        """
        spoken_norm = self._normalize(spoken_text)

        best_drink, best_score = None, 0.0
        for drink in drink_list:
            name_norm = self._normalize(drink["name"])

            # 1. Coincidencia directa (el nombre normalizado aparece en el texto)
            if name_norm in spoken_norm:
                return drink

            # 2. Fuzzy por ventana deslizante como fallback (STT imperfecto)
            score = self._best_window_ratio(name_norm, spoken_norm)
            if score > best_score:
                best_score, best_drink = score, drink

        return best_drink if best_score >= cutoff else None

    def can_make(self, drink):
        """Verifica que todos los ingredientes de la bebida tengan bomba asignada."""
        ingredients = drink["ingredients"].keys()
        assigned_values = {p["value"] for p in self.pump_configuration.values()}
        return all(ing in assigned_values for ing in ingredients)

    # ------------------------------------------------------------------
    # Control físico
    # ------------------------------------------------------------------

    def _pour(self, pin, wait_time):
        GPIO.output(pin, GPIO.LOW)
        time.sleep(wait_time)
        GPIO.output(pin, GPIO.HIGH)

    def make_drink(self, drink, on_progress=None):
        """Sirve una bebida. `drink` es un dict de drink_list (ya resuelto por find_drink).

        on_progress(percent) es un callback opcional para reportar avance
        (ej. para actualizar el estado en la UI web de MIA).
        Retorna (True, None) si sirvió, (False, motivo) si no pudo.
        """
        if self._busy_lock.locked():
            return False, "Ya estoy preparando otra bebida"

        if not self.can_make(drink):
            return False, "Faltan ingredientes configurados para esa bebida"

        with self._busy_lock:
            pump_threads = []
            max_time = 0
            for ing, amount_ml in drink["ingredients"].items():
                for pump in self.pump_configuration.values():
                    if pump["value"] == ing:
                        wait_time = amount_ml * FLOW_RATE
                        max_time = max(max_time, wait_time)
                        t = threading.Thread(target=self._pour, args=(pump["pin"], wait_time))
                        pump_threads.append(t)

            for t in pump_threads:
                t.start()

            if on_progress:
                interval = max_time / 20.0 if max_time else 0
                for step in range(1, 21):
                    time.sleep(interval)
                    on_progress(step * 5)

            for t in pump_threads:
                t.join()

        return True, None

    def clean(self, wait_time=20, on_progress=None):
        """Activa todas las bombas simultáneamente para enjuagar las mangueras."""
        if self._busy_lock.locked():
            return False, "Ya hay una operación de bombas en curso"

        with self._busy_lock:
            pump_threads = [
                threading.Thread(target=self._pour, args=(p["pin"], wait_time))
                for p in self.pump_configuration.values()
            ]
            for t in pump_threads:
                t.start()

            if on_progress:
                interval = wait_time / 20.0
                for step in range(1, 21):
                    time.sleep(interval)
                    on_progress(step * 5)

            for t in pump_threads:
                t.join()

        return True, None

    def cleanup(self):
        GPIO.cleanup()
