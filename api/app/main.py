import asyncio
import json
import logging
from contextlib import asynccontextmanager
import os
import time
import uuid
from typing import Literal

import httpx
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.background import BackgroundTask
from starlette.exceptions import HTTPException as StarletteHTTPException
from pydantic import BaseModel, Field, model_validator
import re

from app import archivos, rag, subidas
from app.auth import usuario_actual
from app.enrutador import cargar_matriz, clasificar, elegir_modelo, perfil_de_modelo

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
LMSTUDIO_URL = os.getenv("LMSTUDIO_URL", "http://127.0.0.1:1234")
NUM_CTX = int(os.getenv("NUM_CTX", "16384"))
MAX_CONCURRENTES = int(os.getenv("MAX_CONCURRENTES", "2"))
TIMEOUT_S = float(os.getenv("TIMEOUT_S", "300"))
# Límite de entrada (v0.9.1): se estima el tamaño antes de llamar al motor, porque Ollama
# recorta en silencio lo que no cabe en el contexto. Medido con gemma: ~4,7 caracteres por token en
# texto en español (61 800 caracteres = 13 210 tokens); se usa 4,5. El código y las tablas usan menos
# caracteres por token, así que con ellos la estimación se queda corta. Cada imagen cuenta como 1500.
CARACTERES_POR_TOKEN = float(os.getenv("CARACTERES_POR_TOKEN", "4.5"))
TOKENS_POR_IMAGEN = int(os.getenv("TOKENS_POR_IMAGEN", "1500"))
RESERVA_SALIDA = int(os.getenv("RESERVA_SALIDA", "1024"))
# LM Studio es solo el respaldo del enrutador (v0.9.1): sus modelos no se listan en /v1/models porque
# no caben en la GPU mientras Ollama tiene modelos cargados. MOSTRAR_LMSTUDIO=1 los vuelve a listar.
MOSTRAR_LMSTUDIO = os.getenv("MOSTRAR_LMSTUDIO", "0") == "1"
# Modelo principal que Ollama mantiene en memoria más tiempo (v0.9.1); vacío = lo que diga Ollama.
# Avisos cuando el motor principal (Ollama) no está (v0.9.3). El respaldo de LM Studio solo atiende texto:
# gemma en LM Studio tumba su motor con imágenes grandes (prueba del 15-12-2026).
SIN_MOTOR_IMAGENES = (
    "Las consultas con imágenes solo las puede atender el motor principal, que no está disponible en este momento. "
    "Puedes repetir la pregunta sin la imagen (la responderá el modelo de respaldo) o intentarlo en unos minutos."
)
SIN_MOTOR_DOCUMENTOS = (
    "La búsqueda en los documentos del laboratorio necesita el motor principal, que no está disponible en este momento. "
    "Inténtalo en unos minutos; las preguntas generales (modelo auto) siguen funcionando con el modelo de respaldo."
)
MANTENER_MODELO = os.getenv("MANTENER_MODELO", "gemma4:12b")
MANTENER_TIEMPO = os.getenv("MANTENER_TIEMPO", "30m")
MATRIZ = cargar_matriz()

# Mensaje de sistema para los modelos de chat (no para coriot-documentos).
# Vacío o sin archivo = sin mensaje de sistema.
RUTA_SISTEMA = os.getenv(
    "SISTEMA_RUTA",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "sistema.txt"),
)
try:
    with open(RUTA_SISTEMA, encoding="utf-8") as _f:
        SISTEMA = _f.read().strip()
except FileNotFoundError:
    SISTEMA = ""

# Mensaje de sistema cuando el modelo tiene la herramienta crear_archivos (v0.9.0; lista desde la v0.9.2).
# Sin archivo = se usa el mensaje normal.
RUTA_SISTEMA_ARCHIVOS = os.getenv(
    "SISTEMA_ARCHIVOS_RUTA",
    os.path.join(os.path.dirname(RUTA_SISTEMA), "sistema_archivos.txt"),
)
try:
    with open(RUTA_SISTEMA_ARCHIVOS, encoding="utf-8") as _f:
        SISTEMA_ARCHIVOS = _f.read().strip()
except FileNotFoundError:
    SISTEMA_ARCHIVOS = ""

log = logging.getLogger("uvicorn.error")
limite = asyncio.Semaphore(MAX_CONCURRENTES)
bloqueo_carga = asyncio.Lock()
LMSTUDIO_IDLE_S = int(os.getenv("LMSTUDIO_IDLE_S", "60"))
ultimo_uso_lmstudio = {}
en_curso_lmstudio = 0
en_espera = 0


async def vigilante_lmstudio():
    """Descarga de LM Studio los modelos sin uso durante LMSTUDIO_IDLE_S segundos."""
    while True:
        await asyncio.sleep(30)
        try:
            async with httpx.AsyncClient() as client:
                async with bloqueo_carga:
                    if en_curso_lmstudio > 0:
                        continue
                    modelos = await modelos_lmstudio(client)
                    ahora = time.monotonic()
                    for m in modelos or []:
                        instancias = m.get("loaded_instances") or []
                        if not instancias:
                            ultimo_uso_lmstudio.pop(m["key"], None)
                            continue
                        ultimo = ultimo_uso_lmstudio.setdefault(m["key"], ahora)
                        if ahora - ultimo > LMSTUDIO_IDLE_S:
                            for i in instancias:
                                await client.post(
                                    f"{LMSTUDIO_URL}/api/v1/models/unload",
                                    json={"instance_id": i["id"]},
                                    timeout=30,
                                )
                            ultimo_uso_lmstudio.pop(m["key"], None)
                            log.info("lmstudio modelo=%s descargado tras %ss sin uso", m["key"], LMSTUDIO_IDLE_S)
        except Exception as e:
            log.warning("vigilante_lmstudio: %s", e)


async def limpieza_archivos():
    """Cada hora borra los archivos descargables caducados."""
    while True:
        try:
            await asyncio.to_thread(archivos.limpiar_antiguos)
        except Exception as e:
            log.warning("limpieza_archivos: %s", e)
        await asyncio.sleep(3600)


@asynccontextmanager
async def ciclo_de_vida(app):
    tarea = asyncio.create_task(vigilante_lmstudio())
    tarea_archivos = asyncio.create_task(limpieza_archivos()) if archivos.ACTIVO else None
    if archivos.ACTIVO and not archivos.URL_BASE:
        log.warning("ARCHIVOS_ACTIVO=1 sin ARCHIVOS_URL_BASE: los enlaces de descarga no funcionarán")
    yield
    tarea.cancel()
    if tarea_archivos:
        tarea_archivos.cancel()
    await rag.cerrar()


class JSONUTF8(JSONResponse):
    media_type = "application/json; charset=utf-8"


app = FastAPI(title="Coriot_IA API", version="0.9.3", lifespan=ciclo_de_vida, default_response_class=JSONUTF8)
app.include_router(subidas.router)
app.include_router(archivos.router)


@app.exception_handler(StarletteHTTPException)
async def manejar_http(request, exc):
    return JSONUTF8({"detail": exc.detail}, status_code=exc.status_code, headers=getattr(exc, "headers", None))


class ParteTexto(BaseModel):
    type: Literal["text"]
    text: str


class UrlImagen(BaseModel):
    url: str


class ParteImagen(BaseModel):
    type: Literal["image_url"]
    image_url: UrlImagen


ADJUNTOS = re.compile(r"<attached_files>.*?</attached_files>", re.S)
# Aviso de cola (v0.9.1): va al inicio de la respuesta y se quita del historial que vuelve.
MARCA_COLA = "⏳ _"
AVISO_COLA = re.compile(r"\A⏳ _[^\n]*_\n\n")


class Mensaje(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str | list[ParteTexto | ParteImagen]
    imagenes: list[str] = Field(default_factory=list, exclude=True)

    @model_validator(mode="after")
    def _separar_partes(self):
        """Deja content como texto y guarda las imágenes aparte (data URL completa)."""
        if isinstance(self.content, list):
            textos = [p.text for p in self.content if p.type == "text"]
            urls = [p.image_url.url for p in self.content if p.type == "image_url"]
            for u in urls:
                if not u.startswith("data:image/") or "," not in u:
                    raise ValueError("Solo se admiten imágenes adjuntas (data:image/...)")
            self.imagenes = urls
            self.content = ADJUNTOS.sub("", "\n".join(textos)).strip()
        if self.role == "assistant" and self.content.startswith(MARCA_COLA):
            self.content = AVISO_COLA.sub("", self.content)
        return self


def _para_ollama(m):
    """Mensaje en formato de Ollama: imágenes en base64 sin el prefijo data:."""
    d = {"role": m.role, "content": m.content}
    if m.imagenes:
        d["images"] = [u.split(",", 1)[1] for u in m.imagenes]
    return d


def _para_lmstudio(m):
    """Mensaje en formato OpenAI: con imágenes, content es una lista de partes."""
    if not m.imagenes:
        return {"role": m.role, "content": m.content}
    partes = [{"type": "text", "text": m.content}]
    partes += [{"type": "image_url", "image_url": {"url": u}} for u in m.imagenes]
    return {"role": m.role, "content": partes}


def _con_sistema(mensajes, con_archivos=False):
    """Antepone el mensaje de sistema de Coriot; si ya hay uno, lo une en el mismo mensaje."""
    sistema = (SISTEMA_ARCHIVOS or SISTEMA) if con_archivos else SISTEMA
    if not sistema:
        return mensajes
    if mensajes and mensajes[0].role == "system":
        primero = mensajes[0].model_copy(update={"content": sistema + "\n\n" + mensajes[0].content})
        return [primero] + list(mensajes[1:])
    return [Mensaje(role="system", content=sistema)] + list(mensajes)


def tokens_estimados(mensajes):
    """Tamaño aproximado de la entrada en tokens (texto + imágenes)."""
    caracteres = sum(len(m.content) for m in mensajes)
    imagenes = sum(len(m.imagenes) for m in mensajes)
    return int(caracteres / CARACTERES_POR_TOKEN) + imagenes * TOKENS_POR_IMAGEN


def comprobar_tamano(mensajes, max_tokens=None):
    """Rechaza con 400 la entrada que no cabe en el contexto, en lugar de dejar que el motor la recorte."""
    limite_entrada = NUM_CTX - (max_tokens or RESERVA_SALIDA)
    estimado = tokens_estimados(mensajes)
    if estimado > limite_entrada:
        raise HTTPException(
            400,
            f"El mensaje es demasiado largo para el modelo: ocupa unos {estimado} tokens y el límite es de "
            f"unos {limite_entrada}. Divide el texto en partes o, si es una conversación larga, empieza un chat nuevo.",
        )


def _mantener(cuerpo, modelo):
    if MANTENER_MODELO and modelo == MANTENER_MODELO:
        cuerpo["keep_alive"] = MANTENER_TIEMPO
    return cuerpo


class PeticionChat(BaseModel):
    model: str
    messages: list[Mensaje] = Field(min_length=1)
    temperature: float | None = Field(default=None, ge=0, le=2)
    top_p: float | None = Field(default=None, ge=0, le=1)
    max_tokens: int | None = Field(default=None, ge=1, le=8192)
    stream: bool = False
    think: bool = False


async def ping(client, url):
    try:
        r = await client.get(url, timeout=3)
        return "ok" if r.status_code == 200 else "caido"
    except httpx.HTTPError:
        return "caido"


async def modelos_ollama(client):
    """Lista de nombres de modelos, o None si el motor no responde."""
    try:
        r = await client.get(f"{OLLAMA_URL}/api/tags", timeout=5)
        r.raise_for_status()
        return [m["name"] for m in r.json().get("models", [])]
    except (httpx.HTTPError, ValueError, KeyError):
        return None


async def modelos_lmstudio(client):
    """Lista de modelos de chat (diccionarios), o None si el motor no responde."""
    try:
        r = await client.get(f"{LMSTUDIO_URL}/api/v1/models", timeout=5)
        r.raise_for_status()
        return [m for m in r.json().get("models", []) if m.get("type") == "llm"]
    except (httpx.HTTPError, ValueError):
        return None


async def asegurar_cargado_lmstudio(client, clave):
    """Deja el modelo cargado en LM Studio con NUM_CTX de contexto."""
    async with bloqueo_carga:
        modelos = await modelos_lmstudio(client)
        modelo = next((m for m in (modelos or []) if m["key"] == clave), None)
        if modelo is None:
            raise HTTPException(404, f"El modelo '{clave}' no está disponible")
        cargadas = modelo.get("loaded_instances") or []
        if any(i.get("config", {}).get("context_length", 0) >= NUM_CTX for i in cargadas):
            return
        for i in cargadas:
            await client.post(f"{LMSTUDIO_URL}/api/v1/models/unload", json={"instance_id": i["id"]}, timeout=30)
        r = await client.post(
            f"{LMSTUDIO_URL}/api/v1/models/load",
            json={"model": clave, "context_length": NUM_CTX},
            timeout=TIMEOUT_S,
        )
        if r.status_code != 200:
            log.warning("lmstudio no pudo cargar %s (estado %s)", clave, r.status_code)
            raise HTTPException(503, "LM Studio no pudo cargar el modelo (¿falta memoria de GPU?)")


async def consultar_ollama(client, p, herramientas=None, llamadas=None):
    """Consulta sin streaming. Si se pasan herramientas, las llamadas del modelo se añaden a `llamadas`."""
    opciones = {"num_ctx": NUM_CTX}
    if p.temperature is not None:
        opciones["temperature"] = p.temperature
    if p.top_p is not None:
        opciones["top_p"] = p.top_p
    if p.max_tokens is not None:
        opciones["num_predict"] = p.max_tokens
    cuerpo = {
        "model": p.model,
        "messages": [_para_ollama(m) for m in p.messages],
        "stream": False,
        "think": p.think,
        "options": opciones,
    }
    if herramientas:
        cuerpo["tools"] = herramientas
    _mantener(cuerpo, p.model)
    r = await client.post(f"{OLLAMA_URL}/api/chat", json=cuerpo)
    if r.status_code == 404:
        raise HTTPException(404, f"El modelo '{p.model}' no está disponible")
    if r.status_code != 200:
        raise HTTPException(502, "El motor Ollama devolvió un error")
    d = r.json()
    if llamadas is not None:
        llamadas.extend((d.get("message") or {}).get("tool_calls") or [])
    fin = "length" if d.get("done_reason") == "length" else "stop"
    return d.get("message", {}).get("content", ""), d.get("prompt_eval_count", 0), d.get("eval_count", 0), fin


async def consultar_lmstudio(client, p):
    global en_curso_lmstudio
    en_curso_lmstudio += 1
    try:
        return await _consultar_lmstudio(client, p)
    finally:
        en_curso_lmstudio -= 1
        ultimo_uso_lmstudio[p.model] = time.monotonic()


async def _consultar_lmstudio(client, p):
    await asegurar_cargado_lmstudio(client, p.model)
    cuerpo = {
        "model": p.model,
        "messages": [_para_lmstudio(m) for m in p.messages],
        "stream": False,
    }
    if not p.think:
        cuerpo["reasoning_effort"] = "none"
    if p.temperature is not None:
        cuerpo["temperature"] = p.temperature
    if p.top_p is not None:
        cuerpo["top_p"] = p.top_p
    if p.max_tokens is not None:
        cuerpo["max_tokens"] = p.max_tokens
    r = await client.post(f"{LMSTUDIO_URL}/v1/chat/completions", json=cuerpo)
    if r.status_code != 200:
        raise HTTPException(502, "El motor LM Studio devolvió un error")
    d = r.json()
    eleccion = d["choices"][0]
    uso = d.get("usage", {})
    return (
        eleccion["message"].get("content") or "",
        uso.get("prompt_tokens", 0),
        uso.get("completion_tokens", 0),
        "length" if eleccion.get("finish_reason") == "length" else "stop",
    )


@app.get("/health")
async def health():
    async with httpx.AsyncClient() as client:
        ollama, lmstudio = await asyncio.gather(
            ping(client, OLLAMA_URL), ping(client, f"{LMSTUDIO_URL}/api/v1/models")
        )
    return {"api": "ok", "ollama": ollama, "lmstudio": lmstudio}


@app.get("/v1/models")
async def listar_modelos(usuario: str = Depends(usuario_actual)):
    async with httpx.AsyncClient() as client:
        ollama, lmstudio = await asyncio.gather(modelos_ollama(client), modelos_lmstudio(client))
    if ollama is None and lmstudio is None:
        raise HTTPException(502, "Ningún motor responde")
    datos = [{"id": n, "object": "model", "owned_by": "ollama"} for n in (ollama or [])]
    if MOSTRAR_LMSTUDIO:
        datos += [{"id": m["key"], "object": "model", "owned_by": "lmstudio"} for m in (lmstudio or [])]
    datos = [{"id": a, "object": "model", "owned_by": "coriot"} for a in ("auto", "auto:rapido", "auto:general", "auto:analisis", rag.MODELO_RAG)] + datos
    return {"object": "list", "data": datos}


def _lm_entra():
    global en_curso_lmstudio
    en_curso_lmstudio += 1


def _lm_sale(modelo):
    global en_curso_lmstudio
    en_curso_lmstudio -= 1
    ultimo_uso_lmstudio[modelo] = time.monotonic()


def _sse(datos):
    return "data: " + json.dumps(datos, ensure_ascii=False) + "\n\n"


def _fragmento(id_, creado, modelo, delta, fin=None, extra=None):
    d = {
        "id": id_,
        "object": "chat.completion.chunk",
        "created": creado,
        "model": modelo,
        "choices": [{"index": 0, "delta": delta, "finish_reason": fin}],
    }
    if extra:
        d.update(extra)
    return _sse(d)


async def _abrir_stream(client, motor, p, herramientas=None):
    """Abre la petición en streaming y comprueba el estado del motor antes de emitir nada."""
    mensajes = [m.model_dump() for m in p.messages]
    if motor == "ollama":
        opciones = {"num_ctx": NUM_CTX}
        if p.temperature is not None:
            opciones["temperature"] = p.temperature
        if p.top_p is not None:
            opciones["top_p"] = p.top_p
        if p.max_tokens is not None:
            opciones["num_predict"] = p.max_tokens
        url = f"{OLLAMA_URL}/api/chat"
        cuerpo = {"model": p.model, "messages": [_para_ollama(m) for m in p.messages], "stream": True, "think": p.think, "options": opciones}
        if herramientas:
            cuerpo["tools"] = herramientas
        _mantener(cuerpo, p.model)
    else:
        await asegurar_cargado_lmstudio(client, p.model)
        url = f"{LMSTUDIO_URL}/v1/chat/completions"
        cuerpo = {"model": p.model, "messages": [_para_lmstudio(m) for m in p.messages], "stream": True}
        if not p.think:
            cuerpo["reasoning_effort"] = "none"
        if p.temperature is not None:
            cuerpo["temperature"] = p.temperature
        if p.top_p is not None:
            cuerpo["top_p"] = p.top_p
        if p.max_tokens is not None:
            cuerpo["max_tokens"] = p.max_tokens
    r = await client.send(client.build_request("POST", url, json=cuerpo), stream=True)
    if r.status_code != 200:
        await r.aclose()
        if r.status_code == 404 and motor == "ollama":
            raise HTTPException(404, f"El modelo '{p.model}' no está disponible")
        nombre = "Ollama" if motor == "ollama" else "LM Studio"
        raise HTTPException(502, f"El motor {nombre} devolvió un error")
    return r


async def _trozos(motor, r, llamadas=None):
    """Recorre la respuesta del motor y da (texto, fin, prompt_tokens, gen_tokens) por trozo.
    Las llamadas a herramientas de Ollama se añaden a `llamadas` si se pasa la lista."""
    async for linea in r.aiter_lines():
        linea = linea.strip()
        if not linea:
            continue
        if motor == "ollama":
            d = json.loads(linea)
            texto = (d.get("message") or {}).get("content") or ""
            if llamadas is not None:
                llamadas.extend((d.get("message") or {}).get("tool_calls") or [])
            if d.get("done"):
                fin = "length" if d.get("done_reason") == "length" else "stop"
                yield texto, fin, d.get("prompt_eval_count", 0), d.get("eval_count", 0)
                return
            if texto:
                yield texto, None, 0, 0
        else:
            if not linea.startswith("data:"):
                continue
            dato = linea[5:].strip()
            if dato == "[DONE]":
                return
            d = json.loads(dato)
            uso = d.get("usage") or {}
            elecciones = d.get("choices") or []
            texto, fin = "", None
            if elecciones:
                texto = (elecciones[0].get("delta") or {}).get("content") or ""
                razon = elecciones[0].get("finish_reason")
                if razon:
                    fin = "length" if razon == "length" else "stop"
            yield texto, fin, uso.get("prompt_tokens", 0), uso.get("completion_tokens", 0)


class _Limpieza:
    """Cierra la conexión con el motor y libera el cupo de la cola, una sola vez."""

    def __init__(self, client, respuesta, motor, modelo):
        self.client, self.respuesta, self.motor, self.modelo = client, respuesta, motor, modelo
        self.hecha = False

    async def __call__(self):
        if self.hecha:
            return
        self.hecha = True
        try:
            await self.respuesta.aclose()
            await self.client.aclose()
        finally:
            if self.motor == "lmstudio":
                _lm_sale(self.modelo)
            limite.release()


async def _emitir(limpieza, motor, p, perfil, usuario, inicio, fragmentos=None, cola="", con_archivos=False):
    id_ = f"chatcmpl-{uuid.uuid4().hex}"
    creado = int(time.time())
    p_tok = g_tok = 0
    fin = "stop"
    primero = None
    error = "-"
    texto_total = []
    llamadas = [] if con_archivos else None
    try:
        yield _fragmento(id_, creado, p.model, {"role": "assistant", "content": ""},
                         extra={"coriot": {"perfil": perfil, "motor": motor}})
        async for texto, f, pt, gt in _trozos(motor, limpieza.respuesta, llamadas):
            if texto:
                if primero is None:
                    primero = time.perf_counter() - inicio
                texto_total.append(texto)
                yield _fragmento(id_, creado, p.model, {"content": texto})
            p_tok, g_tok = pt or p_tok, gt or g_tok
            if f:
                fin = f
        if fragmentos is not None:
            fuentes = rag.seccion_fuentes("".join(texto_total), fragmentos)
            if fuentes:
                yield _fragmento(id_, creado, p.model, {"content": fuentes})
        if cola:
            yield _fragmento(id_, creado, p.model, {"content": cola})
        if llamadas:
            enlaces = await asyncio.to_thread(archivos.procesar, llamadas, usuario)
            if enlaces:
                yield _fragmento(id_, creado, p.model, {"content": enlaces})
        yield _fragmento(id_, creado, p.model, {}, fin=fin)
        yield "data: [DONE]\n\n"
    except (asyncio.CancelledError, GeneratorExit):
        error = "cancelado"
        raise
    except httpx.TimeoutException:
        error = "timeout"
        yield _sse({"error": {"message": "El motor tardó demasiado en responder"}})
        yield "data: [DONE]\n\n"
    except (httpx.HTTPError, ValueError):
        error = "motor"
        yield _sse({"error": {"message": "El motor dejó de responder"}})
        yield "data: [DONE]\n\n"
    finally:
        await limpieza()
        log.info(
            "chat usuario=%s perfil=%s modelo=%s motor=%s rag=%s stream=si primer_token=%s tiempo=%.2fs prompt_tokens=%s gen_tokens=%s error=%s",
            usuario, perfil or "-", p.model, motor, len(fragmentos) if fragmentos is not None else "-",
            f"{primero:.2f}s" if primero is not None else "-",
            time.perf_counter() - inicio, p_tok, g_tok, error,
        )


def _validar(peticion):
    """Comprobaciones que no necesitan los motores. Devuelve (es_rag, imagenes_rag, es_auto, perfil_pedido)."""
    es_rag = peticion.model == rag.MODELO_RAG
    imagenes_rag = rag.imagenes_ultima(peticion.messages) if es_rag else []
    if len(imagenes_rag) > rag.MAX_IMAGENES:
        raise HTTPException(400, f"coriot-documentos admite como máximo {rag.MAX_IMAGENES} imágenes por mensaje")
    try:
        perfil_rag = "vision" if imagenes_rag else "general"
        es_auto, perfil_pedido = (True, perfil_rag) if es_rag else perfil_de_modelo(peticion.model)
    except ValueError as e:
        raise HTTPException(400, str(e))
    comprobar_tamano(peticion.messages, peticion.max_tokens)
    return es_rag, imagenes_rag, es_auto, perfil_pedido


def _aviso_cola(delante):
    if delante:
        return f"{MARCA_COLA}Tu consulta está en cola, con {delante} por delante; empezará en cuanto se libere un turno._\n\n"
    return f"{MARCA_COLA}Hay mucha demanda en este momento: tu consulta está en cola y empezará en cuanto se libere un turno._\n\n"


async def _con_cola(peticion, usuario):
    """Streaming cuando no hay cupo libre: avisa al usuario de que está en cola y después responde."""
    global en_espera
    id_ = f"chatcmpl-{uuid.uuid4().hex}"
    creado = int(time.time())
    delante = en_espera
    en_espera += 1
    try:
        yield _fragmento(id_, creado, peticion.model, {"role": "assistant", "content": ""})
        yield _fragmento(id_, creado, peticion.model, {"content": _aviso_cola(delante)})
        await limite.acquire()
    finally:
        en_espera -= 1
    log.info("cola usuario=%s espero_detras_de=%s", usuario, delante)
    try:
        respuesta = await _atender(peticion, usuario, cupo_tomado=True)
    except HTTPException as e:
        yield _sse({"error": {"message": e.detail}})
        yield "data: [DONE]\n\n"
        return
    cuerpo = respuesta.body_iterator
    try:
        async for trozo in cuerpo:
            yield trozo
    finally:
        await cuerpo.aclose()
        if respuesta.background:
            await respuesta.background()


@app.post("/v1/chat/completions")
async def chat(peticion: PeticionChat, usuario: str = Depends(usuario_actual)):
    _validar(peticion)
    if peticion.stream and limite.locked():
        return StreamingResponse(
            _con_cola(peticion, usuario),
            media_type="text/event-stream; charset=utf-8",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
    return await _atender(peticion, usuario)


async def _atender(peticion, usuario, cupo_tomado=False):
    """Atiende la petición. Con cupo_tomado=True, el cupo de la cola ya lo tomó quien llama."""
    try:
        es_rag, imagenes_rag, es_auto, perfil_pedido = _validar(peticion)
    except HTTPException:
        if cupo_tomado:
            limite.release()
        raise
    fragmentos = None
    cola = ""
    perfil = None
    inicio = time.perf_counter()
    if not cupo_tomado:
        await limite.acquire()
    client = httpx.AsyncClient(timeout=httpx.Timeout(TIMEOUT_S, connect=5))
    entregado = False
    lm_activo = False
    con_archivos = False
    try:
        try:
            ollama, lmstudio = await asyncio.gather(modelos_ollama(client), modelos_lmstudio(client))
            if ollama is None and lmstudio is None:
                raise HTTPException(502, "Ningún motor responde")
            if es_rag and ollama is None:
                log.warning("rag usuario=%s error=ollama_caido", usuario)
                raise HTTPException(503, SIN_MOTOR_DOCUMENTOS)
            if es_auto:
                perfil = clasificar(peticion.messages, peticion.think, perfil_pedido)
                disponibles = {"ollama": ollama, "lmstudio": [m["key"] for m in lmstudio] if lmstudio is not None else None}
                eleccion = elegir_modelo(MATRIZ, perfil, disponibles)
                if eleccion is None:
                    if perfil == "vision":
                        log.warning("vision usuario=%s error=sin_modelo (ollama %s)", usuario, "caido" if ollama is None else "sin gemma")
                        raise HTTPException(503, SIN_MOTOR_IMAGENES)
                    raise HTTPException(503, f"Ningún modelo del perfil '{perfil}' está disponible")
                peticion = peticion.model_copy(update={"model": eleccion[0], "think": peticion.think or perfil == "analisis"})
            if es_rag:
                descripcion = await rag.describir_imagenes(client, imagenes_rag) if imagenes_rag else None
                try:
                    fragmentos = await rag.recuperar_conversacion(client, peticion.messages, descripcion)
                except Exception as e:
                    log.warning("rag usuario=%s error=%s", usuario, type(e).__name__)
                    raise HTTPException(503, "La base de conocimiento no responde")
                armados = rag.armar_mensajes(peticion.messages, fragmentos, descripcion, bool(imagenes_rag))
                mensajes = [Mensaje(**m) for m in armados]
                if imagenes_rag:
                    # model_dump excluye las imágenes: se devuelven al último mensaje del usuario
                    i = max(k for k, m in enumerate(mensajes) if m.role == "user")
                    mensajes[i] = mensajes[i].model_copy(update={"imagenes": imagenes_rag})
                    cola = rag.seccion_imagen(descripcion)
                peticion = peticion.model_copy(update={"messages": mensajes})
            if peticion.model in (ollama or []):
                motor = "ollama"
            elif any(m["key"] == peticion.model for m in (lmstudio or [])):
                motor = "lmstudio"
            else:
                raise HTTPException(404, f"El modelo '{peticion.model}' no está disponible")
            # La herramienta crear_archivos solo en los modelos de chat evaluados, nunca en coriot-documentos
            con_archivos = not es_rag and motor == "ollama" and archivos.disponible(peticion.model)
            herramientas = [archivos.HERRAMIENTA] if con_archivos else None
            llamadas = []
            if not es_rag:
                peticion = peticion.model_copy(update={"messages": _con_sistema(peticion.messages, con_archivos)})
            comprobar_tamano(peticion.messages, peticion.max_tokens)
            if peticion.stream:
                if motor == "lmstudio":
                    _lm_entra()
                    lm_activo = True
                respuesta_motor = await _abrir_stream(client, motor, peticion, herramientas)
            elif motor == "ollama":
                contenido, p_tok, g_tok, fin = await consultar_ollama(client, peticion, herramientas, llamadas)
            else:
                contenido, p_tok, g_tok, fin = await consultar_lmstudio(client, peticion)
        except HTTPException:
            raise
        except httpx.TimeoutException:
            log.warning("chat usuario=%s modelo=%s error=timeout", usuario, peticion.model)
            raise HTTPException(504, "El motor tardó demasiado en responder")
        except httpx.HTTPError:
            log.warning("chat usuario=%s modelo=%s error=motor_caido", usuario, peticion.model)
            raise HTTPException(502, "El motor no responde")
        if peticion.stream:
            limpieza = _Limpieza(client, respuesta_motor, motor, peticion.model)
            entregado = True
            return StreamingResponse(
                _emitir(limpieza, motor, peticion, perfil, usuario, inicio, fragmentos, cola, con_archivos),
                media_type="text/event-stream; charset=utf-8",
                headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
                background=BackgroundTask(limpieza),
            )
    finally:
        if not entregado:
            await client.aclose()
            if lm_activo:
                _lm_sale(peticion.model)
            limite.release()
    if fragmentos is not None:
        contenido += rag.seccion_fuentes(contenido, fragmentos) + cola
    if llamadas:
        contenido = (contenido + archivos.procesar(llamadas, usuario)).lstrip("\n")
    log.info(
        "chat usuario=%s perfil=%s modelo=%s motor=%s rag=%s tiempo=%.2fs prompt_tokens=%s gen_tokens=%s",
        usuario, perfil or "-", peticion.model, motor, len(fragmentos) if fragmentos is not None else "-",
        time.perf_counter() - inicio, p_tok, g_tok,
    )
    return {
        "id": f"chatcmpl-{uuid.uuid4().hex}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": peticion.model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": contenido},
                "finish_reason": fin,
            }
        ],
        "usage": {
            "prompt_tokens": p_tok,
            "completion_tokens": g_tok,
            "total_tokens": p_tok + g_tok,
        },
        "coriot": {"perfil": perfil, "motor": motor},
    }
