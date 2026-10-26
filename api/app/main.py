import os

import httpx
from fastapi import Depends, FastAPI, HTTPException

from app.auth import usuario_actual

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")

app = FastAPI(title="Coriot_IA API", version="0.1.0")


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
