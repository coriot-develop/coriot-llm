#!/usr/bin/env python3
"""Prueba real de la gestión de documentos (parte 2) contra la API en marcha y PostgreSQL.

Crea en la base un documento TEMPORAL con dos versiones (sin archivos ni fragmentos), y sobre él prueba:
listar, corregir, retirar, restaurar, subir una nueva versión (y descartarla), borrar la versión 1 (la raíz)
y borrar todas. No toca los documentos reales; al final comprueba que no queda nada del temporal.
Uso: ~/coriot_ia/ingest/.venv/bin/python tools/probar_documentos.py
"""
import getpass, json, secrets, sys, tempfile, urllib.error, urllib.request, uuid
from http.cookiejar import CookieJar
from pathlib import Path

import psycopg
import pymupdf

API = "http://127.0.0.1:8000/subir/api"
CLAVE_BD = Path.home() / "coriot_ia/secrets/postgres_rag_app_password.txt"
abridor = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
fallos = 0


def pedir(metodo, ruta, cuerpo=None, tipo="application/json"):
    datos = json.dumps(cuerpo).encode() if (cuerpo is not None and tipo == "application/json") else cuerpo
    req = urllib.request.Request(API + ruta, data=datos, method=metodo, headers={"Content-Type": tipo} if datos else {})
    try:
        with abridor.open(req, timeout=60) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def subir_version(ruta, version_de):
    limite = uuid.uuid4().hex
    cuerpo = (f'--{limite}\r\nContent-Disposition: form-data; name="version_de"\r\n\r\n{version_de}\r\n'
              f'--{limite}\r\nContent-Disposition: form-data; name="archivo"; filename="version3.pdf"\r\n'
              "Content-Type: application/pdf\r\n\r\n").encode() + Path(ruta).read_bytes() + f"\r\n--{limite}--\r\n".encode()
    return pedir("POST", "/archivos", cuerpo, f"multipart/form-data; boundary={limite}")


def paso(texto, ok):
    global fallos
    fallos += not ok
    print(("OK    " if ok else "FALLO ") + texto)
    return ok


def main():
    correo = input("Correo de Open WebUI: ").strip()
    e, yo = pedir("POST", "/login", {"correo": correo, "contrasena": getpass.getpass("Contraseña (no se muestra): ")})
    if not paso(f"login ({e})", e == 200):
        sys.exit(1)
    bd = psycopg.connect(host="127.0.0.1", port=5432, dbname="coriot_rag", user="rag_app",
                         password=CLAVE_BD.read_text().strip(), autocommit=True)
    hashes = [secrets.token_hex(32), secrets.token_hex(32)]
    try:
        a = bd.execute("INSERT INTO documentos (ruta_archivo, titulo, idioma, hash_sha256, subido_por, version, vigente)"
                       " VALUES ('/tmp/coriot_prueba_sin_archivo.pdf', 'PRUEBA temporal v1', 'es', %s, %s, 1, false) RETURNING id",
                       (hashes[0], yo["correo"])).fetchone()[0]
        b = bd.execute("INSERT INTO documentos (ruta_archivo, titulo, idioma, hash_sha256, subido_por, version, vigente,"
                       " documento_padre_id) VALUES ('/tmp/coriot_prueba_sin_archivo_v2.pdf', 'PRUEBA temporal v2', 'es', %s, %s, 2, true, %s) RETURNING id",
                       (hashes[1], yo["correo"], a)).fetchone()[0]
        paso(f"documento temporal creado en la base (v1 = {a}, v2 = {b})", True)

        e, d = pedir("GET", "/documentos?todos=true")
        doc = next((x for x in d.get("documentos", []) if x["id"] == b), None)
        paso(f"listar: muestra la v{doc and doc['version']} «{doc and doc['estado']}» con "
             f"{doc and len(doc['versiones'])} versiones y {len(d.get('documentos', []))} documentos en total",
             e == 200 and doc and doc["version"] == 2 and doc["estado"] == "en_chat" and len(doc["versiones"]) == 2)

        m = {"titulo": "PRUEBA  corregida", "autores": "", "idioma": "es", "tipo": "Otro", "anio": "no_aplica",
             "proyecto": "no_aplica", "nota_cambios": "prueba de corrección"}
        e, _ = pedir("PATCH", f"/documentos/{b}", m)
        fila = bd.execute("SELECT titulo, tipo, anio, proyecto_id, nota_cambios FROM documentos WHERE id = %s", (b,)).fetchone()
        paso(f"corregir ({e}): {fila}", e == 200 and fila[0] == "PRUEBA corregida" and fila[1] == "otro"
             and "prueba de corrección" in (fila[4] or ""))

        e, _ = pedir("POST", f"/documentos/{b}/retirar")
        vig = bd.execute("SELECT count(*) FROM documentos WHERE id IN (%s, %s) AND vigente", (a, b)).fetchone()[0]
        paso(f"retirar ({e}): versiones vigentes = {vig}", e == 200 and vig == 0)
        e, _ = pedir("POST", f"/documentos/{b}/restaurar")
        vig = bd.execute("SELECT vigente FROM documentos WHERE id = %s", (b,)).fetchone()[0]
        paso(f"restaurar ({e}): la v2 vuelve a estar vigente = {vig}", e == 200 and vig)

        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "v3.pdf"
            pdf = pymupdf.open()
            pdf.new_page().insert_text((72, 72), f"Version de prueba {uuid.uuid4().hex}", fontsize=12)
            pdf.save(ruta)
            e, s = subir_version(ruta, b)
        prop = s.get("propuesta") or {}
        paso(f"nueva versión ({e}): {s.get('estado')}, familia {prop.get('version_de')}, "
             f"copia el título «{prop.get('titulo')}»",
             e == 200 and s.get("estado") == "revision" and prop.get("version_de") == a and prop.get("titulo") == "PRUEBA corregida")
        if s.get("id"):
            paso(f"descartar esa subida ({pedir('DELETE', f'/subidas/{s['id']}')[0]})", True)

        e, _ = pedir("DELETE", f"/documentos/{a}?alcance=version")
        fila = bd.execute("SELECT documento_padre_id, vigente FROM documentos WHERE id = %s", (b,)).fetchone()
        quedan = bd.execute("SELECT count(*) FROM documentos WHERE id = %s", (a,)).fetchone()[0]
        paso(f"borrar la v1 (raíz) ({e}): la v2 queda como raíz (padre {fila and fila[0]}) y vigente ({fila and fila[1]})",
             e == 200 and quedan == 0 and fila == (None, True))

        e, _ = pedir("DELETE", f"/documentos/{b}?alcance=todas")
        quedan = bd.execute("SELECT count(*) FROM documentos WHERE hash_sha256 = ANY(%s)", (hashes,)).fetchone()[0]
        paso(f"borrar todas ({e}): quedan {quedan} filas del temporal", e == 200 and quedan == 0)
    finally:
        restos = bd.execute("DELETE FROM documentos WHERE hash_sha256 = ANY(%s) AND documento_padre_id IS NOT NULL",
                            (hashes,)).rowcount
        restos += bd.execute("DELETE FROM documentos WHERE hash_sha256 = ANY(%s)", (hashes,)).rowcount
        bd.close()
        pedir("POST", "/logout")
        paso(f"limpieza final: {restos} filas sobrantes borradas", restos == 0)
    print(f"\n{'Todo correcto' if not fallos else f'{fallos} fallo(s)'}")


if __name__ == "__main__":
    main()
