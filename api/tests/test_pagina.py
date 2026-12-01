"""Pruebas de la página de subida (parte 3): se sirve sin sesión, con cabeceras de seguridad y sin recursos externos."""
import re


def test_la_pagina_se_sirve_con_cabeceras_de_seguridad(cliente):
    for ruta in ("/subir", "/subir/"):
        r = cliente.get(ruta)
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
        assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
        assert r.headers["x-content-type-options"] == "nosniff"
        assert "Subir documentos" in r.text and 'lang="es"' in r.text


def test_la_pagina_no_carga_nada_de_fuera_ni_usa_innerHTML(cliente):
    html = cliente.get("/subir").text
    assert not re.search(r'(src|href)="https?://', html)
    assert "innerHTML" not in html and "eval(" not in html


def test_la_pagina_no_aparece_en_la_documentacion(cliente):
    rutas = cliente.get("/openapi.json").json()["paths"]
    assert "/subir" not in rutas and "/subir/" not in rutas


def test_la_mascota_se_sirve_como_png(cliente):
    r = cliente.get("/subir/mascota.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert r.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert 'src="/subir/mascota.png"' in cliente.get("/subir").text


# ---- mascota por tema (TEMA en el Compose) ----
from app import subidas as _subidas


def test_la_mascota_por_defecto_es_la_estandar(cliente, monkeypatch):
    monkeypatch.delenv("TEMA", raising=False)
    r = cliente.get("/subir/mascota.png")
    assert r.content == (_subidas.MASCOTAS / "estandar.png").read_bytes()
    assert r.headers["cache-control"] == "no-cache"


def test_la_mascota_sigue_el_tema(cliente, monkeypatch):
    for tema in ("navidad", "halloween"):
        monkeypatch.setenv("TEMA", tema)
        assert cliente.get("/subir/mascota.png").content == (_subidas.MASCOTAS / f"{tema}.png").read_bytes()


def test_un_tema_desconocido_o_raro_usa_la_estandar(cliente, monkeypatch):
    estandar = (_subidas.MASCOTAS / "estandar.png").read_bytes()
    for tema in ("no-existe", "../secrets/x", "navidad/../../x", ""):
        monkeypatch.setenv("TEMA", tema)
        r = cliente.get("/subir/mascota.png")
        assert r.status_code == 200 and r.content == estandar
