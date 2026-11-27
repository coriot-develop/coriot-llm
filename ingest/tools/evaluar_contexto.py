#!/usr/bin/env python3
"""Prueba de la búsqueda con contexto (preguntas de seguimiento) sobre el piloto.

Para 11 conversaciones (pregunta completa + respuesta simulada con Fuentes + pregunta de seguimiento) compara
tres formas de buscar la pregunta de seguimiento: como hoy (solo la última pregunta), opción A (juntar las
últimas preguntas) y opción B (gemma reformula la pregunta como una completa). Mide si el primer fragmento es
del documento correcto (doc@1) y si la página correcta está entre los 10 fragmentos (pag@10), igual que la fase 6.
Solo consulta: no cambia la API ni la base.
Uso, desde ~/coriot_ia/ingest:  .venv/bin/python tools/evaluar_contexto.py
"""
import csv, json, statistics, time, urllib.request
from datetime import date
from pathlib import Path

import psycopg

BASE = Path.home() / "coriot_ia"
CLAVE = BASE / "secrets/postgres_rag_app_password.txt"
PREGUNTAS = BASE / "data/evaluacion/preguntas_piloto.csv"
METADATOS = BASE / "data/piloto/metadatos.csv"
SALIDA = BASE / f"data/evaluacion/contexto_{date.today():%Y%m%d}.md"
OLLAMA = "http://127.0.0.1:11434"
EMBEDDINGS = "qwen3-embedding:0.6b"
MODELO = "gemma4:12b"
INSTRUCCION = "Instruct: Given a question, retrieve passages from scientific papers that answer it\nQuery: "
K, PERFIL = 10, "f500"

# (id de la pregunta del turno 1, pregunta de seguimiento, archivo esperado, página esperada)
CASOS = [
    (1, "¿Y cuánto se demora en clasificar una foto?", "IA620.pdf", 3),
    (3, "¿De dónde sacaron los datos para entrenarlo?", "IA616.pdf", 2),
    (5, "¿Cuál modelo funcionó mejor con ese espectro recortado?", "IA613.pdf", 4),
    (7, "¿Qué porcentaje de recepción lograron juntando los dos?", "COM610.pdf", 3),
    (9, "¿Y qué tan débil llegó la señal a 15 metros?", "COM606.pdf", 4),
    (11, "¿Cómo le indica el usuario la cantidad?", "IOT618.pdf", 3),
    (13, "¿Y qué significa la bandera ENPK?", "IOT616.pdf", 3),
    (15, "¿Cuánta memoria ocupa ese modelo en el Arduino?", "engproc-163-00036.pdf", 8),
    (17, "¿Y cuánta energía gasta al día?", "engproc-163-00037.pdf", 9),
    (2, "¿Por qué no sube todas las fotos a Drive?", "IA620.pdf", 2),
    (1, "Ahora sobre el dosificador de agua, ¿qué sensor mide el giro de la bomba?", "IOT618.pdf", 1),
]

REFORMULAR = """Reescribe la ÚLTIMA pregunta del usuario como una pregunta completa e independiente, que se entienda sin leer la conversación.
- Si se refiere a algo mencionado antes (un trabajo, sistema, sensor, modelo o documento), escribe su nombre en la pregunta.
- Si la pregunta ya se entiende sola o cambia de tema, devuélvela casi igual.
- No respondas la pregunta ni añadas datos nuevos.
- Escribe en el mismo idioma de la última pregunta.
Devuelve solo la pregunta reescrita, sin comillas ni explicaciones."""

REFORMULAR2 = """Reescribe la ÚLTIMA pregunta del usuario para que se entienda sola, sin leer la conversación.
- Conserva las palabras de la pregunta del usuario.
- Si se refiere a algo de la conversación, añade SOLO el nombre del trabajo o documento del que se habla (por ejemplo, el título que aparece en Fuentes).
- No añadas datos de las respuestas (cifras, componentes, sensores, modelos) y no la respondas.
- Si la pregunta ya se entiende sola o cambia de tema, devuélvela igual.
- Escribe en el mismo idioma de la última pregunta.
Devuelve solo la pregunta reescrita, sin comillas ni explicaciones."""

SQL = """WITH c AS MATERIALIZED (
  SELECT f.id, d.titulo, f.pagina_inicio, f.pagina_fin, f.embedding <=> %(v)s::vector AS dist
  FROM fragmentos f
  JOIN ingestas i ON i.id = f.ingesta_id AND i.activa AND i.perfil = %(perfil)s
  JOIN documentos d ON d.id = f.documento_id AND d.vigente AND d.nivel_acceso = 'coriot'
  ORDER BY f.embedding <=> %(v)s::vector
  LIMIT %(k)s)
SELECT id, titulo, pagina_inicio, pagina_fin, dist FROM c ORDER BY dist"""


def ollama(ruta, cuerpo):
    req = urllib.request.Request(OLLAMA + ruta, json.dumps(cuerpo).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.load(r)


def vector(texto):
    v = ollama("/api/embed", {"model": EMBEDDINGS, "input": [INSTRUCCION + texto], "keep_alive": "10m"})["embeddings"][0]
    return "[" + ",".join(f"{x:.7f}" for x in v) + "]"


def transcripcion(mensajes):
    """Conversación previa en texto compacto: respuestas recortadas, pero conservando la sección Fuentes."""
    lineas = []
    for m in mensajes[:-1][-6:]:
        if m["role"] == "user":
            lineas.append(f"Usuario: {m['content']}")
        else:
            cuerpo, _, fuentes = m["content"].partition("**Fuentes**")
            texto = cuerpo.strip()[:500]
            if fuentes:
                texto += "\nFuentes: " + " ".join(fuentes.split())
            lineas.append(f"Asistente: {texto}")
    return "\n".join(lineas) + f"\n\nÚLTIMA pregunta del usuario: {mensajes[-1]['content']}"


def reformular(mensajes, instruccion=REFORMULAR):
    r = ollama("/api/chat", {"model": MODELO, "stream": False, "think": False, "keep_alive": "10m",
                             "options": {"temperature": 0, "num_ctx": 16384, "num_predict": 120},
                             "messages": [{"role": "system", "content": instruccion},
                                          {"role": "user", "content": transcripcion(mensajes)}]})
    return " ".join(r["message"]["content"].strip().strip('"«»').split())


def buscar(cur, texto):
    return cur.execute(SQL, {"v": vector(texto), "perfil": PERFIL, "k": K}).fetchall()


def unir(*listas):
    """Une varias búsquedas: cada fragmento con su menor distancia; se quedan los K más cercanos."""
    mejor = {}
    for filas in listas:
        for f in filas:
            if f[0] not in mejor or f[4] < mejor[f[0]][4]:
                mejor[f[0]] = f
    return sorted(mejor.values(), key=lambda f: f[4])[:K]


def evaluar(filas, titulo, pagina):
    doc1 = bool(filas) and filas[0][1] == titulo
    pag = any(t == titulo and (pi or 0) <= pagina <= (pf or pi or 0) for _, t, pi, pf, _ in filas)
    return doc1, pag


def main():
    titulos = {f["archivo"]: f["titulo"] for f in csv.DictReader(open(METADATOS, encoding="utf-8"), delimiter=";")}
    preguntas = {int(f["id"]): f for f in csv.DictReader(open(PREGUNTAS, encoding="utf-8"), delimiter=";")}
    con = psycopg.connect(host="127.0.0.1", port=5432, dbname="coriot_rag", user="rag_app",
                          password=CLAVE.read_text().strip(), autocommit=True)
    cur = con.cursor()
    cur.execute("SET hnsw.iterative_scan = relaxed_order")
    cur.execute("SET hnsw.ef_search = 100")
    reformular([{"role": "user", "content": "hola"}, {"role": "assistant", "content": "hola"},
                {"role": "user", "content": "¿y eso?"}])  # calienta gemma para no contar la carga
    res = {"hoy": [], "A": [], "B": [], "B2": [], "B2+hoy": []}
    tiempos, md = [], [f"# Búsqueda con contexto · {date.today()}\n"]
    print(f"{'#':>2}  {'hoy':^9} {'A':^9} {'B':^9} {'B2':^9} {'B2+hoy':^9}  reformulación (B2)")
    for n, (pid, seguimiento, archivo, pagina) in enumerate(CASOS, start=1):
        p1 = preguntas[pid]
        doc1 = p1["documento"].split(",")[0]
        respuesta = (f"{p1['respuesta_esperada']} [1]\n\n**Fuentes**\n- [1] {titulos[doc1]}, "
                     f"p. {p1['pagina'].split(',')[0]}")
        mensajes = [{"role": "user", "content": p1["pregunta"]}, {"role": "assistant", "content": respuesta},
                    {"role": "user", "content": seguimiento}]
        t0 = time.perf_counter()
        nueva = reformular(mensajes)
        t1 = time.perf_counter()
        nueva2 = reformular(mensajes, REFORMULAR2)
        tiempos.append(time.perf_counter() - t1)
        titulo = titulos[archivo]
        hoy = buscar(cur, seguimiento)
        b2 = buscar(cur, nueva2)
        busquedas = {"hoy": hoy, "A": buscar(cur, f"{p1['pregunta']} {seguimiento}"), "B": buscar(cur, nueva),
                     "B2": b2, "B2+hoy": unir(b2, hoy)}
        fila = []
        for metodo, filas in busquedas.items():
            d1, pg = evaluar(filas, titulo, pagina)
            res[metodo].append((d1, pg))
            fila.append(f"{'✓' if d1 else '✗'}doc {'✓' if pg else '✗'}pág")
        print(f"{n:>2}  " + " ".join(f"{x:9}" for x in fila) + f"  {nueva2}")
        md += [f"## {n}. {seguimiento}", f"- Turno 1: {p1['pregunta']}", f"- Esperado: {archivo}, p. {pagina}",
               f"- B: {nueva}", f"- B2 ({tiempos[-1]:.1f} s): {nueva2}",
               "- " + " · ".join(f"{m} {x}" for m, x in zip(busquedas, fila)) + "\n"]
    con.close()
    total = len(CASOS)
    print()
    for metodo, nombre in (("hoy", "Como hoy (última pregunta)"), ("A", "A: juntar preguntas"), ("B", "B: reformular con gemma"),
                           ("B2", "B2: reformular solo con el tema"), ("B2+hoy", "B2 + última pregunta, unidas")):
        d1 = sum(r[0] for r in res[metodo]); pg = sum(r[1] for r in res[metodo])
        linea = f"{nombre:28} doc@1 {d1}/{total} · pag@10 {pg}/{total}"
        print(linea); md.append(f"- {linea}")
    linea = f"Tiempo de la reformulación B2: mediana {statistics.median(tiempos):.1f} s · máx. {max(tiempos):.1f} s"
    print(linea); md.append(f"- {linea}")
    SALIDA.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"Detalle: {SALIDA}")


if __name__ == "__main__":
    main()
