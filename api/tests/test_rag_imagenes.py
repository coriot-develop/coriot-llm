"""coriot-documentos con imágenes (API v0.8.0): gemma describe la imagen, la descripción se usa
para buscar y la respuesta final ve la imagen y los fragmentos."""
import json

from app import rag
from app.main import Mensaje

IMG = "data:image/png;base64,QUJD"
FRAGS = [rag.Fragmento("SpectraNode", 3, 4, "Montaje con luminaria LED hortícola.", 0.70)]


def _simular(monkeypatch, fragmentos=FRAGS):
    busquedas = []

    async def recuperar(client, pregunta):
        busquedas.append(pregunta)
        return fragmentos

    monkeypatch.setattr(rag, "recuperar", recuperar)
    return busquedas


def _mensaje(texto="¿Hemos trabajado con esto?", imagenes=1):
    partes = [{"type": "text", "text": texto}] if texto else []
    partes += [{"type": "image_url", "image_url": {"url": IMG}}] * imagenes
    return {"role": "user", "content": partes}


def _chats(motores):
    return [c for _, r, c in motores.llamadas if r == "/api/chat"]


def _texto_stream(r):
    texto = ""
    for linea in r.text.splitlines():
        if linea.startswith("data: ") and linea != "data: [DONE]":
            for c in json.loads(linea[6:]).get("choices", []):
                texto += c["delta"].get("content", "")
    return texto


def test_describe_busca_con_la_descripcion_y_responde_viendo_la_imagen(cliente, auth, motores, monkeypatch):
    busquedas = _simular(monkeypatch)
    cuerpo = {"model": "coriot-documentos", "messages": [_mensaje()]}
    r = cliente.post("/v1/chat/completions", json=cuerpo, headers=auth)
    assert r.status_code == 200
    descripcion, final = _chats(motores)
    # 1) descripción: gemma, sin razonamiento, temperatura 0, con la imagen sin prefijo
    assert descripcion["model"] == "gemma4:12b"
    assert descripcion["think"] is False and descripcion["options"]["temperature"] == 0
    assert descripcion["options"]["num_predict"] == 500
    assert descripcion["messages"] == [{"role": "user", "content": rag.DESCRIBIR, "images": ["QUJD"]}]
    # 2) búsqueda: pregunta + descripción (el motor simulado describe "respuesta ollama")
    assert busquedas == ["¿Hemos trabajado con esto?\n\nDescripción de la imagen: respuesta ollama"]
    # 3) respuesta: reglas de imagen y descripción en el sistema, imagen en el último mensaje
    sistema = final["messages"][0]["content"]
    assert rag.REGLAS_IMAGEN in sistema
    assert "DESCRIPCIÓN AUTOMÁTICA DE LA IMAGEN:\nrespuesta ollama" in sistema
    assert final["messages"][-1] == {"role": "user", "content": "¿Hemos trabajado con esto?", "images": ["QUJD"]}
    assert r.json()["coriot"]["perfil"] == "vision"
    contenido = r.json()["choices"][0]["message"]["content"]
    assert contenido.endswith("_Imagen — descripción usada para buscar:_ respuesta ollama")


def test_imagen_sin_texto_usa_pregunta_por_defecto(cliente, auth, motores, monkeypatch):
    busquedas = _simular(monkeypatch)
    cuerpo = {"model": "coriot-documentos", "messages": [_mensaje(texto="")]}
    assert cliente.post("/v1/chat/completions", json=cuerpo, headers=auth).status_code == 200
    assert busquedas == ["Descripción de la imagen: respuesta ollama"]
    assert _chats(motores)[-1]["messages"][-1]["content"] == rag.PREGUNTA_IMAGEN


def test_descripcion_fallida_busca_solo_con_el_texto_y_avisa(cliente, auth, motores, monkeypatch):
    busquedas = _simular(monkeypatch)

    async def falla(client, url):
        raise OSError("gemma no responde")

    monkeypatch.setattr(rag, "describir", falla)
    cuerpo = {"model": "coriot-documentos", "messages": [_mensaje()]}
    r = cliente.post("/v1/chat/completions", json=cuerpo, headers=auth)
    assert r.status_code == 200
    assert busquedas == ["¿Hemos trabajado con esto?"]
    final = _chats(motores)[-1]
    assert "No se pudo describir la imagen" in final["messages"][0]["content"]
    assert final["messages"][-1]["images"] == ["QUJD"]
    assert "no se pudo describir la imagen" in r.json()["choices"][0]["message"]["content"]


def test_varias_imagenes_se_describen_todas(cliente, auth, motores, monkeypatch):
    busquedas = _simular(monkeypatch)
    cuerpo = {"model": "coriot-documentos", "messages": [_mensaje(imagenes=2)]}
    assert cliente.post("/v1/chat/completions", json=cuerpo, headers=auth).status_code == 200
    assert len(_chats(motores)) == 3  # dos descripciones y la respuesta
    assert "Imagen 1: respuesta ollama Imagen 2: respuesta ollama" in busquedas[0]
    assert _chats(motores)[-1]["messages"][-1]["images"] == ["QUJD", "QUJD"]


def test_stream_anade_la_descripcion_al_final(cliente, auth, motores, monkeypatch):
    _simular(monkeypatch)
    cuerpo = {"model": "coriot-documentos", "stream": True, "messages": [_mensaje()]}
    with cliente.stream("POST", "/v1/chat/completions", json=cuerpo, headers=auth) as r:
        r.read()
    assert r.status_code == 200
    assert _texto_stream(r) == "respuesta ollama\n\n_Imagen — descripción usada para buscar:_ respuesta ollama"


def test_solo_cuentan_las_imagenes_del_ultimo_mensaje(cliente, auth, motores, monkeypatch):
    busquedas = _simular(monkeypatch)
    mensajes = [
        _mensaje(),
        {"role": "assistant", "content": "Podría ser SpectraNode [1].\n\n**Fuentes**\n- [1] SpectraNode, pp. 3-4"
                                         "\n\n_Imagen — descripción usada para buscar:_ una luminaria"},
        {"role": "user", "content": "¿En qué página está?"},
    ]
    r = cliente.post("/v1/chat/completions", json={"model": "coriot-documentos", "messages": mensajes}, headers=auth)
    assert r.status_code == 200
    assert r.json()["coriot"]["perfil"] == "general"
    assert busquedas[0] == "¿En qué página está?"  # sin descripción: no se describe nada
    final = _chats(motores)[-1]
    assert all("images" not in m for m in final["messages"])
    assert rag.REGLAS_IMAGEN not in final["messages"][0]["content"]
    assert "_Imagen —" not in r.json()["choices"][0]["message"]["content"]


def test_historial_quita_la_linea_de_la_imagen():
    mensajes = [
        Mensaje(role="user", content="¿Qué es esto?"),
        Mensaje(role="assistant", content="Podría ser SpectraNode [1].\n\n**Fuentes**\n- [1] SpectraNode, p. 3"
                                          "\n\n_Imagen — descripción usada para buscar:_ una luminaria"),
        Mensaje(role="assistant", content="No encontré evidencia.\n\n_Imagen — no se pudo describir la imagen._"),
        Mensaje(role="user", content="¿Y la página?"),
    ]
    salida = rag.armar_mensajes(mensajes, [])
    assert salida[2]["content"] == "Podría ser SpectraNode [1]."
    assert salida[3]["content"] == "No encontré evidencia."
    transcripcion = rag._transcripcion(mensajes)
    assert "una luminaria" not in transcripcion and "no se pudo describir" not in transcripcion
    assert "Fuentes: - [1] SpectraNode, p. 3" in transcripcion


# ---------------------------------------------------------------- limpieza de la descripción (v0.8.1)

def test_limpiar_descripcion_quita_formato_y_latex():
    crudo = ("La imagen muestra **dos gráficos** frente a la longitud de onda ($\\lambda$ en nm).\n"
             "**Leyenda superior:**\n* OHSP-350C-derived target\n* Uncorrected AS7265x\n"
             "## Proceso\n1. Reference Target Generation (**351 $\\rightarrow$ 14**) * Model B (INT8)")
    assert rag.limpiar_descripcion(crudo) == (
        "La imagen muestra dos gráficos frente a la longitud de onda (λ en nm). Leyenda superior: "
        "OHSP-350C-derived target Uncorrected AS7265x Proceso 1. Reference Target Generation (351 → 14) "
        "Model B (INT8)")


def test_limpiar_descripcion_respeta_guiones_y_cifras():
    assert rag.limpiar_descripcion("Rango 410–760 nm, split 70% - 15% - 15%, 3 temp.") == \
        "Rango 410–760 nm, split 70% - 15% - 15%, 3 temp."


def test_descripcion_llega_limpia_a_la_busqueda(cliente, auth, motores, monkeypatch):
    busquedas = _simular(monkeypatch)

    async def con_formato(client, url):
        return rag.limpiar_descripcion("**AS7265x** y $\\lambda$")

    monkeypatch.setattr(rag, "describir", con_formato)
    cuerpo = {"model": "coriot-documentos", "messages": [_mensaje()]}
    r = cliente.post("/v1/chat/completions", json=cuerpo, headers=auth)
    assert busquedas == ["¿Hemos trabajado con esto?\n\nDescripción de la imagen: AS7265x y λ"]
    assert r.json()["choices"][0]["message"]["content"].endswith("buscar:_ AS7265x y λ")


def test_reglas_de_imagen_incluyen_la_de_no_rellenar():
    assert "11. Cita solo los fragmentos que se relacionan directamente con la imagen" in rag.REGLAS_IMAGEN


def test_reglas_de_imagen_lo_de_la_imagen_no_lleva_cita():
    assert "Lo que tomes de la imagen o de su descripción no lleva cita" in rag.REGLAS_IMAGEN
