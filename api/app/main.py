import asyncio
import logging
import os
import time
import uuid
from typing import Literal

import httpx
from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from app.auth import usuario_actual

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
NUM_CTX = int(os.getenv("NUM_CTX", "16384"))
MAX_CONCURRENTES = int(os.getenv("MAX_CONCURRENTES", "2"))
TIMEOUT_S = float(os.getenv("TIMEOUT_S", "300"))

log = logging.getLogger("uvicorn.error")
limite = asyncio.Semaphore(MAX_CONCURRENTES)

app = FastAPI(title="Coriot_IA API", version="0.1.0")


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


@app.get("/health")
async def health():
    estado = {"api": "ok", "ollama": "caido"}
    try:
        async with httpx.AsyncClient(timeout=3) as client:
            r = await client.get(OLLAMA_URL)
            if r.status_code == 200:
                estado["ollama"] = "ok"
    except httpx.HTTPError:
        pass
    return estado


@app.get("/v1/models")
async def listar_modelos(usuario: str = Depends(usuario_actual)):
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(f"{OLLAMA_URL}/api/tags")
            r.raise_for_status()
    except httpx.HTTPError:
        raise HTTPException(502, "El motor Ollama no responde")
    modelos = [
        {"id": m["name"], "object": "model", "owned_by": "ollama"}
        for m in r.json().get("models", [])
    ]
    return {"object": "list", "data": modelos}


@app.post("/v1/chat/completions")
async def chat(peticion: PeticionChat, usuario: str = Depends(usuario_actual)):
    if peticion.stream:
        raise HTTPException(400, "El streaming aún no está soportado")
    opciones = {"num_ctx": NUM_CTX}
    if peticion.temperature is not None:
        opciones["temperature"] = peticion.temperature
    if peticion.top_p is not None:
        opciones["top_p"] = peticion.top_p
    if peticion.max_tokens is not None:
        opciones["num_predict"] = peticion.max_tokens
    cuerpo = {
        "model": peticion.model,
        "messages": [m.model_dump() for m in peticion.messages],
        "stream": False,
        "think": peticion.think,
        "options": opciones,
    }
    inicio = time.perf_counter()
    async with limite:
        try:
            timeout = httpx.Timeout(TIMEOUT_S, connect=5)
            async with httpx.AsyncClient(timeout=timeout) as client:
                r = await client.post(f"{OLLAMA_URL}/api/chat", json=cuerpo)
        except httpx.TimeoutException:
            log.warning("chat usuario=%s modelo=%s error=timeout", usuario, peticion.model)
            raise HTTPException(504, "El motor tardó demasiado en responder")
        except httpx.HTTPError:
            log.warning("chat usuario=%s modelo=%s error=motor_caido", usuario, peticion.model)
            raise HTTPException(502, "El motor Ollama no responde")
    if r.status_code == 404:
        raise HTTPException(404, f"El modelo '{peticion.model}' no está disponible")
    if r.status_code != 200:
        log.warning("chat usuario=%s modelo=%s error=motor_%s", usuario, peticion.model, r.status_code)
        raise HTTPException(502, "El motor devolvió un error")
    datos = r.json()
    prompt_tokens = datos.get("prompt_eval_count", 0)
    gen_tokens = datos.get("eval_count", 0)
    log.info(
        "chat usuario=%s modelo=%s motor=ollama tiempo=%.2fs prompt_tokens=%s gen_tokens=%s",
        usuario, peticion.model, time.perf_counter() - inicio, prompt_tokens, gen_tokens,
    )
    return {
        "id": f"chatcmpl-{uuid.uuid4().hex}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": peticion.model,
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": datos.get("message", {}).get("content", ""),
                },
                "finish_reason": "length" if datos.get("done_reason") == "length" else "stop",
            }
        ],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": gen_tokens,
            "total_tokens": prompt_tokens + gen_tokens,
        },
    }
