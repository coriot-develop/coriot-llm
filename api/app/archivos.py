"""Herramienta crear_archivo (API v0.9.0): archivos de texto descargables creados por el modelo.

El modelo nunca ejecuta nada: solo entrega un nombre y un texto, que se guardan tal cual
en ARCHIVOS_DIR/<código aleatorio>/<nombre> y se descargan como texto plano durante
CADUCIDAD_H horas. El código aleatorio del enlace es lo que protege la descarga.
"""
import json
import logging
import os
import re
import secrets
import shutil
import time
import unicodedata
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

log = logging.getLogger("uvicorn.error")

# Interruptor: "0" (o sin definir) deja la API exactamente como la v0.8.2.
ACTIVO = os.getenv("ARCHIVOS_ACTIVO", "0") == "1"
DIR = Path(os.getenv("ARCHIVOS_DIR", "/home/coriot-ia/coriot_ia/data/archivos"))
# Dirección con la que los usuarios llegan a la API desde su navegador (p. ej. http://10.10.10.x:8000)
URL_BASE = os.getenv("ARCHIVOS_URL_BASE", "").rstrip("/")
CADUCIDAD_H = float(os.getenv("ARCHIVOS_CADUCIDAD_H", "48"))
MAX_BYTES = int(os.getenv("ARCHIVOS_MAX_BYTES", str(200 * 1024)))
MAX_POR_RESPUESTA = 3
# Solo los modelos evaluados con la herramienta
MODELOS = {"gemma4:12b"}
EXTENSIONES = {".txt", ".md", ".csv", ".json", ".yaml", ".ino", ".c", ".cpp", ".h", ".py", ".sh", ".sql"}

NOMBRE_HERRAMIENTA = "crear_archivo"
HERRAMIENTA = {
    "type": "function",
    "function": {
        "name": NOMBRE_HERRAMIENTA,
        "description": (
            "Guarda un archivo de texto para que el usuario lo descargue. Úsala SOLO si el usuario "
            "pide explícitamente un archivo para descargar o guardar. Extensiones permitidas: "
            + ", ".join(sorted(EXTENSIONES)) + "."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "nombre": {"type": "string", "description": "Nombre del archivo con su extensión, p. ej. contador.ino"},
                "contenido": {"type": "string", "description": "Contenido completo del archivo, sin bloques ``` de Markdown"},
            },
            "required": ["nombre", "contenido"],
        },
    },
}

TOKEN = re.compile(r"^[A-Za-z0-9_-]{22}$")
NOMBRE_SEGURO = re.compile(r"^[A-Za-z0-9_-]{1,60}\.[a-z0-9]{1,5}$")
VALLA = re.compile(r"^\s*```[^\n]*\n(.*?)\n?```\s*$", re.S)

router = APIRouter()


class ErrorArchivo(ValueError):
    """Error con un mensaje para mostrar al usuario."""


def disponible(modelo):
    return ACTIVO and modelo in MODELOS


def limpiar_nombre(nombre):
    """Deja solo el nombre (sin rutas), sin tildes y con letras, números, - y _; exige extensión permitida."""
    nombre = str(nombre or "").replace("\\", "/").split("/")[-1].strip()
    base, punto, ext = nombre.rpartition(".")
    ext = ("." + ext.lower()) if punto else ""
    if ext not in EXTENSIONES:
        raise ErrorArchivo(f"la extensión «{ext or 'ninguna'}» no está permitida")
    base = unicodedata.normalize("NFKD", base)
    base = "".join(c for c in base if not unicodedata.combining(c))
    base = re.sub(r"[^A-Za-z0-9_-]+", "_", base).strip("_-")[:60] or "archivo"
    return base + ext


def quitar_valla(contenido):
    """Si el modelo envolvió el contenido en ```...```, lo quita."""
    m = VALLA.match(contenido)
    return m.group(1) if m else contenido


def guardar(nombre, contenido):
    """Guarda el archivo y devuelve (token, nombre_limpio, bytes)."""
    nombre = limpiar_nombre(nombre)
    if not isinstance(contenido, str) or not contenido.strip():
        raise ErrorArchivo("el contenido está vacío")
    datos = quitar_valla(contenido).encode("utf-8")
    if len(datos) > MAX_BYTES:
        raise ErrorArchivo(f"supera el límite de {MAX_BYTES // 1024} KB")
    token = secrets.token_urlsafe(16)
    carpeta = DIR / token
    carpeta.mkdir(parents=True, mode=0o750)
    (carpeta / nombre).write_bytes(datos)
    return token, nombre, len(datos)


def enlace(token, nombre):
    return f"{URL_BASE}/archivos/{token}/{nombre}"


def _argumentos(llamada):
    """Argumentos de una llamada a herramienta (Ollama los da como objeto; otros como texto JSON)."""
    f = llamada.get("function") or {}
    args = f.get("arguments") or {}
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            args = {}
    return f.get("name"), args if isinstance(args, dict) else {}


def _tamano(n):
    return f"{n} B" if n < 1024 else f"{n / 1024:.1f} KB".replace(".", ",")


def procesar(llamadas, usuario):
    """Ejecuta las llamadas a crear_archivo y devuelve el texto (Markdown) que se añade a la respuesta."""
    if not llamadas:
        return ""
    listos, errores = [], []
    for i, llamada in enumerate(llamadas):
        nombre_herr, args = _argumentos(llamada)
        if nombre_herr != NOMBRE_HERRAMIENTA:
            errores.append(f"se pidió una herramienta desconocida ({nombre_herr})")
            continue
        if i >= MAX_POR_RESPUESTA:
            errores.append(f"solo se crean {MAX_POR_RESPUESTA} archivos por respuesta; «{args.get('nombre')}» no se creó")
            continue
        try:
            token, nombre, n = guardar(args.get("nombre"), args.get("contenido"))
        except ErrorArchivo as e:
            errores.append(f"«{args.get('nombre')}»: {e}")
            continue
        except OSError as e:
            log.warning("archivo usuario=%s error=%s", usuario, type(e).__name__)
            errores.append(f"«{args.get('nombre')}»: no se pudo guardar")
            continue
        log.info("archivo usuario=%s nombre=%s bytes=%s", usuario, nombre, n)
        listos.append(f"- [Descargar {nombre}]({enlace(token, nombre)}) · {_tamano(n)}")
    texto = ""
    if listos:
        horas = f"{CADUCIDAD_H:g}"
        texto += f"\n\n📄 **Archivo listo** (disponible {horas} horas):\n" + "\n".join(listos)
    if errores:
        texto += "\n\n⚠️ No se pudo crear: " + "; ".join(errores) + "."
    return texto


def _caducado(ruta):
    return time.time() - ruta.stat().st_mtime > CADUCIDAD_H * 3600


def limpiar_antiguos():
    """Borra las carpetas de archivos caducados. Devuelve cuántas borró."""
    if not DIR.is_dir():
        return 0
    borradas = 0
    for carpeta in DIR.iterdir():
        try:
            if carpeta.is_dir() and TOKEN.match(carpeta.name) and _caducado(carpeta):
                shutil.rmtree(carpeta)
                borradas += 1
        except OSError as e:
            log.warning("limpieza de archivos: %s", e)
    if borradas:
        log.info("archivos caducados borrados=%s", borradas)
    return borradas


@router.get("/archivos/{token}/{nombre}", include_in_schema=False)
async def descargar(token: str, nombre: str):
    """Descarga sin clave: el código aleatorio del enlace hace de llave. Siempre como texto plano."""
    if not ACTIVO or not TOKEN.match(token) or not NOMBRE_SEGURO.match(nombre):
        raise HTTPException(404, "Archivo no encontrado")
    ruta = DIR / token / nombre
    if not ruta.is_file() or _caducado(ruta.parent):
        raise HTTPException(404, "Archivo no encontrado o caducado")
    return FileResponse(
        ruta,
        media_type="text/plain; charset=utf-8",
        filename=nombre,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Cache-Control": "no-store",
        },
    )
