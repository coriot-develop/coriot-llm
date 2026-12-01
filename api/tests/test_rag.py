"""Pruebas del modelo coriot-documentos (RAG) con la base de conocimiento simulada."""
import json

from app import rag

FRAGS = [
    rag.Fragmento("Sistema de detección de animales", 2, 2, "Se usa una LilyGO T-Camera S3.", 0.71),
    rag.Fragmento("Dosificador de agua", 1, 2, "El sensor es un AS5600.", 0.65),
]


def _simular(monkeypatch, fragmentos=FRAGS, error=None):
    llamadas = []

    async def recuperar(client, pregunta):
        llamadas.append(pregunta)
        if error:
            raise error
        return fragmentos

    monkeypatch.setattr(rag, "recuperar", recuperar)
    return llamadas


def _texto_stream(r):
    texto = ""
    for linea in r.text.splitlines():
        if linea.startswith("data: ") and linea != "data: [DONE]":
            d = json.loads(linea[6:])
            for c in d.get("choices", []):
                texto += c["delta"].get("content", "")
    return texto


def test_models_incluye_coriot_documentos(cliente, auth):
    ids = [m["id"] for m in cliente.get("/v1/models", headers=auth).json()["data"]]
    assert rag.MODELO_RAG in ids


def test_rag_busca_con_la_ultima_pregunta_y_usa_gemma(cliente, auth, motores, monkeypatch):
    llamadas = _simular(monkeypatch)
    cuerpo = {"model": "coriot-documentos", "messages": [{"role": "user", "content": "¿Qué placa usaron?"}]}
    r = cliente.post("/v1/chat/completions", json=cuerpo, headers=auth)
    assert r.status_code == 200
    assert llamadas == ["¿Qué placa usaron?"]  # primera pregunta del chat: no se reformula
    enviado = motores.llamada("/api/chat")
    assert enviado["model"] == "gemma4:12b"
    sistema = enviado["messages"][0]
    assert sistema["role"] == "system"
    assert "[1] Sistema de detección de animales (p. 2)" in sistema["content"]
    assert "[2] Dosificador de agua (pp. 1-2)" in sistema["content"]
    assert enviado["messages"][-1]["content"] == "¿Qué placa usaron?"
    assert r.json()["coriot"]["perfil"] == "general"


def test_rag_sin_citas_no_anade_fuentes(cliente, auth, motores, monkeypatch):
    _simular(monkeypatch)
    cuerpo = {"model": "coriot-documentos", "messages": [{"role": "user", "content": "¿Qué placa?"}]}
    r = cliente.post("/v1/chat/completions", json=cuerpo, headers=auth)
    assert r.json()["choices"][0]["message"]["content"] == "respuesta ollama"


def test_rag_anade_solo_las_fuentes_citadas(cliente, auth, motores, monkeypatch):
    _simular(monkeypatch)
    original = motores.__call__

    def con_cita(request):
        if request.url.path == "/api/chat" and not json.loads(request.content).get("stream"):
            motores.llamadas.append((request.url.port, request.url.path, json.loads(request.content)))
            import httpx
            return httpx.Response(200, json={"message": {"content": "Usaron una LilyGO [1]."},
                                             "done_reason": "stop", "prompt_eval_count": 5, "eval_count": 7})
        return original(request)

    monkeypatch.setattr(type(motores), "__call__", lambda self, req: con_cita(req))
    cuerpo = {"model": "coriot-documentos", "messages": [{"role": "user", "content": "¿Qué placa?"}]}
    contenido = cliente.post("/v1/chat/completions", json=cuerpo, headers=auth).json()["choices"][0]["message"]["content"]
    assert contenido.startswith("Usaron una LilyGO [1].")
    assert "**Fuentes**" in contenido
    assert "- [1] Sistema de detección de animales, p. 2" in contenido
    assert "Dosificador" not in contenido


def test_rag_stream_reenvia_trozos(cliente, auth, motores, monkeypatch):
    _simular(monkeypatch)
    cuerpo = {"model": "coriot-documentos", "stream": True, "messages": [{"role": "user", "content": "¿Qué placa?"}]}
    with cliente.stream("POST", "/v1/chat/completions", json=cuerpo, headers=auth) as r:
        r.read()
    assert r.status_code == 200
    assert _texto_stream(r) == "respuesta ollama"
    assert "data: [DONE]" in r.text


def test_rag_base_caida_da_503(cliente, auth, motores, monkeypatch):
    _simular(monkeypatch, error=OSError("sin conexión"))
    cuerpo = {"model": "coriot-documentos", "messages": [{"role": "user", "content": "¿Qué placa?"}]}
    r = cliente.post("/v1/chat/completions", json=cuerpo, headers=auth)
    assert r.status_code == 503
    assert motores.llamada("/api/chat") is None


def test_rag_sin_fragmentos_igual_responde(cliente, auth, motores, monkeypatch):
    _simular(monkeypatch, fragmentos=[])
    cuerpo = {"model": "coriot-documentos", "messages": [{"role": "user", "content": "¿Presupuesto?"}]}
    r = cliente.post("/v1/chat/completions", json=cuerpo, headers=auth)
    assert r.status_code == 200
    assert "No se encontró ningún fragmento" in motores.llamada("/api/chat")["messages"][0]["content"]


def test_citados_reconoce_formatos_y_descarta_fuera_de_rango():
    assert rag.citados("a [2] b [1][3] c [1, 2] d [9] e [0]", 3) == [1, 2, 3]
    assert rag.citados("sin citas", 3) == []


def test_modelos_normales_no_usan_rag(cliente, auth, motores, monkeypatch):
    from app import main as app_main
    monkeypatch.setattr(app_main, "SISTEMA", "")
    llamadas = _simular(monkeypatch)
    cuerpo = {"model": "gemma4:12b", "messages": [{"role": "user", "content": "hola"}]}
    assert cliente.post("/v1/chat/completions", json=cuerpo, headers=auth).status_code == 200
    assert llamadas == []
    assert motores.llamada("/api/chat")["messages"][0]["role"] == "user"


def test_rag_stream_anade_fuentes_al_final(cliente, auth, motores, monkeypatch):
    _simular(monkeypatch)
    original = motores._por_trozos

    def con_cita(trozos):
        return original([
            json.dumps({"message": {"content": "El sensor es un AS5600 [2]."}, "done": False}) + "\n",
            json.dumps({"message": {"content": ""}, "done": True, "done_reason": "stop"}) + "\n",
        ])

    monkeypatch.setattr(motores, "_por_trozos", con_cita)
    cuerpo = {"model": "coriot-documentos", "stream": True, "messages": [{"role": "user", "content": "¿Qué sensor?"}]}
    with cliente.stream("POST", "/v1/chat/completions", json=cuerpo, headers=auth) as r:
        r.read()
    assert _texto_stream(r) == "El sensor es un AS5600 [2].\n\n**Fuentes**\n- [2] Dosificador de agua, pp. 1-2"


# ---------------------------------------------------------------- búsqueda con contexto (v0.7.0)

SEGUIMIENTO = [
    {"role": "user", "content": "¿Qué placa usaron para el nodo que detecta animales?"},
    {"role": "assistant", "content": "Usaron una LilyGO [1].\n\n**Fuentes**\n- [1] Sistema de detección de animales, p. 2"},
    {"role": "user", "content": "¿Y cuánto tarda en clasificar una foto?"},
]


def test_seguimiento_reformula_con_la_conversacion_y_busca_dos_veces(cliente, auth, motores, monkeypatch):
    llamadas = _simular(monkeypatch)
    r = cliente.post("/v1/chat/completions", json={"model": "coriot-documentos", "messages": SEGUIMIENTO}, headers=auth)
    assert r.status_code == 200
    # primero la pregunta tal cual; luego la reformulada (el motor simulado responde "respuesta ollama")
    assert llamadas == ["¿Y cuánto tarda en clasificar una foto?", "respuesta ollama"]
    reformulacion = motores.llamada("/api/chat")
    assert reformulacion["messages"][0]["content"] == rag.REFORMULAR
    contexto = reformulacion["messages"][1]["content"]
    assert "Fuentes: - [1] Sistema de detección de animales" in contexto
    assert contexto.endswith("ÚLTIMA pregunta del usuario: ¿Y cuánto tarda en clasificar una foto?")
    assert reformulacion["think"] is False and reformulacion["options"]["temperature"] == 0


def test_seguimiento_con_reformulacion_fallida_usa_la_busqueda_normal(cliente, auth, motores, monkeypatch):
    llamadas = _simular(monkeypatch)

    async def falla(client, mensajes):
        raise OSError("gemma no responde")

    monkeypatch.setattr(rag, "reformular", falla)
    r = cliente.post("/v1/chat/completions", json={"model": "coriot-documentos", "messages": SEGUIMIENTO}, headers=auth)
    assert r.status_code == 200
    assert llamadas == ["¿Y cuánto tarda en clasificar una foto?"]


def test_unir_quita_repetidos_y_ordena_por_similitud(monkeypatch):
    monkeypatch.setattr(rag, "K", 2)
    a = rag.Fragmento("Doc A", 1, 1, "texto a", 0.60)
    b = rag.Fragmento("Doc B", 2, 2, "texto b", 0.70)
    a2 = rag.Fragmento("Doc A", 1, 1, "texto a", 0.80)
    c = rag.Fragmento("Doc C", 3, 3, "texto c", 0.50)
    assert rag._unir([a, b], [a2, c]) == [a2, b]


def test_sistema_de_coriot_va_delante(cliente, auth, motores, monkeypatch):
    from app import main as app_main
    monkeypatch.setattr(app_main, "SISTEMA", "SISTEMA DE PRUEBA")
    cuerpo = {"model": "gemma4:12b", "messages": [{"role": "user", "content": "hola"}]}
    assert cliente.post("/v1/chat/completions", json=cuerpo, headers=auth).status_code == 200
    mensajes = motores.llamada("/api/chat")["messages"]
    assert mensajes[0] == {"role": "system", "content": "SISTEMA DE PRUEBA"}
    assert mensajes[1] == {"role": "user", "content": "hola"}
    assert len(mensajes) == 2


def test_sistema_se_une_al_del_cliente(cliente, auth, motores, monkeypatch):
    from app import main as app_main
    monkeypatch.setattr(app_main, "SISTEMA", "SISTEMA DE PRUEBA")
    cuerpo = {"model": "gemma4:12b", "messages": [
        {"role": "system", "content": "Sé breve"},
        {"role": "user", "content": "hola"},
    ]}
    assert cliente.post("/v1/chat/completions", json=cuerpo, headers=auth).status_code == 200
    mensajes = motores.llamada("/api/chat")["messages"]
    assert mensajes[0] == {"role": "system", "content": "SISTEMA DE PRUEBA\n\nSé breve"}
    assert len(mensajes) == 2


def test_historial_sin_seccion_fuentes():
    from app import rag
    from app.main import Mensaje
    mensajes = [
        Mensaje(role="user", content="¿De qué trata el documento?"),
        Mensaje(role="assistant", content="Trata de sensores [1].\n\n**Fuentes**\n- [1] Documento X, p. 1"),
        Mensaje(role="user", content="¿Qué sensores usa?"),
    ]
    salida = rag.armar_mensajes(mensajes, [])
    assert salida[2] == {"role": "assistant", "content": "Trata de sensores [1]."}
    assert salida[1]["content"] == "¿De qué trata el documento?"
    assert salida[3]["content"] == "¿Qué sensores usa?"
