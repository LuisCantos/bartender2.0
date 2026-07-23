"""test_band.py — Prueba STANDALONE del motor de carro (banda reciclada de impresora).

Corre esto SOLO, sin el resto de MIA (sin main.py / assistant.py), para confirmar
que el motor se mueve bien con los pines de band_controller.py.

Si el motor se mueve al probarlo suelto (con una fuente/batería directo) pero NO
dentro del programa completo, las causas más comunes son:
  1. Conflicto de pines: revisa que PIN_ENA/IN1/IN2/limit switches (band_controller.py)
     no choquen con los pines de pump_config.json.
  2. Alimentación insuficiente: el motor NO debe alimentarse desde el Pi. El L298N
     necesita su propia fuente (misma de 12V de las bombas o una aparte), compartiendo
     solo GND con el Pi. Si el resto del programa ya tiene las bombas activas y todo
     tira de la misma fuente débil, el motor puede quedarse sin corriente.
  3. GPIO.cleanup() llamado en otro lado del programa antes de tiempo, que resetea
     los pines del motor a entrada/flotante.
"""
from band_controller import BandController


def main():
    band = BandController()
    try:
        while True:
            print("\n== Prueba de banda ==")
            print("i: mover izquierda 1s        d: mover derecha 1s")
            print("I: mover izquierda hasta fin de carrera")
            print("D: mover derecha hasta fin de carrera")
            print("h: home (ir al extremo izquierdo)")
            print("s: leer estado de los fines de carrera")
            print("q: salir")
            choice = input("> ").strip()

            if choice == "i":
                band.move("left", seconds=1.0)
            elif choice == "d":
                band.move("right", seconds=1.0)
            elif choice == "I":
                band.move("left")
            elif choice == "D":
                band.move("right")
            elif choice == "h":
                band.home()
            elif choice == "s":
                print(f"Límite izq: {band.is_left_limit_pressed()}  "
                      f"Límite der: {band.is_right_limit_pressed()}")
            elif choice == "q":
                break
    finally:
        band.cleanup()


if __name__ == "__main__":
    main()
