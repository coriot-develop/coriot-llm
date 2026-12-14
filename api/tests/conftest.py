import hashlib
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app as aplicacion

CLAVE = "cor-clave-de-prueba"


class Motores:
    """Simula Ollama (puerto 11434) y LM Studio (puerto 1234)."""

    def __init__(self):
        self.ollama_modelos = ["gemma4:12b", "qwen3.5:9b"]
        self.lm_modelos = [
            {
                "type": "llm",
                "key": "qwen/qwen3.5-9b",
                "loaded_instances": [{"id": "qwen/qwen3.5-9b", "config": {"context_length": 16384}}],
            },
            {"type": "embedding", "key": "text-embedding-nomic-embed-text-v1.5", "loaded_instances": []},
        ]
        self.ollama_caido = False
        self.lm_caido = False
        self.chat_error = None
        self.carga_estado = 200
        self.llamadas = []
        self.corte = None
        # Llamadas a herramientas que "devuelve" Ollama (v0.9.0); None = ninguna
        self.tool_calls = None

    def __call__(self, request):
        puerto, ruta = request.url.port, request.url.path
        cuerpo = json.loads(request.content) if request.content else {}
        self.llamadas.append((puerto, ruta, cuerpo))
        if puerto == 11434:
            if self.ollama_caido:
                raise httpx.ConnectError("caido", request=request)
            if ruta in ("", "/"):
                return httpx.Response(200, text="Ollama is running")
            if ruta == "/api/tags":
                return httpx.Response(200, json={"models": [{"name": n} for n in self.ollama_modelos]})
            if ruta == "/api/chat":
                if self.chat_error:
                    raise self.chat_error
                if cuerpo.get("stream"):
                    llamada = {"message": {"content": "", "tool_calls": self.tool_calls}, "done": False}
                    return self._por_trozos([
                        json.dumps({"message": {"content": "respuesta "}, "done": False}) + "\n",
                        json.dumps({"message": {"content": "ollama"}, "done": False}) + "\n",
                        *([json.dumps(llamada) + "\n"] if self.tool_calls else []),
                        json.dumps({"message": {"content": ""}, "done": True, "done_reason": "stop",
                                    "prompt_eval_count": 5, "eval_count": 7}) + "\n",
                    ])
                return httpx.Response(
                    200,
                    json={
                        "message": {"role": "assistant", "content": "respuesta ollama",
                                    **({"tool_calls": self.tool_calls} if self.tool_calls else {})},
                        "done_reason": "stop",
                        "prompt_eval_count": 5,
                        "eval_count": 7,
                    },
                )
        if puerto == 1234:
            if self.lm_caido:
                raise httpx.ConnectError("caido", request=request)
            if ruta == "/api/v1/models":
                return httpx.Response(200, json={"models": self.lm_modelos})
            if ruta == "/api/v1/models/load":
                estado = self.carga_estado.pop(0) if isinstance(self.carga_estado, list) else self.carga_estado
                return httpx.Response(estado, json={"status": "loaded"})
            if ruta == "/api/v1/models/unload":
                return httpx.Response(200, json={})
            if ruta == "/v1/chat/completions":
                if self.chat_error:
                    raise self.chat_error
                if cuerpo.get("stream"):
                    return self._por_trozos([
                        "data: " + json.dumps({"choices": [{"delta": {"content": "respuesta "}, "finish_reason": None}]}) + "\n\n",
                        "data: " + json.dumps({"choices": [{"delta": {"content": "lmstudio"}, "finish_reason": "stop"}],
                                               "usage": {"prompt_tokens": 4, "completion_tokens": 6}}) + "\n\n",
                        "data: [DONE]\n\n",
                    ])
                return httpx.Response(
                    200,
                    json={
                        "choices": [{"message": {"content": "respuesta lmstudio"}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 4, "completion_tokens": 6},
                    },
                )
        return httpx.Response(404, json={"error": "ruta no simulada"})

    def _por_trozos(self, trozos):
        corte = self.corte

        async def generar():
            for i, t in enumerate(trozos):
                if corte is not None and i == 1:
                    raise corte
                yield t.encode()

        return httpx.Response(200, content=generar())

    def llamada(self, ruta):
        """Cuerpo de la primera llamada a esa ruta, o None si no hubo."""
        return next((c for _, r, c in self.llamadas if r == ruta), None)


@pytest.fixture
def motores(monkeypatch):
    simulados = Motores()
    real = httpx.AsyncClient

    class ClienteFalso(real):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(simulados)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", ClienteFalso)
    return simulados


@pytest.fixture
def cliente(monkeypatch, tmp_path, motores):
    claves = tmp_path / "api_keys.json"
    claves.write_text(json.dumps({"prueba": hashlib.sha256(CLAVE.encode()).hexdigest()}))
    monkeypatch.setattr("app.auth.RUTA_CLAVES", claves)
    return TestClient(aplicacion)


@pytest.fixture
def auth():
    return {"Authorization": f"Bearer {CLAVE}"}
