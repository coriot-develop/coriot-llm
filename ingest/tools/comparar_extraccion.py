#!/usr/bin/env python3
"""Compara extractores de PDF (PyMuPDF, pymupdf4llm, Docling) con el conjunto de evaluación (fase 4)."""
import os
os.environ["CUDA_VISIBLE_DEVICES"] = ""  # Docling en CPU: no quitar VRAM a gemma
import csv, json, time, urllib.request
from pathlib import Path
import numpy as np
import pymupdf, pymupdf4llm

BASE = Path.home() / "coriot_ia/data"
PILOTO, EVAL = BASE / "piloto", BASE / "evaluacion"
SALIDA = EVAL / "extraccion"
MODELO = "qwen3-embedding:0.6b"
INSTRUCCION = "Instruct: Given a question, retrieve passages from scientific papers that answer it\nQuery: "
TAM, SOLAPE, K = 1200, 200, 5
MUESTRAS = [("IA620.pdf", 2), ("engproc-163-00037.pdf", 9), ("IA613.pdf", 3)]

def ext_pymupdf(pdf):
    with pymupdf.open(pdf) as d:
        return {n: p.get_text() for n, p in enumerate(d, start=1)}

def ext_pymupdf4llm(pdf):
    trozos = pymupdf4llm.to_markdown(str(pdf), page_chunks=True)
    return {i: t["text"] for i, t in enumerate(trozos, start=1)}

_conv = None
def ext_docling(pdf):
    global _conv
    if _conv is None:
        from docling.document_converter import DocumentConverter, PdfFormatOption
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import PdfPipelineOptions
        opc = PdfPipelineOptions(do_ocr=False, do_table_structure=True)
        _conv = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opc)})
    doc = _conv.convert(str(pdf)).document
    return {n: doc.export_to_markdown(page_no=n) for n in sorted(doc.pages)}

def embed(textos, lote=16):
    vecs = []
    for i in range(0, len(textos), lote):
        datos = json.dumps({"model": MODELO, "input": textos[i:i + lote], "keep_alive": "10m"}).encode()
        req = urllib.request.Request("http://127.0.0.1:11434/api/embed", datos, {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=600) as r:
            vecs += json.load(r)["embeddings"]
    v = np.array(vecs, dtype=np.float32)
    return v / np.linalg.norm(v, axis=1, keepdims=True)

preguntas = [p for p in csv.DictReader(open(EVAL / "preguntas_piloto.csv", encoding="utf-8"), delimiter=";") if p["tipo"] != "sin_respuesta"]
Q = embed([INSTRUCCION + p["pregunta"] for p in preguntas], lote=1)
(SALIDA / "muestras").mkdir(parents=True, exist_ok=True)

for nombre, extraer in [("pymupdf", ext_pymupdf), ("pymupdf4llm", ext_pymupdf4llm), ("docling", ext_docling)]:
    (SALIDA / nombre).mkdir(exist_ok=True)
    frs, paginas, t0 = [], 0, time.time()
    for pdf in sorted(PILOTO.glob("*.pdf")):
        pags = extraer(pdf)
        paginas += len(pags)
        with open(SALIDA / nombre / (pdf.stem + ".txt"), "w", encoding="utf-8") as f:
            for n, txt in pags.items():
                f.write(f"\n===== página {n} =====\n{txt}\n")
        for n, txt in pags.items():
            plano = " ".join(txt.split())
            for i in range(0, len(plano), TAM - SOLAPE):
                if len(plano[i:i + TAM]) > 50:
                    frs.append((pdf.name, n, plano[i:i + TAM]))
        for doc_m, pag_m in MUESTRAS:
            if doc_m == pdf.name:
                (SALIDA / "muestras" / f"{pdf.stem}_p{pag_m}__{nombre}.txt").write_text(pags.get(pag_m, ""), encoding="utf-8")
    t_pag = (time.time() - t0) / paginas
    S = Q @ embed([f[2] for f in frs]).T
    doc1 = doc5 = pag5 = 0
    for p, s in zip(preguntas, S):
        docs = p["documento"].split(",")
        pares = set(zip(docs, (int(x) for x in p["pagina"].split(","))))
        top = [frs[j] for j in np.argsort(-s)[:K]]
        doc1 += top[0][0] in docs
        doc5 += any(d in docs for d, _, _ in top)
        pag5 += any((d, n) in pares for d, n, _ in top)
    n = len(preguntas)
    print(f"{nombre:12} {paginas} págs · {1000 * t_pag:6.0f} ms/pág · {len(frs)} frag · "
          f"doc@1 {100 * doc1 / n:3.0f} % · doc@5 {100 * doc5 / n:3.0f} % · pag@5 {100 * pag5 / n:3.0f} %")
