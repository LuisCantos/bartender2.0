"""robot_control.py — Control del carrito motorizado + bombas del Bartender 3.0.

Versión monolítica (todo en un proceso) de la arquitectura maestro/esclavo HTTP
del proyecto de referencia (robot_control.py hablándole por red a bartender_pi.py
en la Raspberry Pi). Acá MIA controla el motor (L298N) y los relés de las bombas
directamente por GPIO, en el mismo proceso: sin capa HTTP intermedia que agregar,
sin una Raspberry Pi "esclava" separada que mantener.

Secuencia de servido (igual a bartender_pi.py): por cada ingrediente de la receta,
mover el carro a la posición de su bomba (BOMBAS_CONFIG, en segundos de recorrido
de motor) y activar el relé el tiempo necesario; al terminar todos los pasos,
regresar el carro al origen.

La decisión de qué bomba activar y cuánto tiempo NUNCA pasa por el LLM: viene de
un match de texto determinístico contra RECETAS_COCTELES (ver _build_steps), para
que preparar bebidas sea predecible y auditable.
"""
import threading
import time
import unicodedata

from config import BOMBAS_CONFIG, RECETAS_COCTELES, ROBOT_ENABLED

try:
    import RPi.GPIO as GPIO
    HARDWARE_AVAILABLE = True
except ImportError:
    # Sin Raspberry Pi conectado (ej. probando en PC): se simulan los pines
    # para poder probar el matching de recetas y la secuencia de servido
    # de punta a punta, sin hardware real.
    class _MockPWM:
        def start(self, duty):
            pass

        def ChangeDutyCycle(self, duty):
            pass

        def stop(self):
            pass

    class _MockGPIO:
        BCM = "BCM"
        OUT = "OUT"
        HIGH = 1
        LOW = 0

        def setmode(self, mode):
            pass

        def setwarnings(self, flag):
            pass

        def setup(self, pin, mode):
            pass

        def output(self, pin, value):
            estado = "ON (activo)" if value == self.LOW else "OFF"
            print(f"🔧 [GPIO SIMULADO] Pin {pin} -> {estado}")

        def PWM(self, pin, freq):
            return _MockPWM()

        def cleanup(self):
            pass

    GPIO = _MockGPIO()
    HARDWARE_AVAILABLE = False
    print("⚠️ RPi.GPIO no disponible — robot_control corre en modo SIMULADO (sin hardware real)")

# --- Pines GPIO (BCM) ---
# Motor DC del carro (driver L298N)
PIN_IN1 = 16
PIN_IN2 = 20
PIN_ENA = 21

# Relés de las bombas (activos en LOW)
PUMPS_PINS = {
    "pump_1": 19,
    "pump_2": 6,
    "pump_3": 13,
    "pump_4": 5,
}

VELOCIDAD = 80          # 0-100 (duty cycle % del motor)
PWM_FREQ = 1000         # Hz
FACTOR_CALIBRACION = 1.0  # Ajuste fino de tiempos de movimiento (ver bartender_pi.py original)
FLOW_RATE_ML_POR_SEG = 1.5  # Bombas peristálticas pequeñas: ~1.5 mL por segundo


class RobotControl:
    """Controla el carrito + bombas directamente por GPIO, en el mismo proceso que MIA."""

    def __init__(self):
        self.enabled = ROBOT_ENABLED
        self.is_busy = False
        self._current_position = 0.0
        self._pwm_motor = None
        self._lock = threading.Lock()

        if not self.enabled:
            print("🤖 [ROBOT] Integración de hardware desactivada en config.py (ROBOT_ENABLED=False)")
            return

        self._setup_gpio()
        print("🤖 [ROBOT] Hardware listo (carrito + bombas) — control directo por GPIO")

    # ------------------------------------------------------------------
    # GPIO
    # ------------------------------------------------------------------

    def _setup_gpio(self):
        GPIO.setmode(GPIO.BCM)
        GPIO.setwarnings(False)

        GPIO.setup(PIN_IN1, GPIO.OUT)
        GPIO.setup(PIN_IN2, GPIO.OUT)
        GPIO.setup(PIN_ENA, GPIO.OUT)
        self._pwm_motor = GPIO.PWM(PIN_ENA, PWM_FREQ)
        self._pwm_motor.start(0)

        for pin in PUMPS_PINS.values():
            GPIO.setup(pin, GPIO.OUT)
            GPIO.output(pin, GPIO.HIGH)  # relé apagado en reposo

    def _detener_motor(self):
        GPIO.output(PIN_IN1, GPIO.LOW)
        GPIO.output(PIN_IN2, GPIO.LOW)
        self._pwm_motor.ChangeDutyCycle(0)

    def _mover_motor(self, target_seg):
        if target_seg == self._current_position:
            return

        distance = target_seg - self._current_position
        tiempo_movimiento = abs(distance) * FACTOR_CALIBRACION
        print(f"⚙️ [MOTOR] Moviendo a posición {target_seg}s (~{tiempo_movimiento:.2f}s)...")

        if distance > 0:
            GPIO.output(PIN_IN1, GPIO.LOW)
            GPIO.output(PIN_IN2, GPIO.HIGH)
        else:
            GPIO.output(PIN_IN1, GPIO.HIGH)
            GPIO.output(PIN_IN2, GPIO.LOW)

        self._pwm_motor.ChangeDutyCycle(VELOCIDAD)
        time.sleep(tiempo_movimiento)
        self._detener_motor()

        self._current_position = target_seg
        print(f"⚙️ [MOTOR] Llegó a la posición {target_seg}s.")

    def _servir_secuencia(self, steps):
        try:
            for i, step in enumerate(steps, 1):
                pump_key = step["pump"]
                amount_ml = step["amount_ml"]
                target_seg = step["seg"]

                if amount_ml <= 0:
                    continue

                print(f"🍹 [PASO {i}/{len(steps)}] {amount_ml}mL en {pump_key} @ {target_seg}s...")
                self._mover_motor(target_seg)
                time.sleep(0.5)  # Estabilizar antes de servir

                pin = PUMPS_PINS.get(pump_key)
                if pin:
                    tiempo_servido = amount_ml / FLOW_RATE_ML_POR_SEG
                    print(f"💧 [BOMBA] Encendiendo {pump_key} ({tiempo_servido:.1f}s)...")
                    GPIO.output(pin, GPIO.LOW)   # relé ON
                    time.sleep(tiempo_servido)
                    GPIO.output(pin, GPIO.HIGH)  # relé OFF
                    print("💧 [BOMBA] Apagada.")

                time.sleep(0.5)  # Pausa corta antes del siguiente ingrediente (evita goteo)

            time.sleep(1)
            print("⚙️ [MOTOR] Regresando a la posición de origen (0s)...")
            self._mover_motor(0)

        except Exception as e:
            print(f"❌ [ROBOT] Falló la secuencia de servido: {e}")
        finally:
            self.is_busy = False
            print("✅ [ROBOT] Máquina lista para la siguiente bebida.")

    # ------------------------------------------------------------------
    # Matching de recetas (determinístico, nunca vía LLM)
    # ------------------------------------------------------------------

    @staticmethod
    def _normalize(text):
        text = unicodedata.normalize("NFD", text or "")
        text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
        return text.lower().strip()

    def _build_steps(self, drink_name):
        """Resuelve el nombre de trago -> receta -> pasos (bomba+cantidad+posición)."""
        match_name, match_recipe = None, None
        normalized_drink_name = self._normalize(drink_name)
        for name, recipe in RECETAS_COCTELES.items():
            if self._normalize(name) in normalized_drink_name:
                match_name, match_recipe = name, recipe
                break

        if not match_recipe:
            return None, None

        steps = []
        for ingrediente, amount_ml in match_recipe.items():
            for pump_id, pump_info in BOMBAS_CONFIG.items():
                if pump_info["ingrediente"].lower() == ingrediente.lower():
                    steps.append({"pump": pump_id, "amount_ml": amount_ml, "seg": pump_info["cm"]})
                    break

        if not steps:
            return match_name, None

        steps.sort(key=lambda s: s["seg"])  # recorrido lineal, de una punta a la otra
        return match_name, steps

    # ------------------------------------------------------------------
    # API pública (usada por assistant.py)
    # ------------------------------------------------------------------

    def send_drink_command(self, robot_command):
        """Acepta 'PREPARAR:<nombre>' o el nombre directo del trago.

        Arranca la secuencia de servido en un hilo aparte (no bloquea).
        Retorna True si la secuencia arrancó, False si no pudo.
        """
        if not self.enabled:
            print("🤖 [ROBOT] Hardware desactivado, ignorando orden.")
            return False

        if self.is_busy:
            print("🤖 [ROBOT] Ya hay una bebida en preparación.")
            return False

        drink_name = robot_command
        if robot_command.startswith("PREPARAR:"):
            drink_name = robot_command.replace("PREPARAR:", "", 1).strip()

        match_name, steps = self._build_steps(drink_name)
        if not steps:
            print(f"🤖 [ROBOT] No pude armar los pasos para preparar '{drink_name}'.")
            return False

        self.is_busy = True
        print(f"🤖 [ROBOT] Preparando '{match_name}' ({len(steps)} pasos)...")
        threading.Thread(target=self._servir_secuencia, args=(steps,), daemon=True).start()
        return True

    def wait_for_drink_ready(self, timeout=120):
        """Bloquea hasta que la máquina termine de servir (o hasta agotar timeout)."""
        if not self.enabled:
            return True

        start = time.time()
        while self.is_busy and (time.time() - start) < timeout:
            time.sleep(0.5)
        return True

    def cleanup(self):
        if self.enabled:
            self._detener_motor()
            GPIO.cleanup()
