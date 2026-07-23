import json
import os
import random
import re
import unicodedata

from google import genai
from google.genai import types
from google.genai.errors import APIError

from config import (
    GEMINI_API_KEY, GEMINI_TEXT_MODEL,
    LLM_CONTEXT_SIZE, LLM_TEMPERATURE,
    MAX_HISTORY_TURNS, MIA_SYSTEM_PROMPT,
    MEMORY_ENABLED, BRAIN_TIMEOUT, ROBOT_ENABLED,
    MIA_GREETING_TEMPLATES
)
from memory import Memory


class Brain:
    """Genera respuestas usando la API gratuita de Gemini (Google).

    Combina:
    - Conversación + memoria dual (corto y largo plazo), igual que antes.
    - Inventario de bebidas real (inventario.json, sincronizado desde config.py)
      inyectado siempre en el prompt para que MIA nunca ofrezca ni "prepare"
      algo que no está en el menú.
    - Detección determinística (por texto, no por el LLM) de intención de
      preparar un trago, para que assistant.py pueda disparar robot_control.py
      de forma predecible y auditable.
    """

    def __init__(self):
        if not GEMINI_API_KEY:
            print("⚠️ GEMINI_API_KEY no está configurada (variable de entorno).")
            print("   Consigue una gratis en https://aistudio.google.com/apikey")

        self.model = GEMINI_TEXT_MODEL
        self.client = genai.Client(api_key=GEMINI_API_KEY)

        # Historial de sesión actual (corto plazo)
        self._history = []

        # Memoria a largo plazo
        self.memory = None
        if MEMORY_ENABLED:
            try:
                self.memory = Memory()
            except Exception as e:
                print(f"⚠️ Error inicializando memoria: {e}")
                print("   MIA funcionará sin memoria a largo plazo")

        self._test_connection()

    # ------------------------------------------------------------------
    # Conexión
    # ------------------------------------------------------------------

    def _test_connection(self):
        """Verifica que la API de Gemini responda con la key configurada"""
        print(f"🧠 Conectando con Gemini API ({self.model})...")
        try:
            self.client.models.generate_content(
                model=self.model,
                contents="ping",
                config=types.GenerateContentConfig(
                    max_output_tokens=5,
                    thinking_config=types.ThinkingConfig(thinking_budget=0),
                ),
            )
            print("✅ Conexión con Gemini exitosa")
        except APIError as e:
            print(f"⚠️ Error conectando con Gemini: {e}")
            print("   Verifica GEMINI_API_KEY y tu conexión a internet")

    def is_connected(self):
        """Verifica si la API de Gemini está disponible"""
        try:
            self.client.models.generate_content(
                model=self.model,
                contents="ping",
                config=types.GenerateContentConfig(
                    max_output_tokens=5,
                    thinking_config=types.ThinkingConfig(thinking_budget=0),
                ),
            )
            return True
        except Exception:
            return False

    # ------------------------------------------------------------------
    # Historial de sesión (corto plazo)
    # ------------------------------------------------------------------

    def _add_to_history(self, role, content):
        """Agrega un mensaje al historial de sesión"""
        self._history.append({"role": role, "content": content})

        # Mantener solo los últimos N turnos (1 turno = user + assistant)
        max_messages = MAX_HISTORY_TURNS * 2
        if len(self._history) > max_messages:
            self._history = self._history[-max_messages:]

    def _format_history(self):
        """Formatea el historial como texto para incluir en el prompt"""
        if not self._history:
            return ""

        lines = []
        for msg in self._history:
            if msg["role"] == "user":
                lines.append(f"Usuario: {msg['content']}")
            else:
                lines.append(f"MIA: {msg['content']}")

        return "\n".join(lines)

    def clear_history(self):
        """Limpia el historial de sesión"""
        self._history.clear()

    # ------------------------------------------------------------------
    # Inventario de bebidas (fuente de verdad: inventario.json, ver config.py)
    # ------------------------------------------------------------------

    @staticmethod
    def _normalize(text):
        text = unicodedata.normalize("NFD", text or "")
        text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
        return text.lower().strip()

    def _load_inventory(self):
        """Lee inventario.json (regenerado por config.py a partir de BOMBAS_CONFIG/RECETAS_COCTELES)."""
        if not ROBOT_ENABLED:
            return {"ingredientes": [], "disponibles": []}

        try:
            inv_path = os.path.join(os.path.dirname(__file__), "inventario.json")
            with open(inv_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            disponibles = []
            for item in data.get("bebidas", []):
                ingredientes_list = item.get("ingredientes_necesarios", [])
                ing_str = ", ".join(ing.get("ingrediente", "") for ing in ingredientes_list)
                disponibles.append({
                    "nombre": item.get("nombre", ""),
                    "descripcion": f"Lleva {ing_str}",
                })

            return {
                "ingredientes": data.get("ingredientes_conectados", []),
                "disponibles": disponibles,
            }
        except Exception as e:
            print(f"⚠️ Error cargando inventario.json: {e}")
            return {"ingredientes": [], "disponibles": []}

    def _format_inventory_context(self, inv_data):
        if not inv_data:
            return ""

        ingredientes_str = ", ".join(inv_data.get("ingredientes", []))
        disponibles = [
            f"{d['nombre']} ({d.get('descripcion', '')})" for d in inv_data.get("disponibles", [])
        ]
        disponibles_str = ", ".join(disponibles) if disponibles else "Ninguno"

        return f"Ingredientes en barra: {ingredientes_str}\nCócteles disponibles para preparar: {disponibles_str}"

    # ------------------------------------------------------------------
    # Detección de intención (determinística, no depende del LLM)
    # ------------------------------------------------------------------

    def _is_prepare_request(self, normalized_text):
        prepare_words = [
            "prepara", "preparame", "preparar", "sirve", "sirveme",
            "servime", "hazme", "hacerme", "quiero tomar", "quiero beber",
            "quiero un", "quiero una", "dame un", "dame una",
        ]
        return any(word in normalized_text for word in prepare_words)

    def _extract_memory_fact(self, user_input):
        patterns = [
            r"\brecuerda\s+que\s+(.+)",
            r"\brecuérdame\s+que\s+(.+)",
            r"\bacuerdate\s+de\s+que\s+(.+)",
            r"\bacuérdate\s+de\s+que\s+(.+)",
            r"\bmemoriza\s+que\s+(.+)",
            r"\bguarda\s+que\s+(.+)",
            r"\baprende\s+que\s+(.+)",
        ]
        for pattern in patterns:
            match = re.search(pattern, user_input, flags=re.IGNORECASE)
            if match:
                return match.group(1).strip(" .,:;")
        return ""

    def _is_recall_request(self, normalized_text):
        recall_words = [
            "recuerdas", "que recuerdas", "te acuerdas",
            "que te dije", "que sabes de mi", "mis recuerdos",
            "mi memoria", "busca en tu memoria",
        ]
        return any(word in normalized_text for word in recall_words)

    # ------------------------------------------------------------------
    # Generación de respuestas
    # ------------------------------------------------------------------

    def think_about_vision(self, visual_description):
        """MIA observa algo y hace un comentario proactivo (sarcástico)"""
        print("🧠 MIA observa y piensa...")

        prompt = f"""{MIA_SYSTEM_PROMPT}

Tu nervio óptico te informa que el usuario está haciendo esto: '{visual_description}'

Haz un comentario breve y sarcástico (1-2 oraciones máximo) sobre lo que ves.
No des explicaciones largas, solo el comentario directo."""

        try:
            response = self.client.models.generate_content(
                model=self.model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=LLM_TEMPERATURE,
                    max_output_tokens=150,
                    thinking_config=types.ThinkingConfig(thinking_budget=0),
                ),
            )
            text = (response.text or "").strip()
        except APIError as e:
            print(f"❌ Error en Gemini: {e}")
            text = ""

        if text:
            print(f"🧠 MIA piensa: {text}")
        else:
            text = "Hmm, estoy teniendo problemas para pensar..."

        return text

    def greeting_text(self):
        """Saludo al detectar la wake word ('Hey MIA').

        Deliberadamente NO llama a Gemini: se dice apenas se detecta la wake
        word, así que tiene que salir rápido. Usa una plantilla con variación
        + el menú real (inventario.json), no texto fijo, para no sonar robótica
        ni quedar desactualizada si cambian las recetas.
        """
        inv_data = self._load_inventory()
        names = [d.get("nombre", "") for d in inv_data.get("disponibles", []) if d.get("nombre")]
        menu_str = ", ".join(names) if names else "algunas opciones de la barra"
        template = random.choice(MIA_GREETING_TEMPLATES)
        return template.format(menu=menu_str)

    def introduce(self):
        """Presentación completa de MIA al arrancar (una vez por sesión).

        A diferencia de greeting_text(), acá sí vale la pena una llamada a
        Gemini: solo ocurre al iniciar el proceso, así que la latencia no
        afecta la fluidez de una conversación en curso.
        """
        print("🧠 MIA se está presentando...")
        inv_data = self._load_inventory()
        menu_context = self._format_inventory_context(inv_data)

        prompt = f"""{MIA_SYSTEM_PROMPT}

Te acabas de encender por primera vez en esta sesión. Preséntate ante quien te escucha: di tu
nombre, que eres una IA bartender, y menciona 2 o 3 cócteles de tu menú real para abrir el apetito.
Cierra invitando a decir 'Hey MIA' para pedir algo. Máximo 3-4 oraciones. No hace falta la etiqueta
de emoción en esta respuesta.

{f'[MENÚ REAL]{chr(10)}{menu_context}' if menu_context else ''}"""

        try:
            response = self.client.models.generate_content(
                model=self.model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=LLM_TEMPERATURE,
                    max_output_tokens=200,
                    thinking_config=types.ThinkingConfig(thinking_budget=0),
                ),
            )
            text = (response.text or "").strip()
        except APIError as e:
            print(f"❌ Error generando la presentación: {e}")
            text = ""

        # Por si el modelo igual agrega la etiqueta de emoción por hábito
        text = re.sub(r'\[EMOCI[OÓ]N:\s*[A-Za-zÁÉÍÓÚáéíóúÑñ]+\]', '', text, flags=re.IGNORECASE).strip()

        if not text:
            text = "¡Hola! Soy MIA, tu bartender con inteligencia artificial. Di 'Hey MIA' para pedirme algo."

        print(f"🧠 MIA dice: {text}")
        return text

    def respond_to_user(self, user_input, visual_context=""):
        """Responde a un comando/pregunta del usuario con memoria dual + inventario real.

        1. Detecta si hay que guardar un hecho nuevo ("recuerda que...")
        2. Carga el inventario real y detecta si el usuario pide preparar un trago
        3. Busca recuerdos relevantes en la memoria (largo plazo), si aplica
        4. Genera respuesta en streaming con Gemini
        5. Si detectó intención de preparar y el modelo no incluyó la etiqueta
           [ROBOT:PREPARAR:<trago>], la fuerza al final (red de seguridad)
        6. Almacena la interacción en memoria
        """
        print("🧠 MIA procesa tu pregunta...")

        normalized_input = self._normalize(user_input)

        # --- Guardar un hecho nuevo en memoria a largo plazo, si corresponde ---
        memory_fact = self._extract_memory_fact(user_input)
        if memory_fact:
            self.learn_fact(memory_fact, category="usuario")

        # --- Inventario real (siempre presente, para que MIA no alucine el menú) ---
        inv_data = self._load_inventory()
        drinks_disponibles = inv_data.get("disponibles", [])

        # --- Detectar pedido de preparar un trago específico del menú real ---
        target_prepare_drink = None
        if self._is_prepare_request(normalized_input):
            for d in drinks_disponibles:
                name = d.get("nombre", "")
                if name and self._normalize(name) in normalized_input:
                    target_prepare_drink = name
                    break

            if not target_prepare_drink:
                generic_words = ["sorprendeme", "sorprende", "random", "aleatorio", "recomienda", "cual sea", "algo", "un trago", "un coctel", "una bebida"]
                if any(w in normalized_input for w in generic_words) and drinks_disponibles:
                    target_prepare_drink = random.choice(drinks_disponibles).get("nombre")

        # --- Recuerdos relevantes (largo plazo), solo si la consulta es sobre el pasado ---
        memory_context = ""
        is_recall = self._is_recall_request(normalized_input) or "recuerda que" in normalized_input
        if self.memory and is_recall:
            memory_context = self.memory.format_memories_for_prompt(user_input)
            if memory_context:
                print("🧬 Recuerdos relevantes encontrados y cargados en contexto")

        # --- Menú/inventario (siempre, para que MIA nunca ofrezca lo que no tiene) ---
        menu_context = self._format_inventory_context(inv_data)
        if menu_context:
            print("🍹 Inyectando inventario y bebidas disponibles en el prompt.")

        # --- Historial de sesión (corto plazo) ---
        history_text = self._format_history()

        # --- Construir prompt enriquecido ---
        prompt = f"{MIA_SYSTEM_PROMPT}\n\n"

        if memory_context:
            prompt += f"[MEMORIA A LARGO PLAZO]\n{memory_context}\n\n"
        if menu_context:
            prompt += f"[MENÚ REAL DISPONIBLE]\n{menu_context}\n\n"
        if history_text:
            prompt += f"[CONVERSACIÓN ACTUAL]\n{history_text}\n\n"
        if visual_context:
            prompt += f"[CONTEXTO VISUAL]\n{visual_context}\n\n"

        if memory_fact:
            prompt += f"Nota: acabas de guardar el hecho '{memory_fact}' en tu memoria. Confírmalo amigablemente sin repetir la frase exacta.\n"
        if target_prepare_drink:
            prompt += f"Nota: confirma de forma amable y entusiasta que vas a preparar '{target_prepare_drink}' de inmediato.\n"

        prompt += f"\nEl usuario te dice: '{user_input}'\n\nResponde de forma breve, inteligente y con sarcasmo cuando sea apropiado."

        full_response = ""
        current_chunk = ""
        delimiters = [". ", "?", "!", "\n"]

        try:
            response_stream = self.client.models.generate_content_stream(
                model=self.model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=LLM_TEMPERATURE,
                    max_output_tokens=LLM_CONTEXT_SIZE,
                    # Sin "thinking": es charla de bartender, no razonamiento multi-paso,
                    # y cada token de pensamiento invisible suma latencia a una conversación
                    # de voz que necesita sentirse instantánea.
                    thinking_config=types.ThinkingConfig(thinking_budget=0),
                ),
            )

            for chunk in response_stream:
                text = chunk.text or ""
                current_chunk += text
                full_response += text

                if any(current_chunk.endswith(d) for d in delimiters):
                    if len(current_chunk.strip()) > 2:
                        yield current_chunk.strip()
                        current_chunk = ""
                elif ", " in current_chunk and len(current_chunk.split(",")[-2].strip()) > 25:
                    parts = current_chunk.rsplit(",", 1)
                    yield (parts[0].strip() + ",")
                    current_chunk = parts[1]

        except APIError as e:
            print(f"❌ Error en Gemini API: {e}")
            if not full_response.strip():
                yield "Se me cortó la conexión con Gemini. Intenta de nuevo en un momento."
                return

        if current_chunk.strip():
            yield current_chunk.strip()

        # Red de seguridad: si pidió preparar un trago y el modelo no incluyó
        # la etiqueta del robot, la forzamos para no perder la orden de hardware.
        if target_prepare_drink and f"[ROBOT:PREPARAR:{target_prepare_drink}]" not in full_response:
            robot_cmd = f" [ROBOT:PREPARAR:{target_prepare_drink}]"
            full_response += robot_cmd
            yield robot_cmd

        if full_response.strip():
            self._add_to_history("user", user_input)
            self._add_to_history("assistant", full_response)

            if self.memory:
                self.memory.store_conversation(user_input, full_response, visual_context)

    # ------------------------------------------------------------------
    # Gestión de conocimiento (enseñar a MIA)
    # ------------------------------------------------------------------

    def learn_fact(self, fact, category="general"):
        """Enseña un dato nuevo a MIA para que lo recuerde permanentemente."""
        if not self.memory:
            print("⚠️ Memoria no disponible")
            return False

        self.memory.store_knowledge(fact, category)
        return True

    def get_memory_stats(self):
        """Retorna estadísticas de la memoria"""
        if not self.memory:
            return {"conversations": 0, "knowledge": 0, "enabled": False}

        stats = self.memory.get_stats()
        stats["enabled"] = True
        return stats
