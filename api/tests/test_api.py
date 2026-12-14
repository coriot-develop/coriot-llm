import json
import httpx

PREGUNTA = {"role": "user", "content": "hola"}


def chat(cliente, auth, modelo, **extra):
    cuerpo = {"model": modelo, "messages": [PREGUNTA], **extra}
    return cliente.post("/v1/chat/completions", headers=auth, json=cuerpo)


# --- salud ---

def test_health_sin_clave(cliente):
    r = cliente.get("/health")
    assert r.status_code == 200
    assert r.json() == {"api": "ok", "ollama": "ok", "lmstudio": "ok"}


def test_health_con_ollama_caido(cliente, motores):
    motores.ollama_caido = True
    d = cliente.get("/health").json()
    assert d["ollama"] == "caido" and d["lmstudio"] == "ok"


# --- listado de modelos ---

def test_models_sin_clave_da_401(cliente):
    assert cliente.get("/v1/models").status_code == 401


def test_models_con_clave_falsa_da_401(cliente):
    r = cliente.get("/v1/models", headers={"Authorization": "Bearer cor-falsa"})
    assert r.status_code == 401


def test_models_lista_los_dos_motores_sin_embeddings(cliente, auth, monkeypatch):
    monkeypatch.setattr("app.main.MOSTRAR_LMSTUDIO", True)
    r = cliente.get("/v1/models", headers=auth)
    assert r.status_code == 200
    ids = {m["id"]: m["owned_by"] for m in r.json()["data"] if m["owned_by"] != "coriot"}
    assert ids == {"gemma4:12b": "ollama", "qwen3.5:9b": "ollama", "qwen/qwen3.5-9b": "lmstudio"}


def test_models_con_un_motor_caido_lista_el_otro(cliente, auth, motores, monkeypatch):
    monkeypatch.setattr("app.main.MOSTRAR_LMSTUDIO", True)
    motores.ollama_caido = True
    ids = [m["id"] for m in cliente.get("/v1/models", headers=auth).json()["data"] if m["owned_by"] != "coriot"]
    assert ids == ["qwen/qwen3.5-9b"]


# --- chat ---

def test_chat_sin_clave_da_401(cliente):
    r = cliente.post("/v1/chat/completions", json={"model": "gemma4:12b", "messages": [PREGUNTA]})
    assert r.status_code == 401


def test_chat_ollama(cliente, auth, motores):
    r = chat(cliente, auth, "gemma4:12b")
    assert r.status_code == 200
    d = r.json()
    assert d["choices"][0]["message"]["content"] == "respuesta ollama"
    assert d["usage"] == {"prompt_tokens": 5, "completion_tokens": 7, "total_tokens": 12}
    cuerpo = motores.llamada("/api/chat")
    assert cuerpo["think"] is False and cuerpo["options"]["num_ctx"] == 16384


def test_chat_lmstudio_apaga_el_razonamiento(cliente, auth, motores):
    r = chat(cliente, auth, "qwen/qwen3.5-9b")
    assert r.status_code == 200
    assert r.json()["choices"][0]["message"]["content"] == "respuesta lmstudio"
    assert motores.llamada("/v1/chat/completions")["reasoning_effort"] == "none"


def test_chat_lmstudio_con_think_no_manda_reasoning_effort(cliente, auth, motores):
    assert chat(cliente, auth, "qwen/qwen3.5-9b", think=True).status_code == 200
    assert "reasoning_effort" not in motores.llamada("/v1/chat/completions")


def test_chat_lmstudio_carga_el_modelo_si_no_esta_cargado(cliente, auth, motores):
    motores.lm_modelos[0]["loaded_instances"] = []
    assert chat(cliente, auth, "qwen/qwen3.5-9b").status_code == 200
    assert motores.llamada("/api/v1/models/load") == {"model": "qwen/qwen3.5-9b", "context_length": 16384}


def test_chat_lmstudio_recarga_si_el_contexto_es_corto(cliente, auth, motores):
    motores.lm_modelos[0]["loaded_instances"][0]["config"]["context_length"] = 8192
    assert chat(cliente, auth, "qwen/qwen3.5-9b").status_code == 200
    assert motores.llamada("/api/v1/models/unload") == {"instance_id": "qwen/qwen3.5-9b"}
    assert motores.llamada("/api/v1/models/load")["context_length"] == 16384


def test_chat_lmstudio_sin_memoria_da_503(cliente, auth, motores):
    motores.lm_modelos[0]["loaded_instances"] = []
    motores.carga_estado = 500
    assert chat(cliente, auth, "qwen/qwen3.5-9b").status_code == 503


# --- fallos ---

def test_chat_modelo_inexistente_da_404(cliente, auth):
    r = chat(cliente, auth, "no-existe")
    assert r.status_code == 404
    assert "no-existe" in r.json()["detail"]


def test_chat_con_los_dos_motores_caidos_da_502(cliente, auth, motores):
    motores.ollama_caido = True
    motores.lm_caido = True
    assert chat(cliente, auth, "gemma4:12b").status_code == 502


def test_chat_con_un_motor_caido_sigue_sirviendo_el_otro(cliente, auth, motores):
    motores.ollama_caido = True
    assert chat(cliente, auth, "qwen/qwen3.5-9b").status_code == 200


def test_chat_tiempo_agotado_da_504(cliente, auth, motores):
    motores.chat_error = httpx.ReadTimeout("lento")
    assert chat(cliente, auth, "gemma4:12b").status_code == 504


# --- validación de la petición ---

def _eventos(r):
    eventos = []
    for linea in r.text.splitlines():
        if linea.startswith("data: "):
            dato = linea[6:]
            eventos.append(dato if dato == "[DONE]" else json.loads(dato))
    return eventos


def _texto(eventos):
    return "".join(e["choices"][0]["delta"].get("content", "") for e in eventos if isinstance(e, dict) and "choices" in e)


def test_stream_ollama_reenvia_trozos(cliente, auth, motores):
    r = _chat(cliente, auth, "gemma4:12b", "hola", stream=True)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    ev = _eventos(r)
    assert ev[-1] == "[DONE]"
    assert ev[0]["coriot"] == {"perfil": None, "motor": "ollama"}
    assert _texto(ev) == "respuesta ollama"
    assert ev[-2]["choices"][0]["finish_reason"] == "stop"
    assert motores.llamada("/api/chat")["stream"] is True


def test_stream_lmstudio_reenvia_trozos(cliente, auth, motores):
    r = _chat(cliente, auth, "qwen/qwen3.5-9b", "hola", stream=True)
    assert r.status_code == 200
    ev = _eventos(r)
    assert ev[0]["coriot"]["motor"] == "lmstudio"
    assert _texto(ev) == "respuesta lmstudio"
    assert ev[-1] == "[DONE]"
    enviado = motores.llamada("/v1/chat/completions")
    assert enviado["stream"] is True and enviado["reasoning_effort"] == "none"


def test_stream_con_auto(cliente, auth, motores):
    ev = _eventos(_chat(cliente, auth, "auto", "hola", stream=True))
    assert ev[0]["coriot"]["perfil"] == "rapido"
    assert ev[0]["model"] == "gemma4:12b"


def test_stream_modelo_inexistente_da_404(cliente, auth, motores):
    assert _chat(cliente, auth, "no-existe", "hola", stream=True).status_code == 404


def test_stream_corte_a_mitad_envia_error(cliente, auth, motores):
    motores.corte = httpx.ReadTimeout("lento")
    r = _chat(cliente, auth, "gemma4:12b", "hola", stream=True)
    assert r.status_code == 200
    ev = _eventos(r)
    assert any(isinstance(e, dict) and "tardó" in e.get("error", {}).get("message", "") for e in ev)
    assert ev[-1] == "[DONE]"


def test_stream_libera_la_cola(cliente, auth, motores):
    from app import main
    _chat(cliente, auth, "gemma4:12b", "hola", stream=True)
    _chat(cliente, auth, "no-existe", "hola", stream=True)
    motores.corte = httpx.ReadTimeout("lento")
    _chat(cliente, auth, "gemma4:12b", "hola", stream=True)
    assert main.limite._value == main.MAX_CONCURRENTES


def test_chat_sin_mensajes_da_422(cliente, auth):
    r = cliente.post("/v1/chat/completions", headers=auth, json={"model": "gemma4:12b"})
    assert r.status_code == 422


def test_chat_max_tokens_fuera_de_rango_da_422(cliente, auth):
    assert chat(cliente, auth, "gemma4:12b", max_tokens=0).status_code == 422


def test_models_incluye_perfiles_auto(cliente, auth):
    ids = [m["id"] for m in cliente.get("/v1/models", headers=auth).json()["data"]]
    assert ids[:4] == ["auto", "auto:rapido", "auto:general", "auto:analisis"]


# --- Enrutador (model: "auto") ---

def _chat(cliente, auth, modelo, texto, **extra):
    cuerpo = {"model": modelo, "messages": [{"role": "user", "content": texto}], **extra}
    return cliente.post("/v1/chat/completions", headers=auth, json=cuerpo)


def test_auto_saludo_va_a_rapido(cliente, auth, motores):
    r = _chat(cliente, auth, "auto", "hola")
    assert r.status_code == 200
    j = r.json()
    assert j["coriot"] == {"perfil": "rapido", "motor": "ollama"}
    assert j["model"] == "gemma4:12b"
    assert motores.llamada("/api/chat")["model"] == "gemma4:12b"


def test_auto_pregunta_va_a_general(cliente, auth, motores):
    j = _chat(cliente, auth, "auto", "¿Qué es un PID?").json()
    assert j["coriot"] == {"perfil": "general", "motor": "ollama"}
    assert j["model"] == "gemma4:12b"


def test_auto_sin_gemma_usa_qwen(cliente, auth, motores):
    motores.ollama_modelos = ["qwen3.5:9b"]
    j = _chat(cliente, auth, "auto", "¿Qué es un PID?").json()
    assert j["model"] == "qwen3.5:9b"
    assert j["coriot"]["motor"] == "ollama"


def test_auto_con_ollama_caido_usa_lmstudio(cliente, auth, motores):
    motores.ollama_caido = True
    r = _chat(cliente, auth, "auto", "¿Qué es un PID?")
    assert r.status_code == 200
    j = r.json()
    assert j["model"] == "qwen/qwen3.5-9b"
    assert j["coriot"] == {"perfil": "general", "motor": "lmstudio"}
    assert motores.llamada("/v1/chat/completions")["model"] == "qwen/qwen3.5-9b"


def test_auto_analisis_activa_razonamiento(cliente, auth, motores):
    j = _chat(cliente, auth, "auto:analisis", "Compara dos controladores").json()
    assert j["coriot"]["perfil"] == "analisis"
    assert j["model"] == "qwen3.5:9b"
    assert motores.llamada("/api/chat")["think"] is True


def test_auto_think_true_va_a_analisis(cliente, auth, motores):
    j = _chat(cliente, auth, "auto", "hola", think=True).json()
    assert j["coriot"]["perfil"] == "analisis"


def test_auto_perfil_inexistente_da_400(cliente, auth, motores):
    r = _chat(cliente, auth, "auto:inventado", "hola")
    assert r.status_code == 400
    assert "inventado" in r.json()["detail"]


def test_auto_perfil_sin_modelos_da_503(cliente, auth, motores):
    motores.ollama_modelos = []
    r = _chat(cliente, auth, "auto:vision", "describe la imagen")
    assert r.status_code == 503


def test_modelo_explicito_no_usa_enrutador(cliente, auth, motores):
    j = _chat(cliente, auth, "gemma4:12b", "hola").json()
    assert j["model"] == "gemma4:12b"
    assert j["coriot"] == {"perfil": None, "motor": "ollama"}
