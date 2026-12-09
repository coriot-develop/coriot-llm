"""Soporte de imágenes en el chat (API v0.7.1)."""
from app.main import Mensaje, _para_lmstudio, _para_ollama

IMG = "data:image/png;base64,QUJD"


def _con_imagen(texto="¿Qué sensor es?", url=IMG):
    return [{"role": "user", "content": [
        {"type": "text", "text": '<attached_files>\n<file type="file" id="x" name="a.png"/>\n</attached_files>\n\n'},
        {"type": "text", "text": texto},
        {"type": "image_url", "image_url": {"url": url}},
    ]}]


def test_ollama_recibe_imagen_sin_prefijo(cliente, auth, motores):
    cuerpo = {"model": "gemma4:12b", "messages": _con_imagen()}
    assert cliente.post("/v1/chat/completions", json=cuerpo, headers=auth).status_code == 200
    ultimo = motores.llamada("/api/chat")["messages"][-1]
    assert ultimo == {"role": "user", "content": "¿Qué sensor es?", "images": ["QUJD"]}


def test_lmstudio_recibe_formato_openai():
    m = Mensaje(**_con_imagen()[0])
    assert _para_lmstudio(m) == {"role": "user", "content": [
        {"type": "text", "text": "¿Qué sensor es?"},
        {"type": "image_url", "image_url": {"url": IMG}},
    ]}


def test_texto_solo_no_cambia():
    m = Mensaje(role="user", content="hola")
    assert _para_ollama(m) == {"role": "user", "content": "hola"}
    assert _para_lmstudio(m) == {"role": "user", "content": "hola"}


def test_rechaza_enlaces_a_internet(cliente, auth):
    cuerpo = {"model": "gemma4:12b", "messages": _con_imagen(url="https://ejemplo.com/a.png")}
    assert cliente.post("/v1/chat/completions", json=cuerpo, headers=auth).status_code == 422


def test_auto_con_imagen_usa_vision(cliente, auth, motores):
    cuerpo = {"model": "auto", "messages": _con_imagen()}
    r = cliente.post("/v1/chat/completions", json=cuerpo, headers=auth)
    assert r.status_code == 200
    assert r.json()["coriot"]["perfil"] == "vision"


def test_coriot_documentos_rechaza_mas_de_tres_imagenes(cliente, auth, motores):
    mensaje = _con_imagen()[0]
    mensaje["content"] += [{"type": "image_url", "image_url": {"url": IMG}}] * 3
    cuerpo = {"model": "coriot-documentos", "messages": [mensaje]}
    r = cliente.post("/v1/chat/completions", json=cuerpo, headers=auth)
    assert r.status_code == 400
    assert "3 imágenes" in r.json()["detail"]
    assert motores.llamada("/api/chat") is None
