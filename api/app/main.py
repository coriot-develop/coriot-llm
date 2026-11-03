import asyncio
import logging
from contextlib import asynccontextmanager
import os
import time
import uuid
from typing import Literal

import httpx
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from pydantic import BaseModel, Field

from app.auth import usuario_actual
from app.enrutador import cargar_matriz, clasificar, elegir_modelo, perfil_de_modelo

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
LMSTUDIO_URL = os.getenv("LMSTUDIO_URL", "http://127.0.0.1:1234")
NUM_CTX = int(os.getenv("NUM_CTX", "16384"))
MAX_CONCURRENTES = int(os.getenv("MAX_CONCURRENTES", "2"))
TIMEOUT_S = float(os.getenv("TIMEOUT_S", "300"))
MATRIZ = cargar_matriz()

log = logging.getLogger("uvicorn.error")
limite = asyncio.Semaphore(MAX_CONCURRENTES)
bloqueo_carga = asyncio.Lock()
LMSTUDIO_IDLE_S = int(os.getenv("LMSTUDIO_IDLE_S", "300"))
ultimo_uso_lmstudio = {}
en_curso_lmstudio = 0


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


@asynccontextmanager
async def ciclo_de_vida(app):
    tarea = asyncio.create_task(vigilante_lmstudio())
    yield
    tarea.cancel()


class JSONUTF8(JSONResponse):
    media_type = "application/json; charset=utf-8"


app = FastAPI(title="Coriot_IA API", version="0.3.0", lifespan=ciclo_de_vida, default_response_class=JSONUTF8)


@app.exception_handler(StarletteHTTPException)
async def manejar_http(request, exc):
    return JSONUTF8({"detail": exc.detail}, status_code=exc.status_code, headers=getattr(exc, "headers", None))


class Mensaje(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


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


async def consultar_ollama(client, p):
    opciones = {"num_ctx": NUM_CTX}
    if p.temperature is not None:
        opciones["temperature"] = p.temperature
    if p.top_p is not None:
        opciones["top_p"] = p.top_p
    if p.max_tokens is not None:
        opciones["num_predict"] = p.max_tokens
    cuerpo = {
        "model": p.model,
        "messages": [m.model_dump() for m in p.messages],
        "stream": False,
        "think": p.think,
        "options": opciones,
    }
    r = await client.post(f"{OLLAMA_URL}/api/chat", json=cuerpo)
    if r.status_code == 404:
        raise HTTPException(404, f"El modelo '{p.model}' no está disponible")
    if r.status_code != 200:
        raise HTTPException(502, "El motor Ollama devolvió un error")
    d = r.json()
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
        "messages": [m.model_dump() for m in p.messages],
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
    datos += [{"id": m["key"], "object": "model", "owned_by": "lmstudio"} for m in (lmstudio or [])]
    datos = [{"id": a, "object": "model", "owned_by": "coriot"} for a in ("auto", "auto:rapido", "auto:general", "auto:analisis")] + datos
    return {"object": "list", "data": datos}


@app.post("/v1/chat/completions")
async def chat(peticion: PeticionChat, usuario: str = Depends(usuario_actual)):
    if peticion.stream:
        raise HTTPException(400, "El streaming aún no está soportado")
    try:
        es_auto, perfil_pedido = perfil_de_modelo(peticion.model)
    except ValueError as e:
        raise HTTPException(400, str(e))
    perfil = None
    inicio = time.perf_counter()
    async with limite:
        try:
            timeout = httpx.Timeout(TIMEOUT_S, connect=5)
            async with httpx.AsyncClient(timeout=timeout) as client:
                ollama, lmstudio = await asyncio.gather(modelos_ollama(client), modelos_lmstudio(client))
                if ollama is None and lmstudio is None:
                    raise HTTPException(502, "Ningún motor responde")
                if es_auto:
                    perfil = clasificar(peticion.messages, peticion.think, perfil_pedido)
                    disponibles = {"ollama": ollama, "lmstudio": [m["key"] for m in lmstudio] if lmstudio is not None else None}
                    eleccion = elegir_modelo(MATRIZ, perfil, disponibles)
                    if eleccion is None:
                        raise HTTPException(503, f"Ningún modelo del perfil '{perfil}' está disponible")
                    peticion = peticion.model_copy(update={"model": eleccion[0], "think": peticion.think or perfil == "analisis"})
                if peticion.model in (ollama or []):
                    motor = "ollama"
                    contenido, p_tok, g_tok, fin = await consultar_ollama(client, peticion)
                elif any(m["key"] == peticion.model for m in (lmstudio or [])):
                    motor = "lmstudio"
                    contenido, p_tok, g_tok, fin = await consultar_lmstudio(client, peticion)
                else:
                    raise HTTPException(404, f"El modelo '{peticion.model}' no está disponible")
        except HTTPException:
            raise
        except httpx.TimeoutException:
            log.warning("chat usuario=%s modelo=%s error=timeout", usuario, peticion.model)
            raise HTTPException(504, "El motor tardó demasiado en responder")
        except httpx.HTTPError:
            log.warning("chat usuario=%s modelo=%s error=motor_caido", usuario, peticion.model)
            raise HTTPException(502, "El motor no responde")
    log.info(
        "chat usuario=%s perfil=%s modelo=%s motor=%s tiempo=%.2fs prompt_tokens=%s gen_tokens=%s",
        usuario, perfil or "-", peticion.model, motor, time.perf_counter() - inicio, p_tok, g_tok,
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
