#!/usr/bin/env python3
"""Compara modelos de embeddings de Ollama con el conjunto de evaluación piloto (fase 3)."""
import csv, json, sys, time, urllib.request
from pathlib import Path
import pymupdf as fitz
import numpy as np

OLLAMA = "http://127.0.0.1:11434/api/embed"
PILOTO = Path.home() / "coriot_ia/data/piloto"
PREGUNTAS = Path.home() / "coriot_ia/data/evaluacion/preguntas_piloto.csv"
MODELOS = sys.argv[1:] or ["bge-m3", "qwen3-embedding:0.6b", "qwen3-embedding:4b"]
TAM, SOLAPE, K = 1200, 200, 5
INSTRUCCION_QWEN = "Instruct: Given a question, retrieve passages from scientific papers that answer it\nQuery: "

def fragmentar():
    frs = []
    for pdf in sorted(PILOTO.glob("*.pdf")):
        with fitz.open(pdf) as doc:
            for n, pag in enumerate(doc, start=1):
                txt = " ".join(pag.get_text().split())
                for i in range(0, len(txt), TAM - SOLAPE):
                    trozo = txt[i:i + TAM]
                    if len(trozo) > 50:
                        frs.append((pdf.name, n, trozo))
    return frs

def embed(modelo, textos, lote=16):
    vecs = []
    for i in range(0, len(textos), lote):
        datos = json.dumps({"model": modelo, "input": textos[i:i + lote], "keep_alive": "10m"}).encode()
        req = urllib.request.Request(OLLAMA, datos, {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=600) as r:
            vecs += json.load(r)["embeddings"]
    v = np.array(vecs, dtype=np.float32)
    return v / np.linalg.norm(v, axis=1, keepdims=True)

preguntas = list(csv.DictReader(open(PREGUNTAS, encoding="utf-8"), delimiter=";"))
frs = fragmentar()
print(f"{len(frs)} fragmentos de {len({f[0] for f in frs})} documentos; {len(preguntas)} preguntas\n")

for modelo in MODELOS:
    t0 = time.time(); D = embed(modelo, [f[2] for f in frs]); t_docs = time.time() - t0
    qs = [p["pregunta"] for p in preguntas]
    if modelo.startswith("qwen3-embedding"):
        qs = [INSTRUCCION_QWEN + q for q in qs]
    t0 = time.time(); Q = embed(modelo, qs, lote=1); t_q = (time.time() - t0) / len(qs)
    S = Q @ D.T
    res, sin_resp, fallos = {}, [], []
    for p, s in zip(preguntas, S):
        orden = np.argsort(-s)
        if p["tipo"] == "sin_respuesta":
            sin_resp.append(float(s[orden[0]])); continue
        docs = p["documento"].split(",")
        pares = set(zip(docs, (int(x) for x in p["pagina"].split(","))))
        rd = rp = None
        for k, j in enumerate(orden[:20], start=1):
            d, n, _ = frs[j]
            if rd is None and d in docs: rd = k
            if rp is None and (d, n) in pares: rp = k
        res.setdefault(p["tipo"], []).append((rd, rp, float(s[orden[0]])))
        if rd is None or rd > K: fallos.append(p["id"])
    todos = [r for v in res.values() for r in v]
    pct = lambda l, k, i: 100 * sum(1 for r in l if r[i] and r[i] <= k) / len(l)
    print(f"== {modelo} · dim {D.shape[1]} · {1000 * t_docs / len(frs):.0f} ms/fragmento · {1000 * t_q:.0f} ms/pregunta")
    print(f"{'tipo':12} {'n':>3} {'doc@1':>6} {'doc@5':>6} {'pag@5':>6} {'MRR':>5}")
    for tipo, l in sorted(res.items()) + [("TOTAL", todos)]:
        mrr = sum(1 / r[0] for r in l if r[0]) / len(l)
        print(f"{tipo:12} {len(l):>3} {pct(l, 1, 0):6.0f} {pct(l, K, 0):6.0f} {pct(l, K, 1):6.0f} {mrr:5.2f}")
    print(f"similitud máx. media: con respuesta {np.mean([r[2] for r in todos]):.3f} · sin respuesta {np.mean(sin_resp):.3f}")
    print(f"preguntas sin el documento en el top {K}: {', '.join(fallos) or 'ninguna'}\n")
