import os

import httpx
from fastapi import FastAPI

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
