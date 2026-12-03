#!/usr/bin/env python3
"""Ingesta de documentos al RAG de Coriot_IA (fase 5).

Uso: ingesta.py --metadatos <carpeta>/metadatos.csv [--perfiles f500 f1000] [--subido-por kevin] [--forzar]
El CSV (separador ;) lleva: archivo;titulo;autores;anio;tipo;idioma;proyecto. Los PDF van en la misma carpeta.
"""
import os
os.environ["CUDA_VISIBLE_DEVICES"] = ""  # Docling en CPU: no quita VRAM a gemma
import argparse, csv, hashlib, json, re, shutil, time, unicodedata, urllib.request
from importlib.metadata import version
from pathlib import Path
import psycopg

BASE = Path.home() / "coriot_ia"
ALMACEN = BASE / "data/documentos"
CLAVE = BASE / "secrets/postgres_rag_app_password.txt"
OLLAMA = "http://127.0.0.1:11434/api/embed"
MODELO = "qwen3-embedding:0.6b"
EXTRACTOR = f"docling-{version('docling')}+formulas"
PERFILES = {"f500": 500, "f1000": 1000}  # tokens objetivo por fragmento
SOLAPE = 0.15                             # 15 % de solapamiento entre fragmentos
CHARS_POR_TOKEN = 4                       # estimación; num_tokens es aproximado
MODELO_REGISTRO = MODELO + "+titulo"      # lo que se anota en ingestas: vectores con el título delante

def texto_vector(titulo, texto):
    """Lo que se vectoriza: título del documento + fragmento (el fragmento guardado no lleva el título)."""
    return f"{titulo}\n\n{texto}"

def sha256(ruta):
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for bloque in iter(lambda: f.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()

_conv = None
def extraer(pdf):
    """Devuelve {página: markdown} con Docling (tablas y fórmulas en LaTeX)."""
    global _conv
    if _conv is None:
        from docling.document_converter import DocumentConverter, PdfFormatOption
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import PdfPipelineOptions
        opc = PdfPipelineOptions(do_ocr=False, do_table_structure=True, do_formula_enrichment=True)
        _conv = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opc)})
    doc = _conv.convert(str(pdf)).document
    return {n: doc.export_to_markdown(page_no=n) for n in sorted(doc.pages)}

MARCAS = {"´": "\u0301", "`": "\u0300", "¨": "\u0308", "˜": "\u0303"}
def limpiar(txt):
    """Une las tildes separadas de los PDF hechos con LaTeX ("p´ıxel" -> "píxel") y quita ruido."""
    txt = txt.replace("\u0131", "i")  # i sin punto
    txt = re.sub(r"[´`¨][aeiouAEIOUcnszCNSZ]|˜[nNaoAO]",
                 lambda m: unicodedata.normalize("NFC", m.group(0)[1] + MARCAS[m.group(0)[0]]), txt)
    txt = txt.replace("<!-- image -->", "")
    txt = re.sub(r"[ \t]+", " ", txt)
    return re.sub(r"\n{3,}", "\n\n", txt).strip()

def fragmentar(paginas, tokens):
    """Junta párrafos hasta ~tokens, con solapamiento; conserva páginas y sección."""
    objetivo = tokens * CHARS_POR_TOKEN
    solape = int(objetivo * SOLAPE)
    unidades, seccion = [], None
    for n, txt in paginas.items():
        for parrafo in re.split(r"\n\s*\n", txt):
            p = parrafo.strip()
            if not p:
                continue
            if p.startswith("#"):
                seccion = p.lstrip("#").strip()[:200]
            for i in range(0, len(p), objetivo):  # párrafos muy largos (tablas) se cortan
                unidades.append((n, seccion, p[i:i + objetivo]))
    frs, actual = [], []
    def cerrar():
        texto = "\n\n".join(u[2] for u in actual)
        frs.append({"pagina_inicio": actual[0][0], "pagina_fin": actual[-1][0], "seccion": actual[0][1],
                    "texto": texto, "num_tokens": len(texto) // CHARS_POR_TOKEN})
    for u in unidades:
        if actual and sum(len(x[2]) for x in actual) + len(u[2]) > objetivo:
            cerrar()
            resto, tam = [], 0
            for x in reversed(actual):  # se repiten los últimos párrafos (~15 %)
                if tam + len(x[2]) > solape:
                    break
                resto.insert(0, x)
                tam += len(x[2])
            actual = resto
        actual.append(u)
    if actual:
        cerrar()
    return frs

def embed(textos, lote=16):
    vecs = []
    for i in range(0, len(textos), lote):
        datos = json.dumps({"model": MODELO, "input": textos[i:i + lote], "keep_alive": "10m"}).encode()
        req = urllib.request.Request(OLLAMA, datos, {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=600) as r:
            vecs += json.load(r)["embeddings"]
    return ["[" + ",".join(f"{x:.7f}" for x in v) + "]" for v in vecs]

def obtener_proyecto(cur, nombre):
    """id del proyecto con ese nombre (lo crea si no existe); None si no hay proyecto."""
    nombre = (nombre or "").strip()
    if not nombre:
        return None
    cur.execute("INSERT INTO proyectos (nombre) VALUES (%s) ON CONFLICT (nombre) DO NOTHING", (nombre,))
    cur.execute("SELECT id FROM proyectos WHERE nombre = %s", (nombre,))
    return cur.fetchone()[0]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--metadatos", required=True)
    ap.add_argument("--perfiles", nargs="+", default=["f500"], choices=PERFILES)
    ap.add_argument("--subido-por", default="kevin")
    ap.add_argument("--forzar", action="store_true", help="reprocesa aunque ya haya una ingesta activa")
    args = ap.parse_args()
    carpeta = Path(args.metadatos).parent
    filas = list(csv.DictReader(open(args.metadatos, encoding="utf-8"), delimiter=";"))
    con = psycopg.connect(host="127.0.0.1", port=5432, dbname="coriot_rag",
                          user="rag_app", password=CLAVE.read_text().strip())
    for fila in filas:
        pdf = carpeta / fila["archivo"]
        h = sha256(pdf)
        with con.cursor() as cur:
            cur.execute("SELECT id FROM documentos WHERE hash_sha256 = %s", (h,))
            r = cur.fetchone()
            if r:
                doc_id = r[0]
            else:
                ALMACEN.mkdir(parents=True, exist_ok=True)
                destino = ALMACEN / f"{h}.pdf"
                if not destino.exists():
                    shutil.copy2(pdf, destino)
                cur.execute(
                    "INSERT INTO documentos (titulo, autores, anio, tipo, proyecto_id, idioma, ruta_archivo, hash_sha256, subido_por)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
                    (fila["titulo"], fila["autores"] or None, int(fila["anio"]) if fila["anio"] else None,
                     fila["tipo"] or None, obtener_proyecto(cur, fila.get("proyecto")), fila["idioma"], str(destino), h, args.subido_por))
                doc_id = cur.fetchone()[0]
        con.commit()
        paginas = None
        for perfil in args.perfiles:
            with con.cursor() as cur:
                cur.execute("SELECT 1 FROM ingestas WHERE documento_id = %s AND perfil = %s AND activa", (doc_id, perfil))
                if cur.fetchone() and not args.forzar:
                    print(f"{fila['archivo']:24} {perfil:6} ya ingerido, se omite")
                    continue
                cur.execute("INSERT INTO ingestas (documento_id, extractor, modelo_embedding, perfil)"
                            " VALUES (%s, %s, %s, %s) RETURNING id", (doc_id, EXTRACTOR, MODELO_REGISTRO, perfil))
                ing_id = cur.fetchone()[0]
            con.commit()
            t0 = time.time()
            try:
                if paginas is None:
                    paginas = {n: limpiar(t) for n, t in extraer(pdf).items()}
                    with con.cursor() as cur:
                        cur.execute("UPDATE documentos SET paginas = %s WHERE id = %s", (len(paginas), doc_id))
                    con.commit()
                frs = fragmentar(paginas, PERFILES[perfil])
                vecs = embed([texto_vector(fila["titulo"], f["texto"]) for f in frs])
                with con.cursor() as cur:
                    cur.executemany(
                        "INSERT INTO fragmentos (documento_id, ingesta_id, orden, pagina_inicio, pagina_fin, seccion, texto, num_tokens, embedding)"
                        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::vector)",
                        [(doc_id, ing_id, i, f["pagina_inicio"], f["pagina_fin"], f["seccion"], f["texto"], f["num_tokens"], v)
                         for i, (f, v) in enumerate(zip(frs, vecs))])
                    cur.execute("UPDATE ingestas SET activa = false WHERE documento_id = %s AND perfil = %s AND activa", (doc_id, perfil))
                    cur.execute("UPDATE ingestas SET estado = 'ok', fin = now(), num_fragmentos = %s, activa = true WHERE id = %s",
                                (len(frs), ing_id))
                con.commit()
                print(f"{fila['archivo']:24} {perfil:6} {len(frs):4} fragmentos · {time.time() - t0:5.1f} s")
            except Exception as e:
                con.rollback()
                with con.cursor() as cur:
                    cur.execute("UPDATE ingestas SET estado = 'error', fin = now(), error = %s WHERE id = %s", (str(e)[:2000], ing_id))
                con.commit()
                print(f"{fila['archivo']:24} {perfil:6} ERROR: {e}")
    con.close()

if __name__ == "__main__":
    main()
