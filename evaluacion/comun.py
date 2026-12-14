"""Piezas comunes de la evaluación integral de Coriot IA (solo biblioteca estándar de Python).

- Cliente de la API (streaming y sin streaming) con medición de tiempos.
- Claves temporales: se crean en el archivo de claves de la API (solo el hash) y se borran al final.
- Carpeta de resultados y registro de progreso.
"""
import base64
import hashlib
import json
import os
import re
import secrets
import socket
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

CORIOT = Path(os.getenv("CORIOT_DIR", str(Path.home() / "coriot_ia")))
API = os.getenv("EVAL_API", "http://127.0.0.1:8000").rstrip("/")
RUTA_CLAVES = Path(os.getenv("EVAL_CLAVES", str(CORIOT / "secrets" / "api_keys.json")))
DATOS = CORIOT / "data"
IMAGENES = DATOS / "evaluacion" / "imagenes"
AQUI = Path(__file__).resolve().parent
PREGUNTAS = AQUI / "datos"
PREFIJO_USUARIO = "eval_"
RAPIDO = os.getenv("EVAL_RAPIDO") == "1"     # solo para probar los scripts: acorta esperas y duraciones

_bloqueo_log = threading.Lock()


# ---------------------------------------------------------------- resultados y registro

def carpeta_resultados():
    """Carpeta de esta ejecución: la de EVAL_SALIDA o una nueva con fecha y hora."""
    ruta = os.getenv("EVAL_SALIDA")
    if not ruta:
        ruta = str(DATOS / "evaluacion" / f"integral_{datetime.now():%Y%m%d_%H%M}")
        os.environ["EVAL_SALIDA"] = ruta
    p = Path(ruta)
    p.mkdir(parents=True, exist_ok=True)
    return p


def log(*partes):
    linea = f"[{datetime.now():%H:%M:%S}] " + " ".join(str(x) for x in partes)
    with _bloqueo_log:
        print(linea, flush=True)
        with open(carpeta_resultados() / "progreso.log", "a", encoding="utf-8") as f:
            f.write(linea + "\n")


def guardar_jsonl(nombre, filas):
    with open(carpeta_resultados() / nombre, "a", encoding="utf-8") as f:
        for fila in filas:
            f.write(json.dumps(fila, ensure_ascii=False) + "\n")


def guardar_json(nombre, datos):
    (carpeta_resultados() / nombre).write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")


def cargar(nombre):
    return json.loads((PREGUNTAS / nombre).read_text(encoding="utf-8"))


def marca(bloque, evento):
    """Deja constancia de cuándo empieza y termina cada bloque (para cruzarlo con el monitor)."""
    guardar_jsonl("marcas.jsonl", [{"t": time.time(), "fecha": datetime.now().isoformat(timespec="seconds"),
                                     "bloque": bloque, "evento": evento}])


# ---------------------------------------------------------------- claves temporales

def _leer_claves():
    try:
        return json.loads(RUTA_CLAVES.read_text())
    except (OSError, ValueError):
        return None


def _escribir_claves(claves):
    """Escribe en el MISMO archivo (sin renombrar), para que el contenedor de la API lo siga viendo."""
    texto = json.dumps(claves, indent=2)
    with open(RUTA_CLAVES, "r+") as f:
        f.seek(0)
        f.write(texto)
        f.truncate()


def crear_claves(nombres):
    """Crea una clave por nombre (con el prefijo eval_) y devuelve {nombre: clave}. Las claves solo viven en memoria."""
    claves = _leer_claves()
    if claves is None:
        raise SystemExit(f"No se pudo leer {RUTA_CLAVES}")
    nuevas = {}
    for n in nombres:
        usuario = PREFIJO_USUARIO + n
        clave = "cor-" + secrets.token_urlsafe(32)
        claves[usuario] = hashlib.sha256(clave.encode()).hexdigest()
        nuevas[n] = clave
    _escribir_claves(claves)
    return nuevas


def borrar_claves():
    """Borra TODAS las claves temporales (usuarios que empiezan por eval_). Devuelve cuántas borró."""
    claves = _leer_claves()
    if not claves:
        return 0
    quedan = {u: h for u, h in claves.items() if not u.startswith(PREFIJO_USUARIO)}
    borradas = len(claves) - len(quedan)
    if borradas:
        _escribir_claves(quedan)
    return borradas


# ---------------------------------------------------------------- cliente de la API

def _peticion(ruta, cuerpo, clave, metodo="POST"):
    datos = json.dumps(cuerpo, ensure_ascii=False).encode("utf-8") if cuerpo is not None else None
    cab = {"Content-Type": "application/json; charset=utf-8"}
    if clave:
        cab["Authorization"] = f"Bearer {clave}"
    return urllib.request.Request(API + ruta, data=datos, headers=cab, method=metodo)


def chat(clave, modelo, mensajes, stream=True, timeout=900, cortar_tras=None, **extra):
    """Consulta /v1/chat/completions. Devuelve un diccionario con:
    estado (HTTP), texto, primera (s hasta la primera palabra), total (s), trozos, perfil, motor,
    modelo_real, error, uso (solo sin streaming) y fin (finish_reason).
    cortar_tras=n: cierra la conexión después de n trozos de texto (simula a un usuario que se va)."""
    cuerpo = {"model": modelo, "messages": mensajes, "stream": stream, **extra}
    r = {"estado": None, "texto": "", "primera": None, "total": None, "trozos": 0, "perfil": None,
         "motor": None, "modelo_real": None, "error": "", "uso": None, "fin": None, "cortado": False}
    t0 = time.perf_counter()
    partes = []
    try:
        with urllib.request.urlopen(_peticion("/v1/chat/completions", cuerpo, clave), timeout=timeout) as resp:
            r["estado"] = resp.status
            if not stream:
                d = json.loads(resp.read().decode("utf-8"))
                partes.append(d["choices"][0]["message"]["content"] or "")
                r["primera"] = time.perf_counter() - t0
                r["uso"] = d.get("usage")
                r["fin"] = d["choices"][0].get("finish_reason")
                r["modelo_real"] = d.get("model")
                c = d.get("coriot") or {}
                r["perfil"], r["motor"] = c.get("perfil"), c.get("motor")
            else:
                for linea in resp:
                    linea = linea.decode("utf-8").strip()
                    if not linea.startswith("data:"):
                        continue
                    dato = linea[5:].strip()
                    if dato == "[DONE]":
                        break
                    d = json.loads(dato)
                    if "error" in d:
                        r["error"] = "stream: " + str(d["error"].get("message", "error"))
                        continue
                    if "coriot" in d:
                        r["perfil"], r["motor"] = d["coriot"].get("perfil"), d["coriot"].get("motor")
                        r["modelo_real"] = d.get("model")
                    for c in d.get("choices", []):
                        texto = (c.get("delta") or {}).get("content") or ""
                        if c.get("finish_reason"):
                            r["fin"] = c["finish_reason"]
                        if texto.startswith("⏳ _"):
                            # Aviso de cola de la v0.9.1: no cuenta como respuesta
                            r["en_cola"] = True
                            continue
                        if texto:
                            if r["primera"] is None:
                                r["primera"] = time.perf_counter() - t0
                            partes.append(texto)
                            r["trozos"] += 1
                            if cortar_tras and r["trozos"] >= cortar_tras:
                                r["cortado"] = True
                                break
    except urllib.error.HTTPError as e:
        r["estado"] = e.code
        try:
            r["error"] = f"HTTP {e.code}: " + json.loads(e.read().decode("utf-8")).get("detail", "")
        except Exception:
            r["error"] = f"HTTP {e.code}"
    except (socket.timeout, TimeoutError):
        r["error"] = "timeout del cliente"
    except Exception as e:
        r["error"] = f"{type(e).__name__}: {e}"[:300]
    r["texto"] = "".join(partes)
    r["total"] = time.perf_counter() - t0
    return r


def get(ruta, clave=None, timeout=30, url_completa=None):
    """GET sencillo. Devuelve (estado, cuerpo en texto, cabeceras)."""
    req = urllib.request.Request(url_completa or (API + ruta), headers={"Authorization": f"Bearer {clave}"} if clave else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", "replace"), dict(resp.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace"), dict(e.headers or {})
    except Exception as e:
        return None, f"{type(e).__name__}: {e}", {}


def salud():
    estado, cuerpo, _ = get("/health", timeout=10)
    try:
        return json.loads(cuerpo) if estado == 200 else {"api": f"error {estado}"}
    except ValueError:
        return {"api": "respuesta no válida"}


def imagen(nombre):
    """Data URL de una imagen de data/evaluacion/imagenes (busca por nombre sin extensión)."""
    tipos = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
    candidatas = [p for p in IMAGENES.glob(nombre + ".*") if p.suffix.lower() in tipos]
    if not candidatas:
        raise FileNotFoundError(f"No encuentro la imagen {nombre} en {IMAGENES}")
    p = candidatas[0]
    return f"data:{tipos[p.suffix.lower()]};base64," + base64.b64encode(p.read_bytes()).decode("ascii")


def con_imagenes(texto, nombres):
    return [{"type": "text", "text": texto}] + [{"type": "image_url", "image_url": {"url": imagen(n)}} for n in nombres]


# ---------------------------------------------------------------- utilidades de análisis

ENLACE = re.compile(r"\[Descargar ([^\]]+)\]\((\S+?)\)")


def enlaces_descarga(texto):
    return ENLACE.findall(texto or "")


def fuentes(texto):
    """Lista de (título, página_inicial, página_final) de la sección Fuentes de coriot-documentos."""
    seccion = (texto or "").partition("**Fuentes**")[2].split("_Imagen —")[0]
    salida = []
    for linea in seccion.splitlines():
        m = re.match(r"\s*-\s*\[\d+\]\s*(.+?)(?:,\s*pp?\.\s*(\d+)(?:\s*-\s*(\d+))?)?\s*$", linea)
        if m:
            ini = int(m.group(2)) if m.group(2) else None
            fin = int(m.group(3)) if m.group(3) else ini
            salida.append((m.group(1).strip(), ini, fin))
    return salida


def resumen_tiempos(valores):
    v = sorted(x for x in valores if x is not None)
    if not v:
        return {}
    p = lambda q: v[min(len(v) - 1, int(round(q * (len(v) - 1))))]
    return {"n": len(v), "mediana": round(p(0.5), 2), "p90": round(p(0.9), 2), "max": round(v[-1], 2), "min": round(v[0], 2)}


def esperar(segundos):
    time.sleep(segundos / 20 if RAPIDO else segundos)
