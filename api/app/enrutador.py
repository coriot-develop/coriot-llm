"""Enrutador de Coriot_IA: elige perfil y modelo a partir de config/modelos.yaml."""
import os
import re
import unicodedata
from pathlib import Path

import yaml

RUTA_MATRIZ = Path(os.getenv("MATRIZ_MODELOS", Path(__file__).resolve().parent.parent / "config" / "modelos.yaml"))
MOTORES = {"ollama", "lmstudio"}
PERFILES = {"rapido", "general", "vision", "analisis"}
CORTESIA = {
    "hola", "holi", "buenas", "buenos", "buen", "dia", "dias", "tardes", "noches", "que", "tal", "como",
    "estas", "muy", "bien", "gracias", "muchas", "de", "nada", "ok", "vale", "listo", "perfecto",
    "chao", "adios", "saludos", "a", "todos", "claude", "coriot", "ia",
    "hi", "hello", "hey", "thanks", "thank", "you", "bye", "good", "morning", "afternoon", "evening",
}


def cargar_matriz(ruta=RUTA_MATRIZ):
    """Lee y valida la matriz. Falla con un mensaje claro si algo no cuadra."""
    with open(ruta, encoding="utf-8") as f:
        m = yaml.safe_load(f)
    modelos = m.get("modelos") or {}
    perfiles = m.get("perfiles") or {}
    for nombre, datos in modelos.items():
        if datos.get("motor") not in MOTORES:
            raise ValueError(f"Modelo '{nombre}': motor desconocido '{datos.get('motor')}'")
    for perfil, lista in perfiles.items():
        if perfil not in PERFILES:
            raise ValueError(f"Perfil desconocido '{perfil}'")
        if not lista:
            raise ValueError(f"El perfil '{perfil}' no tiene modelos")
        for c in lista:
            if c not in modelos:
                raise ValueError(f"El perfil '{perfil}' usa '{c}', que no está en 'modelos'")
    falta = PERFILES - set(perfiles)
    if falta:
        raise ValueError(f"Faltan perfiles en la matriz: {sorted(falta)}")
    return m


def perfil_de_modelo(model):
    """'auto' -> (True, None); 'auto:analisis' -> (True, 'analisis'); otro nombre -> (False, None)."""
    if model == "auto":
        return True, None
    if model.startswith("auto:"):
        p = model.split(":", 1)[1]
        if p not in PERFILES:
            raise ValueError(f"Perfil desconocido '{p}'. Usa uno de: {', '.join(sorted(PERFILES))}")
        return True, p
    return False, None


def _normalizar(texto):
    t = unicodedata.normalize("NFKD", texto.lower())
    return "".join(c for c in t if not unicodedata.combining(c))


def clasificar(mensajes, think=False, perfil_pedido=None):
    """Devuelve el perfil para la petición usando reglas simples."""
    if perfil_pedido:
        return perfil_pedido
    if any(getattr(m, "imagenes", None) for m in mensajes):
        return "vision"
    if think:
        return "analisis"
    ultimo = next((m.content for m in reversed(mensajes) if m.role == "user"), "")
    texto = _normalizar(ultimo)
    palabras = re.findall(r"[a-z0-9]+", texto)
    pregunta = "?" in texto or "¿" in texto
    if palabras and len(palabras) <= 6 and not pregunta and all(p in CORTESIA for p in palabras):
        return "rapido"
    return "general"


def elegir_modelo(matriz, perfil, disponibles):
    """disponibles: {motor: conjunto de nombres, o None si el motor no responde}.
    Devuelve (modelo, motor) del primer candidato disponible, o None."""
    for nombre in matriz["perfiles"][perfil]:
        motor = matriz["modelos"][nombre]["motor"]
        if nombre in (disponibles.get(motor) or ()):
            return nombre, motor
    return None
