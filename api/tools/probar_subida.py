#!/usr/bin/env python3
"""Prueba real de la subida (v0.6.0) contra la API en marcha y PostgreSQL.

Entra con tu cuenta (la contraseña no se muestra ni se guarda), sube un PDF del piloto (debe salir «repetido»)
y lo descarta; sube un PDF de prueba nuevo, espera la propuesta de gemma, lo confirma, comprueba que queda
en cola y al final lo borra (fila y archivo). Uso: ~/coriot_ia/ingest/.venv/bin/python tools/probar_subida.py
"""
import getpass, json, sys, tempfile, time, urllib.error, urllib.request, uuid
from http.cookiejar import CookieJar
from pathlib import Path

import psycopg
import pymupdf

API = "http://127.0.0.1:8000/subir/api"
PILOTO = Path.home() / "coriot_ia/data/piloto/IA620.pdf"
CLAVE_BD = Path.home() / "coriot_ia/secrets/postgres_rag_app_password.txt"
abridor = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))


def pedir(metodo, ruta, cuerpo=None, tipo="application/json"):
    datos = json.dumps(cuerpo).encode() if (cuerpo is not None and tipo == "application/json") else cuerpo
    req = urllib.request.Request(API + ruta, data=datos, method=metodo, headers={"Content-Type": tipo} if datos else {})
    try:
        with abridor.open(req, timeout=60) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def subir(ruta, nombre):
    limite = uuid.uuid4().hex
    cuerpo = (f'--{limite}\r\nContent-Disposition: form-data; name="archivo"; filename="{nombre}"\r\n'
              "Content-Type: application/pdf\r\n\r\n").encode() + Path(ruta).read_bytes() + f"\r\n--{limite}--\r\n".encode()
    return pedir("POST", "/archivos", cuerpo, f"multipart/form-data; boundary={limite}")


def paso(texto, ok):
    print(("OK    " if ok else "FALLO ") + texto)
    return ok


def main():
    correo = input("Correo de Open WebUI: ").strip()
    e, d = pedir("POST", "/login", {"correo": correo, "contrasena": getpass.getpass("Contraseña (no se muestra): ")})
    if not paso(f"login ({e}) admin={d.get('admin')}", e == 200):
        sys.exit(1)

    e, d = subir(PILOTO, "IA620.pdf")
    paso(f"PDF del piloto -> {d.get('estado')} (documento {d.get('documento_id')}: {str(d.get('titulo_documento'))[:45]}…)",
         e == 200 and d.get("estado") == "repetido")
    if d.get("id"):
        paso(f"descartar el repetido ({pedir('DELETE', f'/subidas/{d['id']}')[0]})", True)

    with tempfile.TemporaryDirectory() as tmp:
        ruta = Path(tmp) / "prueba.pdf"
        doc = pymupdf.open()
        doc.new_page().insert_text((72, 72), "Prueba de subida del laboratorio Coriot\nAna Prueba, Luis Ensayo\n"
                                             "Institucion Universitaria ITM, Medellin, Colombia", fontsize=12)
        doc.save(ruta)
        e, d = subir(ruta, "prueba_subida.pdf")
    nuevo = d.get("id")
    if not paso(f"PDF nuevo -> {d.get('estado')} (subida {nuevo})", e == 200 and d.get("estado") == "revision"):
        sys.exit(1)

    propuesta, t0 = None, time.time()
    while time.time() - t0 < 120:
        e, lista = pedir("GET", "/subidas")
        s = next((x for x in lista.get("subidas", []) if x["id"] == nuevo), None)
        if s and s["propuesta"]:
            propuesta = s["propuesta"]
            break
        time.sleep(2)
    paso(f"propuesta de gemma en {time.time() - t0:.0f} s: {json.dumps(propuesta, ensure_ascii=False)}",
         bool(propuesta) and "error" not in propuesta)
    paso(f"sugerencias: {lista['sugerencias']['proyectos']} · {len(lista['sugerencias']['tipos'])} tipos", e == 200)

    m = {"titulo": (propuesta or {}).get("titulo") or "Prueba de subida", "autores": (propuesta or {}).get("autores") or "",
         "idioma": "es", "tipo": "otro", "anio": "no_aplica", "proyecto": "no_aplica"}
    e, d = pedir("POST", "/confirmar", {"items": [{"id": nuevo, "metadatos": m}]})
    paso(f"confirmar ({e}) {d}", e == 200)
    s = next((x for x in pedir("GET", "/subidas")[1]["subidas"] if x["id"] == nuevo), {})
    paso(f"queda en estado «{s.get('estado')}»", s.get("estado") == "en_cola")
    pedir("POST", "/logout")

    with psycopg.connect(host="127.0.0.1", port=5432, dbname="coriot_rag", user="rag_app",
                         password=CLAVE_BD.read_text().strip()) as con:
        fila = con.execute("DELETE FROM subidas WHERE id = %s RETURNING ruta_temporal", (nuevo,)).fetchone()
    if fila:
        Path(fila[0]).unlink(missing_ok=True)
    paso("limpieza: subida de prueba borrada (fila y archivo)", bool(fila))


if __name__ == "__main__":
    main()
