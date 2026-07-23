import math
import os
import time
import tkinter as tk
from tkinter import ttk

from config import TOUCH_SCREEN_WIDTH, TOUCH_SCREEN_HEIGHT
from drinks import drink_list

ICONS_DIR = os.path.join(os.path.dirname(__file__), "assets", "drinks")
ICON_SIZE = 64  # px, tamaño de despliegue en la tile (los PNG fuente son de 160x160)

# ----------------------------------------------------------------------
# Tema visual — pensado para el panel DSI 7'' 800x480 capacitivo:
# alto contraste (se lee bajo luz de bar/discoteca), sin dependencia del
# cursor de mouse (hover no existe en touch), y objetivos táctiles grandes
# (mínimo ~70px de alto, muy por encima del mínimo táctil recomendado).
# ----------------------------------------------------------------------
BG = "#0b0b0f"
PANEL = "#17171f"
PANEL_LIGHT = "#20202b"
ACCENT = "#e3b341"
ACCENT_DIM = "#8a6a24"
TEXT = "#f5f5f7"
TEXT_DIM = "#9a9aa5"
DISABLED = "#3a3a42"
DISABLED_TEXT = "#6a6a75"
DANGER = "#b3413a"

FONT_FAMILY = "DejaVu Sans"

STATE_LABELS = {
    "idle": "🍹 Di 'Hey MIA' o toca una bebida",
    "listening": "🎤 Escuchando...",
    "thinking": "🧠 Pensando...",
    "speaking": "🗣️ Hablando...",
    "vision": "👁️ Mirando...",
    "pouring": "🍸 Preparando bebida...",
    "pouring_progress": "🍸 Sirviendo...",
}

# Estados que usan la pantalla grande de "status" (icono + texto centrado)
# en vez del menú de bebidas o la barra de progreso.
STATUS_ICONS = {
    "listening": "🎤",
    "thinking": "🧠",
    "vision": "👁️",
    "speaking": "🗣️",
}


class TouchUI:
    """Interfaz táctil nativa para el panel DSI 7'' (800x480, capacitivo, ft5x06).

    Reemplaza a un navegador en modo kiosko: corre en el mismo proceso de
    Python sin motor de renderizado web, clave para no exceder la RAM
    disponible en un Raspberry Pi 3 (1GB) al usarlo junto con el resto de
    MIA (Gemini, memoria, visión).

    Pantallas (una sola ventana, se intercambia el contenido central):
    - Menú:      grid de bebidas de drinks.py + acceso a limpieza de bombas.
    - Estado:    icono + texto grande mientras MIA escucha/piensa/habla/mira.
    - Sirviendo: nombre de la bebida + barra de progreso en tiempo real.

    Los botones inyectan directo en Ear.audio_queue / lo activan, igual que
    lo hace el push-to-talk de server.py — no dependen de la wake word ni
    del micrófono para funcionar.
    """

    def __init__(self, assistant):
        self.assistant = assistant
        self._cleaning = False
        self._icon_refs = []  # evita que Tkinter recolecte las PhotoImage (deben seguir vivas)

        self.root = tk.Tk()
        self.root.title("MIA")
        self.root.configure(bg=BG)
        self.root.geometry(f"{TOUCH_SCREEN_WIDTH}x{TOUCH_SCREEN_HEIGHT}")
        self.root.attributes("-fullscreen", True)
        self.root.config(cursor="none")  # sin cursor de mouse: la entrada es táctil
        self.root.bind("<Escape>", lambda e: self._on_exit())  # salida rápida en pruebas de escritorio

        self.state_var = tk.StringVar(value=STATE_LABELS["idle"])
        self.response_var = tk.StringVar(value="")
        self.status_icon_var = tk.StringVar(value="")
        self.status_text_var = tk.StringVar(value="")
        self.pouring_name_var = tk.StringVar(value="")
        self.pouring_pct_var = tk.StringVar(value="0%")
        self.clock_var = tk.StringVar(value="")

        self._style = ttk.Style(self.root)
        self._style.theme_use("clam")
        self._style.configure(
            "MIA.Horizontal.TProgressbar",
            troughcolor=PANEL_LIGHT, background=ACCENT,
            bordercolor=PANEL_LIGHT, lightcolor=ACCENT, darkcolor=ACCENT,
        )

        self._build_ui()
        self._show_frame("menu")
        self._tick_clock()

        assistant.on_state_change = self._on_state_change

    # ------------------------------------------------------------------
    # Construcción de widgets
    # ------------------------------------------------------------------

    def _build_ui(self):
        self._build_topbar()
        self._build_content_area()
        self._build_bottombar()

    def _build_topbar(self):
        bar = tk.Frame(self.root, bg=PANEL, height=56)
        bar.pack(side="top", fill="x")
        bar.pack_propagate(False)

        tk.Label(
            bar, textvariable=self.state_var, font=(FONT_FAMILY, 15, "bold"),
            fg=TEXT, bg=PANEL, anchor="w",
        ).pack(side="left", padx=18)

        tk.Label(
            bar, textvariable=self.clock_var, font=(FONT_FAMILY, 15),
            fg=TEXT_DIM, bg=PANEL, anchor="e",
        ).pack(side="right", padx=18)

    def _build_content_area(self):
        self.content = tk.Frame(self.root, bg=BG)
        self.content.pack(side="top", fill="both", expand=True)

        self.frames = {
            "menu": self._build_menu_frame(self.content),
            "status": self._build_status_frame(self.content),
            "pouring": self._build_pouring_frame(self.content),
        }
        for frame in self.frames.values():
            frame.place(relx=0, rely=0, relwidth=1, relheight=1)

    def _build_menu_frame(self, parent):
        frame = tk.Frame(parent, bg=BG)

        grid = tk.Frame(frame, bg=BG)
        grid.pack(expand=True, fill="both", padx=14, pady=12)

        tiles = list(drink_list) + [{"name": "__clean__"}]
        columns = 3
        rows = math.ceil(len(tiles) / columns)
        for c in range(columns):
            grid.columnconfigure(c, weight=1, uniform="col")
        for r in range(rows):
            grid.rowconfigure(r, weight=1, uniform="row")

        self.drink_tiles = {}
        for i, tile in enumerate(tiles):
            row, col = divmod(i, columns)
            if tile["name"] == "__clean__":
                widget = self._make_clean_tile(grid)
            else:
                widget = self._make_drink_tile(grid, tile)
            widget.grid(row=row, column=col, sticky="nsew", padx=8, pady=8)

        return frame

    def _load_icon(self, filename):
        """Carga un PNG de assets/drinks/ como PhotoImage (64x64, desde fuente 128x128).

        Si el archivo no existe (ícono aún no generado para ese trago), retorna
        None — el llamador debe caer de vuelta al emoji, nunca romper la UI.
        """
        path = os.path.join(ICONS_DIR, filename)
        try:
            img = tk.PhotoImage(file=path).subsample(2, 2)
        except tk.TclError:
            return None
        self._icon_refs.append(img)  # mantener referencia viva
        return img

    def _make_drink_tile(self, parent, drink):
        ingredients_txt = " + ".join(
            f"{name.capitalize()} {ml}ml" for name, ml in drink["ingredients"].items()
        )
        btn = tk.Button(
            parent, bg=PANEL, activebackground=PANEL_LIGHT,
            bd=0, highlightthickness=0, cursor="none",
            command=lambda d=drink: self._on_drink_pressed(d),
        )

        icon = self._load_icon(drink["icon"]) if drink.get("icon") else None
        if icon:
            tk.Label(btn, image=icon, bg=PANEL).pack(pady=(10, 0))
            name_text = drink["name"]
        else:
            name_text = f"🍹 {drink['name']}"

        tk.Label(
            btn, text=name_text, font=(FONT_FAMILY, 15, "bold"),
            fg=TEXT, bg=PANEL,
        ).pack(pady=(8 if icon else 14, 2))
        tk.Label(
            btn, text=ingredients_txt, font=(FONT_FAMILY, 10),
            fg=TEXT_DIM, bg=PANEL, wraplength=210,
        ).pack(pady=(0, 10 if icon else 12))

        self.drink_tiles[drink["name"]] = btn
        self._refresh_drink_tile(drink, btn)
        return btn

    def _make_clean_tile(self, parent):
        btn = tk.Button(
            parent, bg=PANEL, activebackground=PANEL_LIGHT,
            bd=0, highlightthickness=0, cursor="none",
            command=self._on_clean_pressed,
        )

        icon = self._load_icon("clean.png")
        if icon:
            tk.Label(btn, image=icon, bg=PANEL).pack(pady=(10, 0))
            title_text = "Limpiar bombas"
        else:
            title_text = "🧽 Limpiar bombas"

        tk.Label(
            btn, text=title_text, font=(FONT_FAMILY, 15, "bold"),
            fg=TEXT, bg=PANEL,
        ).pack(pady=(8 if icon else 14, 2))
        tk.Label(
            btn, text="Enjuaga las 8 mangueras", font=(FONT_FAMILY, 10),
            fg=TEXT_DIM, bg=PANEL,
        ).pack(pady=(0, 10 if icon else 12))

        self.clean_tile = btn
        self._refresh_clean_tile()
        return btn

    def _build_status_frame(self, parent):
        frame = tk.Frame(parent, bg=BG)

        tk.Label(
            frame, textvariable=self.status_icon_var, font=(FONT_FAMILY, 64),
            fg=ACCENT, bg=BG,
        ).pack(pady=(50, 10))

        tk.Label(
            frame, textvariable=self.status_text_var, font=(FONT_FAMILY, 17),
            fg=TEXT, bg=BG, wraplength=TOUCH_SCREEN_WIDTH - 60, justify="center",
        ).pack(padx=30)

        return frame

    def _build_pouring_frame(self, parent):
        frame = tk.Frame(parent, bg=BG)

        tk.Label(
            frame, text="🍸", font=(FONT_FAMILY, 56), fg=ACCENT, bg=BG,
        ).pack(pady=(40, 6))

        tk.Label(
            frame, textvariable=self.pouring_name_var, font=(FONT_FAMILY, 20, "bold"),
            fg=TEXT, bg=BG,
        ).pack(pady=(0, 20))

        self.progress_bar = ttk.Progressbar(
            frame, style="MIA.Horizontal.TProgressbar",
            orient="horizontal", length=520, mode="determinate", maximum=100,
        )
        self.progress_bar.pack(pady=6)

        tk.Label(
            frame, textvariable=self.pouring_pct_var, font=(FONT_FAMILY, 14),
            fg=TEXT_DIM, bg=BG,
        ).pack(pady=6)

        return frame

    def _build_bottombar(self):
        bar = tk.Frame(self.root, bg=PANEL, height=88)
        bar.pack(side="bottom", fill="x")
        bar.pack_propagate(False)

        buttons = [
            ("🎤 Hablar", self._on_talk_pressed, ACCENT_DIM),
            ("👁️ Mirar", self._on_vision_pressed, ACCENT_DIM),
            ("🏠 Menú", self._on_menu_pressed, ACCENT_DIM),
            ("✕ Salir", self._on_exit, DANGER),
        ]
        for text, cmd, color in buttons:
            tk.Button(
                bar, text=text, font=(FONT_FAMILY, 15, "bold"),
                fg=TEXT, bg=PANEL_LIGHT, activebackground=color,
                bd=0, highlightthickness=0, cursor="none",
                width=10, height=2, command=cmd,
            ).pack(side="left", expand=True, fill="both", padx=6, pady=10)

    # ------------------------------------------------------------------
    # Navegación entre pantallas
    # ------------------------------------------------------------------

    def _show_frame(self, name):
        self.frames[name].lift()

    def _tick_clock(self):
        self.clock_var.set(time.strftime("%H:%M"))
        self.root.after(1000, self._tick_clock)

    # ------------------------------------------------------------------
    # Botones táctiles
    # ------------------------------------------------------------------

    def _on_talk_pressed(self):
        """Simula la wake word: activa a Ear para que capture el próximo comando."""
        self.assistant.set_state("listening")
        self.assistant.ear.is_activated = True

    def _on_vision_pressed(self):
        self.assistant.ear.audio_queue.put("mira esto y dime qué ves")

    def _on_menu_pressed(self):
        self._show_frame("menu")

    def _on_drink_pressed(self, drink):
        pump_controller = getattr(self.assistant, "pump_controller", None)
        if not pump_controller or not pump_controller.can_make(drink):
            return
        # Mismo mecanismo que el push-to-talk: se inyecta como si el usuario
        # lo hubiera pedido por voz, así el routing de assistant.py (DRINK_KEYWORDS
        # + pump_controller.find_drink) decide de forma determinística qué bomba activar.
        self.assistant.ear.audio_queue.put(f"hazme un {drink['name']}")

    def _on_clean_pressed(self):
        pump_controller = getattr(self.assistant, "pump_controller", None)
        if not pump_controller or self._cleaning:
            return
        self._show_confirm(
            "¿Enjuagar las 8 bombas?\nColoca antes todas las mangueras en agua.",
            on_confirm=self._start_cleaning,
        )

    def _start_cleaning(self):
        import threading

        self._cleaning = True
        self._refresh_clean_tile()
        self.pouring_name_var.set("Limpiando bombas...")
        self.pouring_pct_var.set("0%")
        self.progress_bar["value"] = 0
        self._show_frame("pouring")

        def worker():
            pump_controller = self.assistant.pump_controller
            ok, error = pump_controller.clean(
                on_progress=lambda pct: self.root.after(0, self._update_progress, pct)
            )
            self.root.after(0, self._finish_cleaning, ok, error)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_cleaning(self, ok, error):
        self._cleaning = False
        self._refresh_clean_tile()
        self._show_frame("menu")

    def _on_exit(self):
        self.assistant.stop()
        self.root.quit()

    # ------------------------------------------------------------------
    # Confirmación táctil (los diálogos nativos de tkinter tienen botones
    # demasiado pequeños para un panel capacitivo)
    # ------------------------------------------------------------------

    def _show_confirm(self, message, on_confirm):
        overlay = tk.Frame(self.root, bg=BG)
        overlay.place(relx=0, rely=0, relwidth=1, relheight=1)

        box = tk.Frame(overlay, bg=PANEL)
        box.place(relx=0.5, rely=0.5, anchor="center", width=560, height=260)

        tk.Label(
            box, text=message, font=(FONT_FAMILY, 16), fg=TEXT, bg=PANEL,
            wraplength=500, justify="center",
        ).pack(pady=(30, 20), padx=20)

        actions = tk.Frame(box, bg=PANEL)
        actions.pack(pady=10)

        def confirm():
            overlay.destroy()
            on_confirm()

        tk.Button(
            actions, text="Sí, limpiar", font=(FONT_FAMILY, 15, "bold"),
            fg=TEXT, bg=DANGER, activebackground=DANGER,
            bd=0, highlightthickness=0, cursor="none",
            width=12, height=2, command=confirm,
        ).pack(side="left", padx=14)

        tk.Button(
            actions, text="Cancelar", font=(FONT_FAMILY, 15, "bold"),
            fg=TEXT, bg=PANEL_LIGHT, activebackground=PANEL_LIGHT,
            bd=0, highlightthickness=0, cursor="none",
            width=12, height=2, command=overlay.destroy,
        ).pack(side="left", padx=14)

    # ------------------------------------------------------------------
    # Refresco visual de las tiles del menú (disponibilidad de bombas)
    # ------------------------------------------------------------------

    def _refresh_drink_tile(self, drink, btn):
        pump_controller = getattr(self.assistant, "pump_controller", None)
        available = bool(pump_controller) and pump_controller.can_make(drink)
        bg = PANEL if available else DISABLED
        fg = TEXT if available else DISABLED_TEXT
        btn.configure(bg=bg, state="normal" if available else "disabled")
        for child in btn.winfo_children():
            child.configure(bg=bg, fg=fg if isinstance(child, tk.Label) else None)

    def _refresh_clean_tile(self):
        pump_controller = getattr(self.assistant, "pump_controller", None)
        available = bool(pump_controller) and not self._cleaning
        bg = PANEL if available else DISABLED
        fg = TEXT if available else DISABLED_TEXT
        self.clean_tile.configure(bg=bg, state="normal" if available else "disabled")
        for child in self.clean_tile.winfo_children():
            child.configure(bg=bg, fg=fg)

    # ------------------------------------------------------------------
    # Estado — assistant.py llama esto desde sus propios hilos, así que
    # se reenvía al hilo de Tkinter con root.after() antes de tocar widgets.
    # ------------------------------------------------------------------

    def _on_state_change(self, new_state, data=None):
        self.root.after(0, self._update_ui, new_state, data)

    def _update_ui(self, new_state, data):
        if new_state == "audio_payload_chunk":
            return  # streaming de audio para la UI web; no aplica al panel táctil

        label = STATE_LABELS.get(new_state, new_state)
        if new_state == "pouring" and data:
            label = f"🍸 Preparando {data}..."
        elif new_state == "pouring_progress" and data is not None:
            label = f"🍸 Sirviendo... {data}%"
        self.state_var.set(label)

        if new_state in STATUS_ICONS:
            self.status_icon_var.set(STATUS_ICONS[new_state])
            if new_state == "speaking" and isinstance(data, dict):
                self.status_text_var.set(data.get("text", ""))
            elif new_state == "thinking" and isinstance(data, str):
                self.status_text_var.set(f"Tú: {data}")
            elif new_state == "vision" and isinstance(data, str):
                self.status_text_var.set(f"Tú: {data}")
            else:
                self.status_text_var.set("")
            self._show_frame("status")

        elif new_state == "pouring":
            self.pouring_name_var.set(f"Preparando {data}..." if data else "Preparando...")
            self.pouring_pct_var.set("0%")
            self.progress_bar["value"] = 0
            self._show_frame("pouring")

        elif new_state == "pouring_progress":
            self._update_progress(data)

        elif new_state == "idle":
            self.response_var.set("")
            self.status_text_var.set("")
            for name, btn in self.drink_tiles.items():
                drink = next(d for d in drink_list if d["name"] == name)
                self._refresh_drink_tile(drink, btn)
            self._refresh_clean_tile()
            self._show_frame("menu")

    def _update_progress(self, pct):
        pct = pct or 0
        self.progress_bar["value"] = pct
        self.pouring_pct_var.set(f"{pct}%")

    def run(self):
        self.root.mainloop()
