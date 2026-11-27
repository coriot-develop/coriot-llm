#!/usr/bin/env python3
"""Mide la búsqueda tal como la usa hoy el chat (semántica, f500, 10 fragmentos, ingestas activas):
- las 24 preguntas con respuesta del piloto: documento correcto en el primer fragmento (doc@1) y página correcta
  entre los 10 (pag@10); en las de comparación basta con uno de sus documentos;
- las 11 conversaciones de seguimiento con la búsqueda con contexto de la v0.7.0 (B2 + última pregunta).
Solo consulta. Uso, desde ~/coriot_ia/ingest:  .venv/bin/python tools/medir_busqueda.py
"""
import csv, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import psycopg
import evaluar_contexto as ec


def acierta(filas, esperados):
    """filas: resultados de la búsqueda; esperados: lista de (título, página)."""
    titulos = {t for t, _ in esperados}
    doc1 = bool(filas) and filas[0][1] in titulos
    pag = any(t == te and (pi or 0) <= pe <= (pf or pi or 0) for _, t, pi, pf, _ in filas for te, pe in esperados)
    return doc1, pag


def main():
    titulos = {f["archivo"]: f["titulo"] for f in csv.DictReader(open(ec.METADATOS, encoding="utf-8"), delimiter=";")}
    preguntas = list(csv.DictReader(open(ec.PREGUNTAS, encoding="utf-8"), delimiter=";"))
    con = psycopg.connect(host="127.0.0.1", port=5432, dbname="coriot_rag", user="rag_app",
                          password=ec.CLAVE.read_text().strip(), autocommit=True)
    cur = con.cursor()
    cur.execute("SET hnsw.iterative_scan = relaxed_order")
    cur.execute("SET hnsw.ef_search = 100")
    modelos = [r[0] for r in cur.execute("SELECT DISTINCT modelo_embedding FROM ingestas WHERE activa AND perfil = 'f500'")]
    print("Vectores activos:", ", ".join(modelos))

    d1 = pg = n = 0
    fallos = []
    for p in preguntas:
        if p["tipo"] == "sin_respuesta":
            continue
        esperados = [(titulos[a], int(g)) for a, g in zip(p["documento"].split(","), p["pagina"].split(","))]
        a, b = acierta(ec.buscar(cur, p["pregunta"]), esperados)
        d1 += a; pg += b; n += 1
        if not (a and b):
            fallos.append(p["id"])
    print(f"Preguntas sueltas:   doc@1 {d1}/{n} · pag@10 {pg}/{n}   (fallan: {', '.join(fallos) or 'ninguna'})")

    preg = {int(p["id"]): p for p in preguntas}
    d1 = pg = 0
    fallos = []
    for k, (pid, seguimiento, archivo, pagina) in enumerate(ec.CASOS, start=1):
        p1 = preg[pid]
        doc1 = p1["documento"].split(",")[0]
        respuesta = f"{p1['respuesta_esperada']} [1]\n\n**Fuentes**\n- [1] {titulos[doc1]}, p. {p1['pagina'].split(',')[0]}"
        mensajes = [{"role": "user", "content": p1["pregunta"]}, {"role": "assistant", "content": respuesta},
                    {"role": "user", "content": seguimiento}]
        nueva = ec.reformular(mensajes, ec.REFORMULAR2)
        filas = ec.unir(ec.buscar(cur, nueva), ec.buscar(cur, seguimiento))
        a, b = acierta(filas, [(titulos[archivo], pagina)])
        d1 += a; pg += b
        if not (a and b):
            fallos.append(str(k))
    print(f"Seguimientos (v0.7): doc@1 {d1}/{len(ec.CASOS)} · pag@10 {pg}/{len(ec.CASOS)}   (fallan: {', '.join(fallos) or 'ninguno'})")
    con.close()


if __name__ == "__main__":
    main()
