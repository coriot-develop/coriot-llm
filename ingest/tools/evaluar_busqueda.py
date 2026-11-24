#!/usr/bin/env python3
"""Evalúa la búsqueda en PostgreSQL: semántica, por palabras e híbrida (RRF), perfiles f500 y f1000 (fase 6)."""
import csv, hashlib, json, re, time, urllib.request
from pathlib import Path
import psycopg

BASE = Path.home() / "coriot_ia"
CLAVE = BASE / "secrets/postgres_rag_app_password.txt"
PILOTO = BASE / "data/piloto"
PREGUNTAS = BASE / "data/evaluacion/preguntas_piloto.csv"
MODELO = "qwen3-embedding:0.6b"
INSTRUCCION = "Instruct: Given a question, retrieve passages from scientific papers that answer it\nQuery: "
K, CANDIDATOS, RRF_K = 5, 20, 60
VACIAS = set("""de la que el en y a los las del se por un una para con no su al lo como más mas pero sus le ya o
este esta estos estas ese esa eso entre cuando muy sin sobre también hasta hay donde desde todo todos
uno unos otro otra otros otras qué que cuál cual cuáles cuánto cuanto cuánta cuánta cuántos cuantos cómo como
por porqué para usaron usan usa fue fueron es son era tiene tienen hace hacen sirve trabajo trabajos the of and in
to is for on with""".split())

BASE_SQL = """FROM fragmentos f
JOIN ingestas i ON i.id = f.ingesta_id AND i.activa AND i.perfil = %(perfil)s
JOIN documentos d ON d.id = f.documento_id AND d.vigente AND d.nivel_acceso = 'coriot'"""
SQL_SEMANTICA = f"""WITH c AS MATERIALIZED (
  SELECT f.id, f.documento_id, f.pagina_inicio, f.pagina_fin, f.embedding <=> %(v)s::vector AS dist {BASE_SQL}
  ORDER BY f.embedding <=> %(v)s::vector LIMIT %(n)s)
SELECT id, documento_id, pagina_inicio, pagina_fin, 1 - dist FROM c ORDER BY dist"""
SQL_PALABRAS = f"""SELECT f.id, f.documento_id, f.pagina_inicio, f.pagina_fin,
  ts_rank_cd(f.texto_busqueda, to_tsquery('simple', %(q)s)) AS puntaje {BASE_SQL}
WHERE f.texto_busqueda @@ to_tsquery('simple', %(q)s) ORDER BY puntaje DESC LIMIT %(n)s"""

def embed(texto):
    datos = json.dumps({"model": MODELO, "input": [INSTRUCCION + texto], "keep_alive": "10m"}).encode()
    req = urllib.request.Request("http://127.0.0.1:11434/api/embed", datos, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        v = json.load(r)["embeddings"][0]
    return "[" + ",".join(f"{x:.7f}" for x in v) + "]"

def consulta_palabras(pregunta):
    palabras = [w for w in re.findall(r"\w+", pregunta.lower()) if len(w) > 2 and w not in VACIAS]
    return " | ".join(dict.fromkeys(palabras)) or "zzzz"

def rrf(*listas):
    puntos, filas = {}, {}
    for lista in listas:
        for pos, fila in enumerate(lista, start=1):
            puntos[fila[0]] = puntos.get(fila[0], 0) + 1 / (RRF_K + pos)
            filas[fila[0]] = fila
    return [filas[i] for i in sorted(puntos, key=puntos.get, reverse=True)]

con = psycopg.connect(host="127.0.0.1", port=5432, dbname="coriot_rag", user="rag_app",
                      password=CLAVE.read_text().strip(), autocommit=True)
con.execute("SET hnsw.iterative_scan = relaxed_order")
con.execute("SET hnsw.ef_search = 100")
ids = {}
for pdf in PILOTO.glob("*.pdf"):
    h = hashlib.sha256(pdf.read_bytes()).hexdigest()
    ids[pdf.name] = con.execute("SELECT id FROM documentos WHERE hash_sha256 = %s", (h,)).fetchone()[0]

preguntas = list(csv.DictReader(open(PREGUNTAS, encoding="utf-8"), delimiter=";"))
vectores = {p["id"]: embed(p["pregunta"]) for p in preguntas}

print(f"{'perfil':6} {'método':9} {'doc@1':>6} {'doc@5':>6} {'pag@5':>6} {'MRR':>5} {'ms':>5}  fallos doc@5")
for perfil in ("f500", "f1000"):
    for metodo in ("semantica", "palabras", "hibrida"):
        doc1 = doc5 = pag5 = mrr = 0; tiempos, fallos, sin_resp = [], [], []
        con_resp = [p for p in preguntas if p["tipo"] != "sin_respuesta"]
        for p in preguntas:
            par = {"perfil": perfil, "v": vectores[p["id"]], "q": consulta_palabras(p["pregunta"]), "n": CANDIDATOS}
            t0 = time.time()
            sem = con.execute(SQL_SEMANTICA, par).fetchall() if metodo != "palabras" else []
            pal = con.execute(SQL_PALABRAS, par).fetchall() if metodo != "semantica" else []
            top = {"semantica": sem, "palabras": pal, "hibrida": rrf(sem, pal)}[metodo]
            tiempos.append(time.time() - t0)
            if p["tipo"] == "sin_respuesta":
                continue
            docs = [ids[x] for x in p["documento"].split(",")]
            pags = list(zip(docs, (int(x) for x in p["pagina"].split(","))))
            top5 = top[:K]
            doc1 += bool(top5) and top5[0][1] in docs
            doc5 += any(f[1] in docs for f in top5)
            pag5 += any(f[1] == d and f[2] <= n <= f[3] for f in top5 for d, n in pags)
            rango = next((k for k, f in enumerate(top, start=1) if f[1] in docs), None)
            mrr += 1 / rango if rango else 0
            if not any(f[1] in docs for f in top5):
                fallos.append(p["id"])
        n = len(con_resp)
        print(f"{perfil:6} {metodo:9} {100*doc1/n:6.0f} {100*doc5/n:6.0f} {100*pag5/n:6.0f} {mrr/n:5.2f} "
              f"{1000*sum(tiempos)/len(tiempos):5.1f}  {', '.join(fallos) or '-'}")
con.close()
