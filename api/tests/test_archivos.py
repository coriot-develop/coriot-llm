"""Herramienta crear_archivos: archivos de texto descargables (API v0.9.0; lista de archivos desde la v0.9.2)."""
import json
import os
import re
import time

import pytest

from app import archivos, main

BASE = "http://coriot.prueba:8000"


@pytest.fixture
def activo(monkeypatch, tmp_path):
    monkeypatch.setattr(archivos, "ACTIVO", True)
    monkeypatch.setattr(archivos, "DIR", tmp_path / "archivos")
    monkeypatch.setattr(archivos, "URL_BASE", BASE)
    return tmp_path / "archivos"


def _llamada(nombre="contador.ino", contenido="void setup() {}\nvoid loop() {}\n"):
    return _varios([(nombre, contenido)])


def _varios(archivos_):
    return {"function": {"name": "crear_archivos",
                         "arguments": {"archivos": [{"nombre": n, "contenido": c} for n, c in archivos_]}}}


def _chat(cliente, auth, modelo="gemma4:12b", stream=False):
    cuerpo = {"model": modelo, "messages": [{"role": "user", "content": "dame el .ino"}], "stream": stream}
    return cliente.post("/v1/chat/completions", json=cuerpo, headers=auth)


def _texto_stream(r):
    texto = ""
    for linea in r.text.splitlines():
        if linea.startswith("data: ") and linea != "data: [DONE]":
            d = json.loads(linea[6:])
            for c in d.get("choices", []):
                texto += c["delta"].get("content") or ""
    return texto


def _enlace(texto):
    m = re.search(r"\]\((http[^)]+)\)", texto)
    assert m, texto
    return m.group(1).removeprefix(BASE)


# --- Nombres, contenido y límites ---

@pytest.mark.parametrize("entrada, salida", [
    ("contador.ino", "contador.ino"),
    ("Configuración Sensor.YAML", "Configuracion_Sensor.yaml"),
    ("../../etc/passwd.txt", "passwd.txt"),
    ("C:\\Users\\x\\notas.md", "notas.md"),
    (".py", "archivo.py"),
])
def test_limpia_nombres(entrada, salida):
    assert archivos.limpiar_nombre(entrada) == salida


@pytest.mark.parametrize("nombre", ["virus.exe", "pagina.html", "sin_extension", "", None, "x.docx"])
def test_rechaza_extensiones(nombre):
    with pytest.raises(archivos.ErrorArchivo):
        archivos.limpiar_nombre(nombre)


def test_quita_bloque_markdown():
    assert archivos.quitar_valla("```cpp\nint a;\n```") == "int a;"
    assert archivos.quitar_valla("int a;") == "int a;"


def test_limite_de_tamano(activo):
    with pytest.raises(archivos.ErrorArchivo, match="KB"):
        archivos.guardar("grande.txt", "x" * (archivos.MAX_BYTES + 1))


def test_contenido_vacio(activo):
    with pytest.raises(archivos.ErrorArchivo):
        archivos.guardar("vacio.txt", "   ")


# --- Cuándo se ofrece la herramienta ---

def test_apagado_no_ofrece_herramienta(cliente, auth, motores, monkeypatch):
    monkeypatch.setattr(archivos, "ACTIVO", False)
    assert _chat(cliente, auth).status_code == 200
    cuerpo = motores.llamada("/api/chat")
    assert "tools" not in cuerpo
    assert cuerpo["messages"][0]["content"] == main.SISTEMA


def test_gemma_recibe_herramienta_y_su_sistema(cliente, auth, motores, activo):
    assert _chat(cliente, auth).status_code == 200
    cuerpo = motores.llamada("/api/chat")
    assert cuerpo["tools"] == [archivos.HERRAMIENTA]
    assert "crear_archivos" in cuerpo["messages"][0]["content"]
    assert cuerpo["tools"][0]["function"]["name"] == "crear_archivos"


def test_auto_que_termina_en_gemma_la_recibe(cliente, auth, motores, activo):
    assert _chat(cliente, auth, modelo="auto").status_code == 200
    assert "tools" in motores.llamada("/api/chat")


def test_qwen_no_recibe_herramienta(cliente, auth, motores, activo):
    assert _chat(cliente, auth, modelo="qwen3.5:9b").status_code == 200
    cuerpo = motores.llamada("/api/chat")
    assert "tools" not in cuerpo
    assert cuerpo["messages"][0]["content"] == main.SISTEMA


def test_lmstudio_no_recibe_herramienta(cliente, auth, motores, activo):
    assert _chat(cliente, auth, modelo="qwen/qwen3.5-9b").status_code == 200
    assert "tools" not in motores.llamada("/v1/chat/completions")


def test_coriot_documentos_no_recibe_herramienta(cliente, auth, motores, activo, monkeypatch):
    # Sin base de datos: se simula la recuperación para llegar hasta el motor
    async def recuperar(client, mensajes, descripcion):
        return []
    monkeypatch.setattr(main.rag, "recuperar_conversacion", recuperar)
    monkeypatch.setattr(main.rag, "armar_mensajes",
                        lambda m, f, d, i: [{"role": x.role, "content": x.content} for x in m])
    monkeypatch.setattr(main.rag, "seccion_fuentes", lambda t, f: "")
    assert _chat(cliente, auth, modelo="coriot-documentos").status_code == 200
    assert "tools" not in motores.llamada("/api/chat")


# --- Creación y descarga ---

def test_sin_llamada_la_respuesta_no_cambia(cliente, auth, motores, activo):
    r = _chat(cliente, auth)
    assert r.json()["choices"][0]["message"]["content"] == "respuesta ollama"
    assert not activo.exists() or not any(activo.iterdir())


def test_crea_archivo_y_se_descarga(cliente, auth, motores, activo):
    motores.tool_calls = [_llamada()]
    contenido = _chat(cliente, auth).json()["choices"][0]["message"]["content"]
    assert contenido.startswith("respuesta ollama")
    assert "Archivo listo" in contenido and "48 horas" in contenido
    d = cliente.get(_enlace(contenido))  # sin clave de API
    assert d.status_code == 200
    assert d.text == "void setup() {}\nvoid loop() {}\n"
    assert d.headers["content-type"] == "text/plain; charset=utf-8"
    assert "attachment" in d.headers["content-disposition"]
    assert d.headers["x-content-type-options"] == "nosniff"


def test_crea_archivo_en_streaming(cliente, auth, motores, activo):
    motores.tool_calls = [_llamada(nombre="notas.md", contenido="# Hola")]
    r = _chat(cliente, auth, stream=True)
    texto = _texto_stream(r)
    assert texto.startswith("respuesta ollama")
    assert "Descargar notas.md" in texto
    assert cliente.get(_enlace(texto)).text == "# Hola"


def test_argumentos_como_texto_json(cliente, auth, motores, activo):
    llamada = {"function": {"name": "crear_archivos",
                            "arguments": json.dumps({"archivos": [{"nombre": "a.csv", "contenido": "x,y\n1,2"}]})}}
    motores.tool_calls = [llamada]
    assert "Descargar a.csv" in _chat(cliente, auth).json()["choices"][0]["message"]["content"]


def test_extension_no_permitida_avisa(cliente, auth, motores, activo):
    motores.tool_calls = [_llamada(nombre="informe.docx")]
    contenido = _chat(cliente, auth).json()["choices"][0]["message"]["content"]
    assert "No se pudo crear" in contenido and "Descargar" not in contenido


def test_varios_archivos_en_una_llamada(cliente, auth, motores, activo):
    motores.tool_calls = [_varios([("main.c", "#include \"led.h\""), ("led.h", "void led(void);")])]
    contenido = _chat(cliente, auth).json()["choices"][0]["message"]["content"]
    assert "Archivos listos" in contenido and contenido.count("Descargar") == 2
    enlaces = re.findall(r"\]\((http[^)]+)\)", contenido)
    assert [cliente.get(e.removeprefix(BASE)).text for e in enlaces] == ["#include \"led.h\"", "void led(void);"]


def test_varios_archivos_en_streaming(cliente, auth, motores, activo):
    motores.tool_calls = [_varios([("a.csv", "x,y"), ("README.md", "# Columnas")])]
    texto = _texto_stream(_chat(cliente, auth, stream=True))
    assert "Descargar a.csv" in texto and "Descargar README.md" in texto


def test_un_archivo_malo_no_impide_los_demas(cliente, auth, motores, activo):
    motores.tool_calls = [_varios([("bien.txt", "hola"), ("mal.docx", "x"), ("vacio.md", "  ")])]
    contenido = _chat(cliente, auth).json()["choices"][0]["message"]["content"]
    assert contenido.count("Descargar") == 1 and "Descargar bien.txt" in contenido
    assert "mal.docx" in contenido and "vacio.md" in contenido and "No se pudo crear" in contenido


def test_llamada_sin_lista_avisa(cliente, auth, motores, activo):
    motores.tool_calls = [{"function": {"name": "crear_archivos", "arguments": {"nombre": "a.txt", "contenido": "x"}}},
                          {"function": {"name": "crear_archivos", "arguments": {"archivos": ["no es un archivo"]}}}]
    contenido = _chat(cliente, auth).json()["choices"][0]["message"]["content"]
    assert "Descargar" not in contenido
    assert "no traía la lista" in contenido and "no era un archivo" in contenido


def test_la_herramienta_antigua_ya_no_existe(cliente, auth, motores, activo):
    motores.tool_calls = [{"function": {"name": "crear_archivo", "arguments": {"nombre": "a.txt", "contenido": "x"}}}]
    contenido = _chat(cliente, auth).json()["choices"][0]["message"]["content"]
    assert "Descargar" not in contenido and "desconocida" in contenido


def test_maximo_tres_archivos_en_la_lista(cliente, auth, motores, activo):
    motores.tool_calls = [_varios([(f"a{i}.txt", "x") for i in range(4)])]
    contenido = _chat(cliente, auth).json()["choices"][0]["message"]["content"]
    assert contenido.count("Descargar") == 3
    assert "a3.txt" in contenido and "solo se crean 3" in contenido


def test_maximo_tres_archivos(cliente, auth, motores, activo):
    motores.tool_calls = [_llamada(nombre=f"a{i}.txt") for i in range(4)]
    contenido = _chat(cliente, auth).json()["choices"][0]["message"]["content"]
    assert contenido.count("Descargar") == 3
    assert "a3.txt" in contenido and "solo se crean 3" in contenido


def test_herramienta_desconocida(cliente, auth, motores, activo):
    motores.tool_calls = [{"function": {"name": "dalle", "arguments": {}}}]
    contenido = _chat(cliente, auth).json()["choices"][0]["message"]["content"]
    assert "desconocida" in contenido


@pytest.mark.parametrize("ruta", [
    "/archivos/AAAAAAAAAAAAAAAAAAAAAA/nada.txt",   # código válido que no existe
    "/archivos/corto/nada.txt",                    # código con formato inválido
    "/archivos/AAAAAAAAAAAAAAAAAAAAAA/..%2F..%2Fapi_keys.json",
])
def test_descargas_invalidas(cliente, activo, ruta):
    assert cliente.get(ruta).status_code == 404


def test_descarga_apagado_da_404(cliente, motores, auth, activo, monkeypatch):
    motores.tool_calls = [_llamada()]
    ruta = _enlace(_chat(cliente, auth).json()["choices"][0]["message"]["content"])
    monkeypatch.setattr(archivos, "ACTIVO", False)
    assert cliente.get(ruta).status_code == 404


# --- Caducidad ---

def test_caducado_no_se_descarga_y_se_borra(cliente, motores, auth, activo):
    motores.tool_calls = [_llamada()]
    ruta = _enlace(_chat(cliente, auth).json()["choices"][0]["message"]["content"])
    carpeta = activo / ruta.split("/")[2]
    viejo = time.time() - (archivos.CADUCIDAD_H * 3600 + 60)
    os.utime(carpeta, (viejo, viejo))
    assert cliente.get(ruta).status_code == 404
    assert archivos.limpiar_antiguos() == 1
    assert not carpeta.exists()


def test_limpieza_respeta_lo_reciente_y_lo_ajeno(activo):
    token, _, _ = archivos.guardar("a.txt", "hola")
    (activo / "otra_carpeta").mkdir()
    assert archivos.limpiar_antiguos() == 0
    assert (activo / token).exists() and (activo / "otra_carpeta").exists()
