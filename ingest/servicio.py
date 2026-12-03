#!/usr/bin/env python3
"""Servicio de ingesta de Coriot_IA (fase 8.5): procesa la cola de `subidas`, de una en una.

Toma la subida confirmada más antigua (estado en_cola), extrae el texto con Docling (CPU), fragmenta y
calcula los vectores con Ollama, y crea el documento (o la nueva versión), su ingesta y sus fragmentos en
UNA transacción al final: si algo falla antes, no queda nada a medias. Informa del progreso por páginas
en `subidas.progreso`. Al arrancar devuelve a la cola lo que quedó «procesando» (p. ej. tras un corte).
Cada día borra las subidas sin confirmar (o repetidas) de más de 7 días y sus archivos.
Reutiliza las funciones de ingesta.py (limpiar, fragmentar, embed, sha256, obtener_proyecto).
"""
import logging
import os
import shutil
import signal
import time
import urllib.error
from pathlib import Path

import psycopg
from psycopg.rows import dict_row, tuple_row
from psycopg.types.json import Jsonb

import ingesta

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("ingesta")

CONEXION = {"host": os.getenv("PG_HOST", "127.0.0.1"), "port": int(os.getenv("PG_PORT", "5432")),
            "dbname": os.getenv("PG_DB", "coriot_rag"), "user": os.getenv("PG_USER", "rag_app")}
RUTA_CLAVE = Path(os.getenv("RAG_CLAVE", "/run/secrets/postgres_rag_app_password"))
DIR_SUBIDAS = Path(os.getenv("DIR_SUBIDAS", "/home/coriot-ia/coriot_ia/data/subidas"))
DIR_DOCUMENTOS = Path(os.getenv("DIR_DOCUMENTOS", "/home/coriot-ia/coriot_ia/data/documentos"))
PERFIL = os.getenv("PERFIL", "f500")
ESPERA_S = int(os.getenv("ESPERA_S", "5"))
DIAS_SIN_CONFIRMAR = int(os.getenv("DIAS_SIN_CONFIRMAR", "7"))
DIAS_INGESTAS_INACTIVAS = int(os.getenv("DIAS_INGESTAS_INACTIVAS", "30"))
LIMPIEZA_CADA_S = 24 * 3600

parar = False


class ErrorIngesta(Exception):
    """Error con un mensaje pensado para la persona que subió el archivo (se muestra en la página)."""


def conectar():
    return psycopg.connect(**CONEXION, password=RUTA_CLAVE.read_text().strip(), autocommit=True, row_factory=dict_row)


# ---------------------------------------------------------------- extracción con progreso

_conv = None


def convertidor():
    """El mismo Docling que ingesta.py (sin OCR, con tablas y fórmulas); sirve también para Word."""
    global _conv
    if _conv is None:
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import PdfPipelineOptions
        from docling.document_converter import DocumentConverter, PdfFormatOption
        opc = PdfPipelineOptions(do_ocr=False, do_table_structure=True, do_formula_enrichment=True)
        _conv = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opc)})
    return _conv


def contar_paginas(ruta):
    if ruta.suffix != ".pdf":
        return None
    try:
        import pypdfium2
        return len(pypdfium2.PdfDocument(str(ruta)))
    except Exception:
        return None


def extraer(ruta, informar):
    """{página: texto limpio}. Word no tiene páginas: todo el texto va con página None."""
    total = contar_paginas(ruta)
    hechas = 0

    def al_avanzar(evento):
        nonlocal hechas
        if "page_completed" in str(getattr(evento, "kind", "")):
            hechas += 1
            informar({"etapa": "extrayendo", "pagina": hechas, "total": total})

    informar({"etapa": "extrayendo", "pagina": 0, "total": total})
    doc = convertidor().convert(str(ruta), progress_callback=al_avanzar).document
    if doc.pages:
        return {n: ingesta.limpiar(doc.export_to_markdown(page_no=n)) for n in sorted(doc.pages)}, len(doc.pages)
    return {None: ingesta.limpiar(doc.export_to_markdown())}, None


# ---------------------------------------------------------------- cola

def recuperar_interrumpidas(con):
    n = con.execute("UPDATE subidas SET estado = 'en_cola', progreso = NULL, actualizado = now()"
                    " WHERE estado = 'procesando'").rowcount
    if n:
        log.info("devueltas a la cola %s subidas interrumpidas", n)


def tomar_siguiente(con):
    return con.execute(
        "UPDATE subidas SET estado = 'procesando', progreso = %s, actualizado = now()"
        " WHERE id = (SELECT id FROM subidas WHERE estado = 'en_cola' ORDER BY confirmado_en, id"
        " LIMIT 1 FOR UPDATE SKIP LOCKED)"
        " RETURNING id, archivo_original, ruta_temporal, hash_sha256, subido_por, metadatos",
        (Jsonb({"etapa": "empezando"}),)).fetchone()


def procesar(con, con_progreso, s):
    sid = s["id"]
    m = s["metadatos"] or {}

    def informar(p):
        try:
            con_progreso.execute("UPDATE subidas SET progreso = %s, actualizado = now() WHERE id = %s", (Jsonb(p), sid))
        except psycopg.Error as e:  # el progreso es informativo: nunca detiene la ingesta
            log.warning("progreso subida=%s: %s", sid, type(e).__name__)

    ruta = Path(s["ruta_temporal"])
    if not ruta.is_file():
        raise ErrorIngesta("El archivo ya no está en el servidor; súbelo de nuevo")
    huella = ingesta.sha256(ruta)
    if huella != s["hash_sha256"]:
        raise ErrorIngesta("El archivo cambió después de subirlo; súbelo de nuevo")

    t0 = time.time()
    paginas, num_paginas = extraer(ruta, informar)
    if not any(t.strip() for t in paginas.values()):
        raise ErrorIngesta("No se pudo extraer texto (¿es un documento escaneado? El OCR aún no está activado)")
    informar({"etapa": "fragmentando", "total": num_paginas})
    frs = ingesta.fragmentar(paginas, ingesta.PERFILES[PERFIL])
    informar({"etapa": "vectores", "fragmentos": len(frs), "total": num_paginas})
    vecs = ingesta.embed([ingesta.texto_vector(m["titulo"], f["texto"]) for f in frs])

    DIR_DOCUMENTOS.mkdir(parents=True, exist_ok=True)
    destino = DIR_DOCUMENTOS / f"{huella}{ruta.suffix}"
    copiado = not destino.exists()
    if copiado:
        shutil.copy2(ruta, destino)
    try:
        with con.transaction():
            existente = con.execute("SELECT id FROM documentos WHERE hash_sha256 = %s", (huella,)).fetchone()
            if existente:  # el mismo archivo se ingirió mientras esperaba en la cola
                copiado = False
                con.execute("UPDATE subidas SET estado = 'repetido', documento_id = %s, progreso = NULL,"
                            " actualizado = now() WHERE id = %s", (existente["id"], sid))
                log.info("subida=%s repetida (documento %s)", sid, existente["id"])
                return
            with con.cursor(row_factory=tuple_row) as cur:  # obtener_proyecto lee fetchone()[0]
                proyecto_id = ingesta.obtener_proyecto(cur, m.get("proyecto"))
            version, padre = 1, None
            if m.get("version_de"):
                fam = con.execute(
                    "SELECT id, version FROM documentos WHERE COALESCE(documento_padre_id, id) ="
                    " (SELECT COALESCE(documento_padre_id, id) FROM documentos WHERE id = %s)"
                    " ORDER BY version FOR UPDATE", (m["version_de"],)).fetchall()
                if not fam:
                    raise ErrorIngesta("El documento del que esta es una nueva versión ya no existe")
                padre, version = fam[0]["id"], fam[-1]["version"] + 1
                con.execute("UPDATE documentos SET vigente = false WHERE id = ANY(%s)", ([f["id"] for f in fam],))
            doc_id = con.execute(
                "INSERT INTO documentos (titulo, autores, anio, tipo, idioma, ruta_archivo, hash_sha256, paginas,"
                " subido_por, version, vigente, documento_padre_id, proyecto_id, nota_cambios)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, true, %s, %s, %s) RETURNING id",
                (m["titulo"], m.get("autores"), m.get("anio"), m.get("tipo"), m["idioma"], str(destino), huella,
                 num_paginas, s["subido_por"], version, padre, proyecto_id, m.get("nota_cambios"))).fetchone()["id"]
            ing_id = con.execute(
                "INSERT INTO ingestas (documento_id, extractor, modelo_embedding, perfil, estado, fin, num_fragmentos,"
                " activa) VALUES (%s, %s, %s, %s, 'ok', now(), %s, true) RETURNING id",
                (doc_id, ingesta.EXTRACTOR, ingesta.MODELO_REGISTRO, PERFIL, len(frs))).fetchone()["id"]
            with con.cursor() as cur:
                cur.executemany(
                    "INSERT INTO fragmentos (documento_id, ingesta_id, orden, pagina_inicio, pagina_fin, seccion, texto,"
                    " num_tokens, embedding) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::vector)",
                    [(doc_id, ing_id, i, f["pagina_inicio"], f["pagina_fin"], f["seccion"], f["texto"], f["num_tokens"], v)
                     for i, (f, v) in enumerate(zip(frs, vecs))])
            con.execute("UPDATE subidas SET estado = 'listo', documento_id = %s, progreso = NULL, error = NULL,"
                        " actualizado = now() WHERE id = %s", (doc_id, sid))
    except BaseException:
        if copiado:
            destino.unlink(missing_ok=True)
        raise
    ruta.unlink(missing_ok=True)
    log.info("subida=%s lista: documento %s v%s, %s páginas, %s fragmentos, %.1f s",
             sid, doc_id, version, num_paginas or "-", len(frs), time.time() - t0)


def marcar_error(con, sid, mensaje):
    con.execute("UPDATE subidas SET estado = 'error', error = %s, progreso = NULL, actualizado = now() WHERE id = %s",
                (mensaje[:500], sid))


def limpiar_antiguas(con):
    filas = con.execute(
        "DELETE FROM subidas WHERE estado IN ('revision', 'repetido') AND fecha_subida < now() - make_interval(days => %s)"
        " RETURNING ruta_temporal", (DIAS_SIN_CONFIRMAR,)).fetchall()
    for f in filas:
        r = Path(f["ruta_temporal"])
        if r.parent == DIR_SUBIDAS:
            r.unlink(missing_ok=True)
    viejos = [p for p in DIR_SUBIDAS.glob("tmp-*") if time.time() - p.stat().st_mtime > 24 * 3600]
    for p in viejos:  # restos de subidas interrumpidas
        p.unlink(missing_ok=True)
    # Ingestas inactivas (reprocesados): se borran (con sus fragmentos, en cascada) 30 días después de que la
    # ingesta activa que las reemplazó se procesara; las fallidas, 30 días después del fallo. Nunca toca las activas.
    ingestas = con.execute(
        "DELETE FROM ingestas v WHERE NOT v.activa AND ("
        " EXISTS (SELECT 1 FROM ingestas a WHERE a.documento_id = v.documento_id AND a.perfil = v.perfil AND a.activa"
        " AND a.fin < now() - make_interval(days => %s))"
        " OR (v.estado = 'error' AND COALESCE(v.fin, v.inicio) < now() - make_interval(days => %s)))",
        (DIAS_INGESTAS_INACTIVAS, DIAS_INGESTAS_INACTIVAS)).rowcount
    if filas or viejos or ingestas:
        log.info("limpieza: %s subidas sin confirmar, %s temporales y %s ingestas inactivas borradas",
                 len(filas), len(viejos), ingestas)


# ---------------------------------------------------------------- bucle

def detener(*_):
    global parar
    parar = True
    log.info("parada pedida: termino lo que esté procesando")


def main():
    signal.signal(signal.SIGTERM, detener)
    signal.signal(signal.SIGINT, detener)
    log.info("servicio de ingesta: perfil %s, extractor %s, vectores %s", PERFIL, ingesta.EXTRACTOR, ingesta.MODELO)
    con = con_progreso = None
    ultima_limpieza = 0.0
    while not parar:
        try:
            if con is None:
                con, con_progreso = conectar(), conectar()
                recuperar_interrumpidas(con)
            if time.time() - ultima_limpieza > LIMPIEZA_CADA_S:
                limpiar_antiguas(con)
                ultima_limpieza = time.time()
            s = tomar_siguiente(con)
            if s is None:
                time.sleep(ESPERA_S)
                continue
            log.info("subida=%s («%s») en proceso", s["id"], s["archivo_original"])
            try:
                procesar(con, con_progreso, s)
            except ErrorIngesta as e:
                log.warning("subida=%s error: %s", s["id"], e)
                marcar_error(con, s["id"], str(e))
            except psycopg.OperationalError:
                raise  # se pierde la conexión: se reintenta y al reconectar vuelve a la cola
            except (urllib.error.URLError, ConnectionError, TimeoutError) as e:  # Ollama no responde: no es culpa del archivo
                log.warning("subida=%s: Ollama no responde (%s); vuelve a la cola, reintento en 30 s", s["id"], type(e).__name__)
                con.execute("UPDATE subidas SET estado = 'en_cola', progreso = NULL, actualizado = now() WHERE id = %s", (s["id"],))
                time.sleep(30)
            except Exception as e:
                log.exception("subida=%s fallo inesperado", s["id"])
                marcar_error(con, s["id"], f"Error al procesar ({type(e).__name__}); avisa al administrador")
        except psycopg.OperationalError as e:
            log.warning("sin conexión con PostgreSQL (%s); reintento en 10 s", type(e).__name__)
            for c in (con, con_progreso):
                try:
                    c and c.close()
                except Exception:
                    pass
            con = con_progreso = None
            time.sleep(10)
    log.info("servicio de ingesta detenido")


if __name__ == "__main__":
    main()
