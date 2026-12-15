"""v0.9.3: avisos claros cuando falta el motor principal (Ollama) para imágenes o documentos."""
from app import main, rag

IMG = "data:image/png;base64,QUJD"


def _con_imagen(modelo="auto", stream=False):
    return {"model": modelo, "stream": stream, "messages": [{"role": "user", "content": [
        {"type": "text", "text": "¿Qué es?"}, {"type": "image_url", "image_url": {"url": IMG}}]}]}


def _sin_busqueda(monkeypatch):
    llamadas = []

    async def recuperar(client, pregunta):
        llamadas.append(pregunta)
        return []

    monkeypatch.setattr(rag, "recuperar", recuperar)
    return llamadas


def test_imagen_con_ollama_caido_explica_que_paso(cliente, auth, motores):
    motores.ollama_caido = True
    r = cliente.post("/v1/chat/completions", headers=auth, json=_con_imagen())
    assert r.status_code == 503
    assert r.json()["detail"] == main.SIN_MOTOR_IMAGENES
    assert motores.llamada("/v1/chat/completions") is None   # no se intenta con LM Studio


def test_imagen_en_stream_con_ollama_caido(cliente, auth, motores):
    motores.ollama_caido = True
    r = cliente.post("/v1/chat/completions", headers=auth, json=_con_imagen(stream=True))
    assert r.status_code == 503
    assert "sin la imagen" in r.json()["detail"]


def test_texto_con_ollama_caido_sigue_respondiendo(cliente, auth, motores):
    motores.ollama_caido = True
    cuerpo = {"model": "auto", "messages": [{"role": "user", "content": "¿Qué es un PID?"}]}
    assert cliente.post("/v1/chat/completions", headers=auth, json=cuerpo).status_code == 200


def test_documentos_con_ollama_caido_explica_que_paso(cliente, auth, motores, monkeypatch):
    llamadas = _sin_busqueda(monkeypatch)
    motores.ollama_caido = True
    cuerpo = {"model": rag.MODELO_RAG, "messages": [{"role": "user", "content": "¿Qué placa usaron?"}]}
    r = cliente.post("/v1/chat/completions", headers=auth, json=cuerpo)
    assert r.status_code == 503
    assert r.json()["detail"] == main.SIN_MOTOR_DOCUMENTOS
    assert llamadas == []


def test_documentos_con_imagen_y_ollama_caido(cliente, auth, motores, monkeypatch):
    _sin_busqueda(monkeypatch)
    motores.ollama_caido = True
    r = cliente.post("/v1/chat/completions", headers=auth, json=_con_imagen(rag.MODELO_RAG))
    assert r.status_code == 503
    assert r.json()["detail"] == main.SIN_MOTOR_DOCUMENTOS


def test_imagen_sin_gemma_pero_con_ollama_tambien_avisa(cliente, auth, motores):
    motores.ollama_modelos = ["qwen3.5:9b"]
    r = cliente.post("/v1/chat/completions", headers=auth, json=_con_imagen())
    assert r.status_code == 503
    assert r.json()["detail"] == main.SIN_MOTOR_IMAGENES
