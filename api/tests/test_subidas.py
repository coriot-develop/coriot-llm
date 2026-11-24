"""Pruebas de la página de subida (parte 1): sesiones, subida, propuesta, confirmación y descarte.

Open WebUI y Ollama se simulan con el MockTransport de conftest; la base, con un almacén en memoria.
"""
import asyncio
import datetime as dt
import io
import json

import httpx
import pytest

from app import subidas

PDF = b"%PDF-1.4\n% prueba\n" + b"0" * 100


class BaseFalsa:
    def __init__(self):
        self.subidas = {}
        self.documentos = {"a" * 64: {"id": 7, "titulo": "SpectraNode"}}
        self.proyectos = ["ECSA-13", "Sexto Congreso Virtual de Microcontroladores y sus Aplicaciones"]
        self.tipos_usados = ["articulo", "ponencia", "poster"]
        self.siguiente = 1
        self.propuestas = {}

    async def documento_por_hash(self, h):
        return self.documentos.get(h)

    async def subida_activa_por_hash(self, h):
        return next(({"id": s["id"]} for s in self.subidas.values()
                     if s["hash"] == h and s["estado"] in ("revision", "en_cola", "procesando")), None)

    async def contar_en_revision(self, usuario):
        return sum(1 for s in self.subidas.values() if s["subido_por"] == usuario and s["estado"] == "revision")

    async def crear_subida(self, nombre, ruta, h, usuario, estado, documento_id, propuesta=None):
        i = self.siguiente
        self.siguiente += 1
        self.subidas[i] = {"id": i, "archivo_original": nombre, "ruta_temporal": ruta, "hash": h, "subido_por": usuario,
                           "fecha_subida": dt.datetime(2026, 11, 24, tzinfo=dt.timezone.utc), "estado": estado,
                           "metadatos_propuestos": propuesta, "metadatos": None, "documento_id": documento_id,
                           "error": None}
        return dict(self.subidas[i])

    async def listar_subidas(self, usuario):
        return [dict(s) for s in self.subidas.values() if usuario is None or s["subido_por"] == usuario]

    async def obtener_subida(self, subida_id):
        return self.subidas.get(subida_id)

    async def guardar_propuesta(self, subida_id, propuesta):
        self.subidas[subida_id]["metadatos_propuestos"] = propuesta

    async def sugerencias(self):
        return self.proyectos, subidas.TIPOS_BASE + [t for t in self.tipos_usados if t not in subidas.TIPOS_BASE]

    def _comprobar(self, ids, usuario, admin, estados):
        for i in ids:
            s = self.subidas.get(i)
            if s is None:
                raise subidas.ErrorSubida(404, "no existe")
            if s["subido_por"] != usuario and not admin:
                raise subidas.ErrorSubida(403, "otra persona")
            if s["estado"] not in estados:
                raise subidas.ErrorSubida(409, "estado")

    async def confirmar(self, items, usuario, admin):
        self._comprobar([i for i, _ in items], usuario, admin, {"revision"})
        for i, m in items:
            self.subidas[i].update(estado="en_cola", metadatos=subidas._con_version(m, self.subidas[i]["metadatos_propuestos"]))
        return len(items)

    async def descartar(self, subida_id, usuario, admin):
        self._comprobar([subida_id], usuario, admin, {"revision", "repetido", "error"})
        return self.subidas.pop(subida_id)["ruta_temporal"]


@pytest.fixture
def entorno(monkeypatch, tmp_path, motores):
    clave = tmp_path / "clave.txt"
    clave.write_text("clave-de-prueba-" * 4)
    carpeta = tmp_path / "subidas"
    monkeypatch.setattr(subidas, "RUTA_CLAVE_SESIONES", clave)
    monkeypatch.setattr(subidas, "DIR_SUBIDAS", carpeta)
    falsa = BaseFalsa()
    monkeypatch.setattr(subidas, "base", falsa)
    lanzadas = []
    monkeypatch.setattr(subidas, "lanzar_propuesta", lanzadas.append)
    webui = {"rol": "admin", "codigo": 200, "caido": False, "propuesta": None}
    original = type(motores).__call__

    def llamar(self, request):
        if request.url.port == 3000:
            if webui["caido"]:
                raise httpx.ConnectError("caido", request=request)
            cuerpo = json.loads(request.content)
            if webui["codigo"] != 200:
                return httpx.Response(webui["codigo"], json={"detail": "no"})
            return httpx.Response(200, json={"email": cuerpo["email"].upper(), "name": "Kevin",
                                             "role": webui["rol"], "token": "t"})
        if request.url.path == "/api/chat" and json.loads(request.content).get("format"):
            self.llamadas.append((request.url.port, "/api/chat", json.loads(request.content)))
            if webui["propuesta"] is None:
                return httpx.Response(500, json={"error": "fallo"})
            return httpx.Response(200, json={"message": {"content": json.dumps(webui["propuesta"])}})
        return original(self, request)

    monkeypatch.setattr(type(motores), "__call__", llamar)
    return {"base": falsa, "carpeta": carpeta, "lanzadas": lanzadas, "webui": webui, "motores": motores}


def entrar(cliente, correo="kevin@itm.edu.co"):
    r = cliente.post("/subir/api/login", json={"correo": correo, "contrasena": "secreta"})
    assert r.status_code == 200, r.text
    return r


def subir(cliente, contenido=PDF, nombre="IA620.pdf"):
    return cliente.post("/subir/api/archivos", files={"archivo": (nombre, io.BytesIO(contenido), "application/pdf")})


def metadatos(**cambios):
    m = {"titulo": "Sistema de bajo costo", "autores": "Juan  Dorado", "idioma": "es", "tipo": "Artículo",
         "anio": 2026, "proyecto": "ECSA-13"}
    m.update(cambios)
    return m


# ---------------------------------------------------------------- sesiones

def test_login_correcto_da_cookie_y_no_guarda_contrasena(cliente, entorno):
    r = entrar(cliente)
    assert r.json() == {"correo": "kevin@itm.edu.co", "nombre": "Kevin", "admin": True}
    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie and "samesite=strict" in cookie.lower() and "Path=/subir" in cookie
    assert "secreta" not in cookie


def test_login_incorrecto_da_401(cliente, entorno):
    entorno["webui"]["codigo"] = 400
    r = cliente.post("/subir/api/login", json={"correo": "kevin@itm.edu.co", "contrasena": "mala"})
    assert r.status_code == 401
    assert r.json()["detail"] == "Correo o contraseña incorrectos"


def test_cuenta_pendiente_da_403(cliente, entorno):
    entorno["webui"]["rol"] = "pending"
    r = cliente.post("/subir/api/login", json={"correo": "nuevo@itm.edu.co", "contrasena": "x"})
    assert r.status_code == 403


def test_open_webui_caido_da_503(cliente, entorno):
    entorno["webui"]["caido"] = True
    r = cliente.post("/subir/api/login", json={"correo": "kevin@itm.edu.co", "contrasena": "x"})
    assert r.status_code == 503


def test_sin_sesion_da_401(cliente, entorno):
    assert cliente.get("/subir/api/subidas").status_code == 401
    assert subir(cliente).status_code == 401
    assert cliente.post("/subir/api/confirmar", json={"items": []}).status_code == 401


def test_token_alterado_o_vencido_no_vale(entorno):
    t = subidas.crear_token("a@b.co", "A", "admin")
    assert subidas.leer_token(t)["c"] == "a@b.co"
    datos, firma = t.rsplit(".", 1)
    otro = subidas._b64(json.dumps({"c": "a@b.co", "n": "A", "r": "admin", "exp": 9999999999}).encode())
    assert subidas.leer_token(f"{otro}.{firma}") is None
    assert subidas.leer_token(subidas.crear_token("a@b.co", "A", "user", ahora=0)) is None
    assert subidas.leer_token("basura") is None


def test_logout_borra_la_cookie(cliente, entorno):
    entrar(cliente)
    assert cliente.post("/subir/api/logout").status_code == 200
    assert cliente.get("/subir/api/subidas").status_code == 401


# ---------------------------------------------------------------- subida

def test_subir_pdf_queda_en_revision_con_nombre_interno(cliente, entorno):
    entrar(cliente)
    r = subir(cliente, nombre="../../etc/IA620.pdf")
    assert r.status_code == 200
    d = r.json()
    assert d["estado"] == "revision" and d["archivo"] == "IA620.pdf"
    guardados = list(entorno["carpeta"].iterdir())
    assert len(guardados) == 1 and guardados[0].suffix == ".pdf" and guardados[0].name != "IA620.pdf"
    assert entorno["lanzadas"] == [d["id"]]
    assert "ruta_temporal" not in d


def test_subir_docx(cliente, entorno, tmp_path):
    import docx
    ruta = tmp_path / "informe.docx"
    doc = docx.Document()
    doc.add_paragraph("Informe de prueba")
    doc.save(ruta)
    entrar(cliente)
    r = subir(cliente, ruta.read_bytes(), "informe.docx")
    assert r.status_code == 200 and r.json()["estado"] == "revision"
    assert next(entorno["carpeta"].iterdir()).suffix == ".docx"


def test_rechaza_lo_que_no_es_pdf_ni_word(cliente, entorno):
    entrar(cliente)
    r = subir(cliente, b"MZ\x90\x00 ejecutable", "documento.pdf")
    assert r.status_code == 415
    assert list(entorno["carpeta"].iterdir()) == []
    r = subir(cliente, b"PK\x03\x04 no es un zip de verdad", "x.docx")
    assert r.status_code == 415


def test_rechaza_archivo_grande(cliente, entorno, monkeypatch):
    monkeypatch.setattr(subidas, "MAX_BYTES", 50)
    entrar(cliente)
    assert subir(cliente).status_code == 413
    assert list(entorno["carpeta"].iterdir()) == []


def test_repetido_de_un_documento_existente(cliente, entorno, monkeypatch):
    import hashlib
    entorno["base"].documentos = {hashlib.sha256(PDF).hexdigest(): {"id": 7, "titulo": "SpectraNode"}}
    entrar(cliente)
    d = subir(cliente).json()
    assert d["estado"] == "repetido" and d["documento_id"] == 7 and d["titulo_documento"] == "SpectraNode"
    assert list(entorno["carpeta"].iterdir()) == []
    assert entorno["lanzadas"] == []


def test_repetido_de_una_subida_pendiente(cliente, entorno):
    entrar(cliente)
    assert subir(cliente).json()["estado"] == "revision"
    assert subir(cliente).json()["estado"] == "repetido"


def test_limite_de_documentos_en_revision(cliente, entorno, monkeypatch):
    monkeypatch.setattr(subidas, "MAX_EN_REVISION", 2)
    entrar(cliente)
    assert subir(cliente, PDF + b"1").status_code == 200
    assert subir(cliente, PDF + b"2").status_code == 200
    assert subir(cliente, PDF + b"3").status_code == 409


# ---------------------------------------------------------------- listado

def test_listado_incluye_usuario_sugerencias_y_solo_lo_propio(cliente, entorno):
    asyncio.run(entorno["base"].crear_subida("otro.pdf", "/x", "b" * 64, "otra@itm.edu.co", "revision", None))
    entrar(cliente)
    subir(cliente)
    d = cliente.get("/subir/api/subidas").json()
    assert d["usuario"] == {"correo": "kevin@itm.edu.co", "nombre": "Kevin", "admin": True}
    assert "ECSA-13" in d["sugerencias"]["proyectos"]
    assert d["sugerencias"]["tipos"][:8] == subidas.TIPOS_BASE and "poster" in d["sugerencias"]["tipos"]
    assert [s["archivo"] for s in d["subidas"]] == ["IA620.pdf"]
    todas = cliente.get("/subir/api/subidas?todas=true").json()["subidas"]
    assert len(todas) == 2


def test_no_admin_no_ve_todas(cliente, entorno):
    entorno["webui"]["rol"] = "user"
    asyncio.run(entorno["base"].crear_subida("otro.pdf", "/x", "b" * 64, "otra@itm.edu.co", "revision", None))
    entrar(cliente)
    assert cliente.get("/subir/api/subidas?todas=true").json()["subidas"] == []


def test_listado_reanuda_propuestas_pendientes(cliente, entorno):
    entrar(cliente)
    i = subir(cliente).json()["id"]
    entorno["lanzadas"].clear()
    cliente.get("/subir/api/subidas")
    assert entorno["lanzadas"] == [i]


# ---------------------------------------------------------------- confirmar y descartar

def test_confirmar_normaliza_y_pasa_a_la_cola(cliente, entorno):
    entrar(cliente)
    i = subir(cliente).json()["id"]
    r = cliente.post("/subir/api/confirmar", json={"items": [{"id": i, "metadatos": metadatos(anio="no_aplica")}]})
    assert r.status_code == 200 and r.json() == {"confirmados": 1}
    s = entorno["base"].subidas[i]
    assert s["estado"] == "en_cola"
    assert s["metadatos"] == {"titulo": "Sistema de bajo costo", "autores": "Juan Dorado", "idioma": "es",
                              "tipo": "articulo", "anio": None, "proyecto": "ECSA-13", "nota_cambios": None}


def test_confirmar_exige_anio_y_proyecto_o_no_aplica(cliente, entorno):
    entrar(cliente)
    i = subir(cliente).json()["id"]
    m = metadatos()
    del m["anio"]
    assert cliente.post("/subir/api/confirmar", json={"items": [{"id": i, "metadatos": m}]}).status_code == 422
    m = metadatos(proyecto="   ")
    assert cliente.post("/subir/api/confirmar", json={"items": [{"id": i, "metadatos": m}]}).status_code == 422
    m = metadatos(anio=1800)
    assert cliente.post("/subir/api/confirmar", json={"items": [{"id": i, "metadatos": m}]}).status_code == 422
    m = metadatos(proyecto="no_aplica")
    assert cliente.post("/subir/api/confirmar", json={"items": [{"id": i, "metadatos": m}]}).status_code == 200
    assert entorno["base"].subidas[i]["metadatos"]["proyecto"] is None


def test_confirmar_lote_es_todo_o_nada(cliente, entorno):
    entrar(cliente)
    i = subir(cliente).json()["id"]
    r = cliente.post("/subir/api/confirmar", json={"items": [{"id": i, "metadatos": metadatos()},
                                                             {"id": 999, "metadatos": metadatos()}]})
    assert r.status_code == 404
    assert entorno["base"].subidas[i]["estado"] == "revision"


def test_confirmar_subida_ajena_solo_admin(cliente, entorno):
    ajena = asyncio.run(entorno["base"].crear_subida("otro.pdf", "/x", "b" * 64, "otra@itm.edu.co", "revision", None))
    entorno["webui"]["rol"] = "user"
    entrar(cliente)
    cuerpo = {"items": [{"id": ajena["id"], "metadatos": metadatos()}]}
    assert cliente.post("/subir/api/confirmar", json=cuerpo).status_code == 403
    entorno["webui"]["rol"] = "admin"
    entrar(cliente)
    assert cliente.post("/subir/api/confirmar", json=cuerpo).status_code == 200


def test_no_se_confirma_dos_veces(cliente, entorno):
    entrar(cliente)
    i = subir(cliente).json()["id"]
    cuerpo = {"items": [{"id": i, "metadatos": metadatos()}]}
    assert cliente.post("/subir/api/confirmar", json=cuerpo).status_code == 200
    assert cliente.post("/subir/api/confirmar", json=cuerpo).status_code == 409


def test_descartar_borra_fila_y_archivo(cliente, entorno):
    entrar(cliente)
    i = subir(cliente).json()["id"]
    assert cliente.delete(f"/subir/api/subidas/{i}").status_code == 200
    assert i not in entorno["base"].subidas
    assert list(entorno["carpeta"].iterdir()) == []


def test_no_se_descarta_lo_que_ya_esta_en_cola(cliente, entorno):
    entrar(cliente)
    i = subir(cliente).json()["id"]
    cliente.post("/subir/api/confirmar", json={"items": [{"id": i, "metadatos": metadatos()}]})
    assert cliente.delete(f"/subir/api/subidas/{i}").status_code == 409


# ---------------------------------------------------------------- propuesta de gemma

def _crear_pdf(ruta, texto):
    import pymupdf
    d = pymupdf.open()
    d.new_page().insert_text((72, 72), texto)
    d.save(ruta)


def test_propuesta_normaliza_y_respeta_proyectos_existentes(entorno, tmp_path):
    ruta = tmp_path / "p.pdf"
    _crear_pdf(ruta, "Sistema de bajo costo\nJuan Dorado")
    b = entorno["base"]
    i = asyncio.run(b.crear_subida("p.pdf", str(ruta), "c" * 64, "k@itm.edu.co", "revision", None))["id"]
    entorno["webui"]["propuesta"] = {"titulo": " Sistema  de bajo costo ", "autores": ["Juan Dorado", " "],
                                     "anio": 0, "tipo": "Ponencia", "idioma": "es", "proyecto": "ecsa-13"}
    asyncio.run(subidas._proponer(i))
    assert b.subidas[i]["metadatos_propuestos"] == {"titulo": "Sistema de bajo costo", "autores": "Juan Dorado",
                                                     "idioma": "es", "tipo": "ponencia", "anio": None,
                                                     "proyecto": "ECSA-13"}
    enviado = entorno["motores"].llamada("/api/chat")
    assert enviado["model"] == "gemma4:12b" and enviado["think"] is False and "format" in enviado
    assert "Sistema de bajo costo" in enviado["messages"][1]["content"]


def test_propuesta_fallida_deja_aviso_para_completar_a_mano(entorno, tmp_path):
    ruta = tmp_path / "p.pdf"
    _crear_pdf(ruta, "Texto")
    b = entorno["base"]
    i = asyncio.run(b.crear_subida("p.pdf", str(ruta), "c" * 64, "k@itm.edu.co", "revision", None))["id"]
    asyncio.run(subidas._proponer(i))
    assert "error" in b.subidas[i]["metadatos_propuestos"]


def test_primera_pagina_lee_pdf_y_limpiar_une_tildes(tmp_path):
    ruta = tmp_path / "t.pdf"
    _crear_pdf(ruta, "Sistema de bajo costo")
    assert subidas.primera_pagina(ruta, "pdf") == "Sistema de bajo costo"
    assert subidas.limpiar("Dise˜no y calibraci´on   final") == "Diseño y calibración final"
