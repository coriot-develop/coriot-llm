"""Pruebas de la gestión de documentos (parte 2): listar, corregir, nueva versión, retirar, restaurar y borrar.

Usa el entorno de test_subidas (Open WebUI simulado y base en memoria) con documentos y familias de versiones.
"""
import asyncio
import io

from app import subidas
from tests.test_subidas import PDF, BaseFalsa, entorno, entrar, metadatos, subir  # noqa: F401  (fixture)


def _doc(i, version=1, padre=None, vigente=True, subido_por="kevin@itm.edu.co", titulo="SpectraNode", ruta=None):
    return {"id": i, "familia": padre or i, "documento_padre_id": padre, "titulo": titulo, "autores": "Juan",
            "anio": 2026, "tipo": "articulo", "idioma": "en", "proyecto": "ECSA-13", "version": version,
            "vigente": vigente, "subido_por": subido_por, "fecha_subida": None, "nota_cambios": None, "paginas": 4,
            "ruta_archivo": ruta}


def _instalar(base, docs):
    base.docs = {d["id"]: d for d in docs}

    def familia(doc_id, usuario, admin):
        if doc_id not in base.docs:
            raise subidas.ErrorSubida(404, "no existe")
        raiz = base.docs[doc_id]["documento_padre_id"] or doc_id
        filas = sorted((d for d in base.docs.values() if (d["documento_padre_id"] or d["id"]) == raiz),
                       key=lambda d: d["version"])
        if not admin and all(d["subido_por"] != usuario for d in filas):
            raise subidas.ErrorSubida(403, "ajeno")
        return filas

    async def listar_documentos(usuario):
        filas = sorted(base.docs.values(), key=lambda d: ((d["documento_padre_id"] or d["id"]), d["version"]))
        for d in filas:
            d["familia"] = d["documento_padre_id"] or d["id"]
        familias = {d["familia"] for d in filas if usuario is None or d["subido_por"] == usuario}
        return [dict(d) for d in filas if d["familia"] in familias]

    async def datos_para_version(doc_id, usuario, admin):
        filas = familia(doc_id, usuario, admin)
        actual = next((f for f in filas if f["vigente"]), filas[-1])
        return {"titulo": actual["titulo"], "autores": actual["autores"], "anio": actual["anio"],
                "tipo": actual["tipo"], "idioma": actual["idioma"], "proyecto": actual["proyecto"],
                "version_de": filas[0]["id"], "version_anterior": actual["version"]}

    async def corregir(doc_id, m, usuario, admin):
        familia(doc_id, usuario, admin)
        base.docs[doc_id].update({k: v for k, v in m.items() if k != "nota_cambios"})
        if m["nota_cambios"]:
            base.docs[doc_id]["nota_cambios"] = f"hoy {usuario}: {m['nota_cambios']}"

    async def retirar(doc_id, usuario, admin):
        filas = familia(doc_id, usuario, admin)
        if not any(f["vigente"] for f in filas):
            raise subidas.ErrorSubida(409, "ya retirado")
        for f in filas:
            f["vigente"] = False

    async def restaurar(doc_id, usuario, admin):
        filas = familia(doc_id, usuario, admin)
        if any(f["vigente"] for f in filas):
            raise subidas.ErrorSubida(409, "ya en el chat")
        filas[-1]["vigente"] = True

    async def borrar(doc_id, alcance, usuario, admin):
        filas = familia(doc_id, usuario, admin)
        if alcance == "todas" or len(filas) == 1:
            borradas = filas
        else:
            objetivo = base.docs[doc_id]
            resto = [f for f in filas if f["id"] != doc_id]
            if objetivo["documento_padre_id"] is None:
                resto[0]["documento_padre_id"] = None
                for f in resto[1:]:
                    f["documento_padre_id"] = resto[0]["id"]
            if objetivo["vigente"]:
                resto[-1]["vigente"] = True
            borradas = [objetivo]
        for f in borradas:
            del base.docs[f["id"]]
        return [f["ruta_archivo"] for f in borradas if f["ruta_archivo"]]

    for nombre, funcion in list(locals().items()):
        if nombre not in ("familia", "base", "docs") and callable(funcion):
            setattr(base, nombre, funcion)


def test_listado_agrupa_versiones_y_muestra_la_vigente(cliente, entorno):
    _instalar(entorno["base"], [_doc(1, vigente=False), _doc(2, version=2, padre=1, titulo="SpectraNode v2"),
                                _doc(3, titulo="Ajeno", subido_por="otra@itm.edu.co")])
    entrar(cliente)
    docs = cliente.get("/subir/api/documentos").json()["documentos"]
    assert len(docs) == 1
    assert docs[0]["id"] == 2 and docs[0]["version"] == 2 and docs[0]["estado"] == "en_chat"
    assert [v["version"] for v in docs[0]["versiones"]] == [1, 2]
    assert len(cliente.get("/subir/api/documentos?todos=true").json()["documentos"]) == 2


def test_no_admin_no_ve_todos(cliente, entorno):
    _instalar(entorno["base"], [_doc(3, titulo="Ajeno", subido_por="otra@itm.edu.co")])
    entorno["webui"]["rol"] = "user"
    entrar(cliente)
    assert cliente.get("/subir/api/documentos?todos=true").json()["documentos"] == []


def test_corregir_normaliza_y_guarda_nota(cliente, entorno):
    _instalar(entorno["base"], [_doc(1)])
    entrar(cliente)
    r = cliente.patch("/subir/api/documentos/1", json=metadatos(titulo="Título  corregido", nota_cambios="título"))
    assert r.status_code == 200
    d = entorno["base"].docs[1]
    assert d["titulo"] == "Título corregido" and d["tipo"] == "articulo" and "título" in d["nota_cambios"]


def test_corregir_ajeno_solo_admin(cliente, entorno):
    _instalar(entorno["base"], [_doc(1, subido_por="otra@itm.edu.co")])
    entorno["webui"]["rol"] = "user"
    entrar(cliente)
    assert cliente.patch("/subir/api/documentos/1", json=metadatos()).status_code == 403
    assert cliente.patch("/subir/api/documentos/99", json=metadatos()).status_code == 404


def test_retirar_y_restaurar(cliente, entorno):
    _instalar(entorno["base"], [_doc(1, vigente=False), _doc(2, version=2, padre=1)])
    entrar(cliente)
    assert cliente.post("/subir/api/documentos/2/retirar").status_code == 200
    assert not any(d["vigente"] for d in entorno["base"].docs.values())
    assert cliente.post("/subir/api/documentos/2/retirar").status_code == 409
    assert cliente.post("/subir/api/documentos/2/restaurar").status_code == 200
    assert entorno["base"].docs[2]["vigente"] and not entorno["base"].docs[1]["vigente"]
    assert cliente.post("/subir/api/documentos/1/restaurar").status_code == 409


def test_borrar_version_vigente_vuelve_la_anterior(cliente, entorno, tmp_path, monkeypatch):
    monkeypatch.setattr(subidas, "DIR_DOCUMENTOS", tmp_path)
    archivo = tmp_path / ("b" * 64 + ".pdf")
    archivo.write_bytes(PDF)
    _instalar(entorno["base"], [_doc(1, vigente=False), _doc(2, version=2, padre=1, ruta=str(archivo))])
    entrar(cliente)
    r = cliente.delete("/subir/api/documentos/2?alcance=version")
    assert r.status_code == 200 and r.json()["archivos"] == 1
    assert list(entorno["base"].docs) == [1] and entorno["base"].docs[1]["vigente"]
    assert not archivo.exists()


def test_borrar_la_raiz_deja_la_siguiente_como_raiz(cliente, entorno):
    _instalar(entorno["base"], [_doc(1, vigente=False), _doc(2, version=2, padre=1, vigente=False),
                                _doc(3, version=3, padre=1)])
    entrar(cliente)
    assert cliente.delete("/subir/api/documentos/1?alcance=version").status_code == 200
    docs = entorno["base"].docs
    assert docs[2]["documento_padre_id"] is None and docs[3]["documento_padre_id"] == 2 and docs[3]["vigente"]


def test_borrar_todas_las_versiones(cliente, entorno):
    _instalar(entorno["base"], [_doc(1, vigente=False), _doc(2, version=2, padre=1), _doc(5, titulo="Otro")])
    entrar(cliente)
    assert cliente.delete("/subir/api/documentos/2?alcance=todas").status_code == 200
    assert list(entorno["base"].docs) == [5]


def test_borrar_exige_alcance_y_nunca_borra_fuera_del_almacen(cliente, entorno, tmp_path):
    fuera = tmp_path / "fuera.pdf"
    fuera.write_bytes(PDF)
    _instalar(entorno["base"], [_doc(1, ruta=str(fuera))])
    entrar(cliente)
    assert cliente.delete("/subir/api/documentos/1").status_code == 422
    assert cliente.delete("/subir/api/documentos/1?alcance=todas").status_code == 200
    assert fuera.exists()


def test_nueva_version_copia_los_datos_sin_llamar_a_gemma(cliente, entorno):
    _instalar(entorno["base"], [_doc(1, vigente=False), _doc(2, version=2, padre=1)])
    entrar(cliente)
    r = cliente.post("/subir/api/archivos", data={"version_de": "2"},
                     files={"archivo": ("v3.pdf", io.BytesIO(PDF), "application/pdf")})
    assert r.status_code == 200
    d = r.json()
    assert d["estado"] == "revision" and d["propuesta"]["version_de"] == 1 and d["propuesta"]["version_anterior"] == 2
    assert d["propuesta"]["titulo"] == "SpectraNode"
    assert entorno["lanzadas"] == []
    m = metadatos(nota_cambios="tabla 2 actualizada")
    assert cliente.post("/subir/api/confirmar", json={"items": [{"id": d["id"], "metadatos": m}]}).status_code == 200
    guardado = entorno["base"].subidas[d["id"]]["metadatos"]
    assert guardado["version_de"] == 1 and guardado["nota_cambios"] == "tabla 2 actualizada"


def test_nueva_version_de_documento_ajeno_no_se_permite(cliente, entorno):
    _instalar(entorno["base"], [_doc(1, subido_por="otra@itm.edu.co")])
    entorno["webui"]["rol"] = "user"
    entrar(cliente)
    r = cliente.post("/subir/api/archivos", data={"version_de": "1"},
                     files={"archivo": ("v2.pdf", io.BytesIO(PDF), "application/pdf")})
    assert r.status_code == 403
    assert not any(entorno["carpeta"].iterdir()) if entorno["carpeta"].exists() else True


def test_la_pagina_no_puede_inventar_la_familia_de_una_version(cliente, entorno):
    entrar(cliente)
    i = subir(cliente).json()["id"]
    cuerpo = {"items": [{"id": i, "metadatos": {**metadatos(), "version_de": 1}}]}
    assert cliente.post("/subir/api/confirmar", json=cuerpo).status_code == 200
    assert "version_de" not in entorno["base"].subidas[i]["metadatos"]
