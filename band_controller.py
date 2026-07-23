"""band_controller.py — Control del motor de carro (carro/banda reciclado de una
impresora Epson) que desplaza el vaso a lo largo del riel, vía un driver L298N.

Standalone respecto a pump_controller.py: no depende de bombas ni de MIA, para poder
probar el motor solo (mover izquierda/derecha, leer fines de carrera) ANTES de
integrarlo al flujo completo de bebidas. Usa test_band.py para probarlo.
"""
import time

try:
    import RPi.GPIO as GPIO
    HARDWARE_AVAILABLE = True
except ImportError:
    # Sin Raspberry Pi conectado: se simula el driver para poder probar la lógica
    # de movimiento/límites sin hardware real.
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
        IN = "IN"
        HIGH = 1
        LOW = 0
        PUD_UP = "PUD_UP"

        def setmode(self, mode):
            pass

        def setup(self, pin, mode, **kwargs):
            pass

        def output(self, pin, value):
            print(f"🔧 [GPIO SIMULADO] Pin {pin} -> {value}")

        def input(self, pin):
            return 1  # simula fin de carrera NO presionado (pull-up)

        def PWM(self, pin, freq):
            return _MockPWM()

        def cleanup(self):
            pass

    GPIO = _MockGPIO()
    HARDWARE_AVAILABLE = False
    print("⚠️ RPi.GPIO no disponible — band_controller corre en modo SIMULADO (sin motor real)")

# --- Pines (BCM) — driver L298N para el motor del carro ---
# Elegidos para NO chocar con los pines de pump_config.json (17,27,22,23,24,25,5,6)
# ni con el panel táctil DSI (que no usa GPIO, solo el conector DSI).
PIN_ENA = 12          # PWM — velocidad del motor
PIN_IN1 = 16          # Dirección A (L298N IN1)
PIN_IN2 = 20          # Dirección B (L298N IN2)
PIN_LIMIT_LEFT = 21   # Fin de carrera izquierdo (switch a GND, pull-up interno)
PIN_LIMIT_RIGHT = 26  # Fin de carrera derecho (switch a GND, pull-up interno)

PWM_FREQ = 1000       # Hz
DEFAULT_SPEED = 70    # % duty cycle


class BandController:
    def __init__(self):
        GPIO.setmode(GPIO.BCM)
        GPIO.setup(PIN_ENA, GPIO.OUT)
        GPIO.setup(PIN_IN1, GPIO.OUT)
        GPIO.setup(PIN_IN2, GPIO.OUT)
        GPIO.setup(PIN_LIMIT_LEFT, GPIO.IN, pull_up_down=GPIO.PUD_UP)
        GPIO.setup(PIN_LIMIT_RIGHT, GPIO.IN, pull_up_down=GPIO.PUD_UP)

        GPIO.output(PIN_IN1, GPIO.LOW)
        GPIO.output(PIN_IN2, GPIO.LOW)
        self._pwm = GPIO.PWM(PIN_ENA, PWM_FREQ)
        self._pwm.start(0)

    # ------------------------------------------------------------------
    def _set_direction(self, direction):
        if direction == "left":
            GPIO.output(PIN_IN1, GPIO.HIGH)
            GPIO.output(PIN_IN2, GPIO.LOW)
        elif direction == "right":
            GPIO.output(PIN_IN1, GPIO.LOW)
            GPIO.output(PIN_IN2, GPIO.HIGH)
        else:  # stop
            GPIO.output(PIN_IN1, GPIO.LOW)
            GPIO.output(PIN_IN2, GPIO.LOW)

    def stop(self):
        self._pwm.ChangeDutyCycle(0)
        self._set_direction("stop")

    def is_left_limit_pressed(self):
        return GPIO.input(PIN_LIMIT_LEFT) == GPIO.LOW

    def is_right_limit_pressed(self):
        return GPIO.input(PIN_LIMIT_RIGHT) == GPIO.LOW

    def move(self, direction, speed=DEFAULT_SPEED, seconds=None):
        """Mueve el carro en 'direction' ('left'/'right') hasta que:
        - se cumplan `seconds` (si se especifica), o
        - se presione el fin de carrera correspondiente, o
        - no se especifique nada y quede moviéndose hasta el fin de carrera.
        """
        if direction == "left" and self.is_left_limit_pressed():
            print("Ya está en el límite izquierdo, no me muevo más.")
            return
        if direction == "right" and self.is_right_limit_pressed():
            print("Ya está en el límite derecho, no me muevo más.")
            return

        self._set_direction(direction)
        self._pwm.ChangeDutyCycle(speed)

        start = time.time()
        try:
            while True:
                if direction == "left" and self.is_left_limit_pressed():
                    print("Límite izquierdo alcanzado.")
                    break
                if direction == "right" and self.is_right_limit_pressed():
                    print("Límite derecho alcanzado.")
                    break
                if seconds is not None and (time.time() - start) >= seconds:
                    break
                time.sleep(0.01)
        finally:
            self.stop()

    def home(self, speed=DEFAULT_SPEED):
        """Lleva el carro al extremo izquierdo (posición de referencia 'home')."""
        self.move("left", speed=speed, seconds=None)

    def cleanup(self):
        self.stop()
        self._pwm.stop()
        GPIO.cleanup()
