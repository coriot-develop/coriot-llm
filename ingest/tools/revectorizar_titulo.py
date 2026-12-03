#!/usr/bin/env python3
"""Mejora 1 del RAG: calcula los vectores de los fragmentos con el título del documento delante.

El texto guardado de cada fragmento NO cambia (las citas y lo que lee gemma siguen igual); solo cambia el vector.
No vuelve a pasar Docling: copia los fragmentos f500 activos de cada documento a una ingesta nueva
(modelo_embedding «qwen3-embedding:0.6b+titulo») y desactiva la anterior, que queda de respaldo.
Cada documento va en una transacción.

Uso, desde ~/coriot_ia/ingest:
  .venv/bin/python tools/revectorizar_titulo.py             aplica la mejora
  .venv/bin/python tools/revectorizar_titulo.py --deshacer  vuelve a las ingestas anteriores
"""
import sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import psycopg
import ingesta

MARCA = "+titulo"
PERFIL = "f500"
CLAVE = Path.home() / "coriot_ia/secrets/postgres_rag_app_password.txt"


def texto_vector(titulo, texto):
    """Lo que se vectoriza: el título del documento y el fragmento (el fragmento guardado no lleva el título)."""
    return f"{titulo}\n\n{texto}"


def aplicar(con):
    docs = con.execute(
        "SELECT d.id, d.titulo, i.id, i.extractor FROM documentos d"
        " JOIN ingestas i ON i.documento_id = d.id AND i.activa AND i.perfil = %s"
        " WHERE i.modelo_embedding NOT LIKE %s ORDER BY d.id", (PERFIL, f"%{MARCA}")).fetchall()
    print(f"{len(docs)} documentos por revectorizar")
    for doc_id, titulo, ing_viejo, extractor in docs:
        t0 = time.time()
        frs = con.execute("SELECT orden, pagina_inicio, pagina_fin, seccion, texto, num_tokens FROM fragmentos"
                          " WHERE ingesta_id = %s ORDER BY orden", (ing_viejo,)).fetchall()
        vecs = ingesta.embed([texto_vector(titulo, f[4]) for f in frs])
        with con.transaction():
            con.execute("UPDATE ingestas SET activa = false WHERE id = %s", (ing_viejo,))
            ing = con.execute(
                "INSERT INTO ingestas (documento_id, extractor, modelo_embedding, perfil, estado, fin, num_fragmentos, activa)"
                " VALUES (%s, %s, %s, %s, 'ok', now(), %s, true) RETURNING id",
                (doc_id, extractor, ingesta.MODELO + MARCA, PERFIL, len(frs))).fetchone()[0]
            with con.cursor() as cur:
                cur.executemany(
                    "INSERT INTO fragmentos (documento_id, ingesta_id, orden, pagina_inicio, pagina_fin, seccion, texto,"
                    " num_tokens, embedding) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::vector)",
                    [(doc_id, ing, *f, v) for f, v in zip(frs, vecs)])
        print(f"  documento {doc_id:>3}: {len(frs):3} fragmentos · ingesta {ing_viejo} → {ing} · {time.time() - t0:.1f} s")


def deshacer(con):
    docs = con.execute(
        "SELECT documento_id, id FROM ingestas WHERE activa AND perfil = %s AND modelo_embedding LIKE %s",
        (PERFIL, f"%{MARCA}")).fetchall()
    for doc_id, ing in docs:
        anterior = con.execute(
            "SELECT id FROM ingestas WHERE documento_id = %s AND perfil = %s AND NOT activa AND estado = 'ok'"
            " AND modelo_embedding NOT LIKE %s ORDER BY id DESC LIMIT 1", (doc_id, PERFIL, f"%{MARCA}")).fetchone()
        if anterior is None:
            print(f"  documento {doc_id}: sin ingesta anterior, se deja igual")
            continue
        with con.transaction():
            con.execute("UPDATE ingestas SET activa = false WHERE id = %s", (ing,))
            con.execute("UPDATE ingestas SET activa = true WHERE id = %s", (anterior[0],))
        print(f"  documento {doc_id:>3}: ingesta {ing} → {anterior[0]}")


def main():
    con = psycopg.connect(host="127.0.0.1", port=5432, dbname="coriot_rag", user="rag_app",
                          password=CLAVE.read_text().strip(), autocommit=True)
    deshacer(con) if "--deshacer" in sys.argv else aplicar(con)
    con.close()


if __name__ == "__main__":
    main()
