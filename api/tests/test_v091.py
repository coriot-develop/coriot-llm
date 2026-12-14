"""Mejoras de la v0.9.1: límite de entrada, reintento de carga en LM Studio, visión solo con gemma,
modelo principal en memoria y aviso de cola."""
import json

import pytest

from app import main
from app.main import Mensaje

IMG = "data:image/png;base64,QUJD"


def _chat(cliente, auth, modelo, texto, **extra):
    cuerpo = {"model": modelo, "messages": [{"role": "user", "content": texto}], **extra}
    return cliente.post("/v1/chat/completions", headers=auth, json=cuerpo)


def _eventos(r):
    salida = []
    for linea in r.text.splitlines():
        if linea.startswith("data: "):
            dato = linea[6:]
            salida.append(dato if dato == "[DONE]" else json.loads(dato))
    return salida


def _texto(eventos):
    return "".join(
        (e["choices"][0]["delta"].get("content") or "")
        for e in eventos if isinstance(e, dict) and e.get("choices")
    )


# --- límite de entrada ---

def test_texto_demasiado_largo_da_400_sin_llamar_al_motor(cliente, auth, motores):
    r = _chat(cliente, auth, "gemma4:12b", "palabra " * 10000)   # 80 000 caracteres ≈ 17 800 tokens estimados
    assert r.status_code == 400
    assert "demasiado largo" in r.json()["detail"]
    assert motores.llamada("/api/chat") is None


def test_texto_largo_que_cabe_pasa(cliente, auth, motores):
    r = _chat(cliente, auth, "gemma4:12b", "palabra " * 7500)    # 60 000 caracteres ≈ 13 300 tokens estimados (el caso de 15 000 de la evaluación)
    assert r.status_code == 200


def test_max_tokens_grande_reduce_el_limite(cliente, auth, motores):
    r = _chat(cliente, auth, "gemma4:12b", "palabra " * 5000, max_tokens=8192)   # ≈ 8900 + 8192
    assert r.status_code == 400


def test_conversacion_larga_tambien_cuenta(cliente, auth, motores):
    trozo = "x" * 20000
    mensajes = [{"role": "user", "content": trozo}, {"role": "assistant", "content": trozo},
                {"role": "user", "content": trozo}, {"role": "assistant", "content": trozo}]
    r = cliente.post("/v1/chat/completions", headers=auth, json={"model": "gemma4:12b", "messages": mensajes})
    assert r.status_code == 400
    assert "chat nuevo" in r.json()["detail"]


def test_imagenes_cuentan_en_el_tamano():
    m = Mensaje(role="user", content=[{"type": "text", "text": "abcde" * 9},
                                      {"type": "image_url", "image_url": {"url": IMG}}])
    assert main.tokens_estimados([m]) == 10 + main.TOKENS_POR_IMAGEN


def test_stream_demasiado_largo_da_400(cliente, auth, motores):
    r = _chat(cliente, auth, "gemma4:12b", "palabra " * 10000, stream=True)
    assert r.status_code == 400


# --- LM Studio solo como respaldo ---

def test_models_no_lista_lmstudio(cliente, auth):
    ids = [m["id"] for m in cliente.get("/v1/models", headers=auth).json()["data"]]
    assert "qwen/qwen3.5-9b" not in ids
    assert "gemma4:12b" in ids and "auto" in ids


def test_auto_sigue_usando_lmstudio_si_cae_ollama(cliente, auth, motores):
    motores.ollama_caido = True
    j = _chat(cliente, auth, "auto", "¿Qué es un PID?").json()
    assert j["coriot"]["motor"] == "lmstudio"


def test_con_ollama_caido_el_respaldo_es_gemma_en_lmstudio(cliente, auth, motores):
    motores.lm_modelos.insert(0, {"type": "llm", "key": "google/gemma-4-12b",
                                  "loaded_instances": [{"id": "google/gemma-4-12b", "config": {"context_length": 16384}}]})
    motores.ollama_caido = True
    for texto in ("¿Qué es un PID?", "hola"):
        j = _chat(cliente, auth, "auto", texto).json()
        assert j["model"] == "google/gemma-4-12b" and j["coriot"]["motor"] == "lmstudio"
    j = _chat(cliente, auth, "auto:analisis", "Compara dos controladores").json()
    assert j["model"] == "qwen/qwen3.5-9b"


def test_lmstudio_sin_memoria_da_503_sin_reintentar(cliente, auth, motores):
    motores.lm_modelos[0]["loaded_instances"] = []
    motores.carga_estado = [500, 200]
    assert _chat(cliente, auth, "qwen/qwen3.5-9b", "hola").status_code == 503
    assert sum(1 for _, r, _ in motores.llamadas if r == "/api/v1/models/load") == 1


def test_vigilante_descarga_antes():
    assert main.LMSTUDIO_IDLE_S == 60


# --- visión solo con gemma ---

def test_vision_sin_gemma_no_usa_qwen(cliente, auth, motores):
    motores.ollama_modelos = ["qwen3.5:9b"]
    cuerpo = {"model": "auto", "messages": [{"role": "user", "content": [
        {"type": "text", "text": "¿Qué es?"}, {"type": "image_url", "image_url": {"url": IMG}}]}]}
    r = cliente.post("/v1/chat/completions", headers=auth, json=cuerpo)
    assert r.status_code == 503


def test_qwen_con_imagen_elegido_a_mano_sigue_funcionando(cliente, auth, motores):
    cuerpo = {"model": "qwen3.5:9b", "messages": [{"role": "user", "content": [
        {"type": "text", "text": "¿Qué es?"}, {"type": "image_url", "image_url": {"url": IMG}}]}]}
    assert cliente.post("/v1/chat/completions", headers=auth, json=cuerpo).status_code == 200


# --- modelo principal en memoria ---

def test_gemma_pide_mantenerse_en_memoria(cliente, auth, motores):
    _chat(cliente, auth, "gemma4:12b", "hola")
    assert motores.llamada("/api/chat")["keep_alive"] == "30m"


def test_gemma_stream_pide_mantenerse_en_memoria(cliente, auth, motores):
    _chat(cliente, auth, "gemma4:12b", "hola", stream=True)
    assert motores.llamada("/api/chat")["keep_alive"] == "30m"


def test_otros_modelos_no_cambian_keep_alive(cliente, auth, motores):
    _chat(cliente, auth, "qwen3.5:9b", "hola")
    assert "keep_alive" not in motores.llamada("/api/chat")


# --- reglas del mensaje de sistema ---

def test_sistema_pide_idioma_y_no_inventar_referencias():
    for texto in (main.SISTEMA, main.SISTEMA_ARCHIVOS):
        assert "inglés" in texto and "Google Scholar" in texto and "no inventes DOI" in texto


# --- aviso de cola ---

class CupoOcupado:
    """Semáforo falso: dice que no hay cupo, pero deja pasar al pedirlo."""

    def __init__(self):
        self.tomados = 0
        self.liberados = 0

    def locked(self):
        return True

    async def acquire(self):
        self.tomados += 1

    def release(self):
        self.liberados += 1


@pytest.fixture
def ocupado(monkeypatch):
    falso = CupoOcupado()
    monkeypatch.setattr(main, "limite", falso)
    return falso


def test_stream_en_cola_avisa_y_luego_responde(cliente, auth, motores, ocupado):
    r = _chat(cliente, auth, "gemma4:12b", "hola", stream=True)
    assert r.status_code == 200
    ev = _eventos(r)
    texto = _texto(ev)
    assert texto.startswith("⏳ _") and "en cola" in texto
    assert texto.endswith("respuesta ollama")
    assert ev[-1] == "[DONE]"
    assert ocupado.tomados == 1 and ocupado.liberados == 1


def test_cola_con_error_del_motor_envia_error_y_libera(cliente, auth, motores, ocupado):
    r = _chat(cliente, auth, "no-existe", "hola", stream=True)
    assert r.status_code == 200
    ev = _eventos(r)
    assert any(isinstance(e, dict) and "no está disponible" in e.get("error", {}).get("message", "") for e in ev)
    assert ev[-1] == "[DONE]"
    assert ocupado.tomados == 1 and ocupado.liberados == 1


def test_sin_stream_no_hay_aviso(cliente, auth, motores, ocupado):
    j = _chat(cliente, auth, "gemma4:12b", "hola").json()
    assert j["choices"][0]["message"]["content"] == "respuesta ollama"


def test_aviso_de_cola_se_quita_del_historial(cliente, auth, motores):
    aviso = main._aviso_cola(2)
    mensajes = [{"role": "user", "content": "hola"},
                {"role": "assistant", "content": aviso + "respuesta anterior"},
                {"role": "user", "content": "otra"}]
    cliente.post("/v1/chat/completions", headers=auth, json={"model": "gemma4:12b", "messages": mensajes})
    enviados = motores.llamada("/api/chat")["messages"]
    assert enviados[2] == {"role": "assistant", "content": "respuesta anterior"}


def test_aviso_solo_se_quita_al_principio():
    m = Mensaje(role="assistant", content="texto\n\n⏳ _no es un aviso_\n\n")
    assert m.content.startswith("texto")
    u = Mensaje(role="user", content=main._aviso_cola(0) + "hola")
    assert u.content.startswith("⏳")
