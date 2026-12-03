#!/usr/bin/env python3
"""Fase 8.3: ¿propone gemma bien los metadatos a partir de la primera página?

Lee los PDF del piloto, saca el texto de la página 1 con PyMuPDF, pide a gemma un JSON con
formato fijo (structured output de Ollama) y lo compara con metadatos.csv.
No escribe en la base (solo lee los proyectos existentes).
Uso, desde ~/coriot_ia/ingest:  .venv/bin/python tools/proponer_metadatos.py
"""
import csv, json, re, sys, time, unicodedata, urllib.request
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pymupdf
import psycopg
from ingesta import BASE, CLAVE, limpiar

OLLAMA = "http://127.0.0.1:11434/api/chat"
MODELO = "gemma4:12b"
CSV = BASE / "data/piloto/metadatos.csv"
SALIDA = BASE / f"data/evaluacion/metadatos_gemma_{date.today():%Y%m%d}.md"
TIPOS = ["articulo", "ponencia", "tesis", "informe", "libro", "otro"]
CAMPOS = ["titulo", "autores", "anio", "tipo", "idioma", "proyecto"]
MAX_CHARS = 6000

ESQUEMA = {
    "type": "object",
    "properties": {
        "titulo": {"type": "string"},
        "autores": {"type": "array", "items": {"type": "string"}},
        "anio": {"type": "integer"},
        "tipo": {"type": "string", "enum": TIPOS},
        "idioma": {"type": "string", "enum": ["es", "en"]},
        "proyecto": {"type": "string"},
    },
    "required": CAMPOS,
}

INSTRUCCIONES = """Extrae los metadatos bibliográficos de un documento a partir del texto de su primera página. Devuelve solo el JSON pedido.
- titulo: el título completo tal como aparece, en una sola línea.
- autores: el nombre completo de cada autor tal como aparece, sin números de afiliación, asteriscos, símbolos ni correos.
- anio: año de publicación o del evento; 0 si no aparece.
- tipo: articulo (publicado en una revista científica o en sus actas), ponencia (trabajo presentado en un congreso o evento), tesis, informe, libro u otro.
- idioma: es o en, según el idioma principal del texto.
- proyecto: el evento, congreso o proyecto al que pertenece el documento. Si corresponde a uno de los PROYECTOS EXISTENTES, escribe exactamente ese nombre aunque en el texto aparezca de otra forma. Si no se puede saber, cadena vacía.

PROYECTOS EXISTENTES:
{proyectos}"""


def norm(s):
    s = unicodedata.normalize("NFKD", str(s).lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def primera_pagina(pdf):
    with pymupdf.open(pdf) as doc:
        return limpiar(doc[0].get_text())[:MAX_CHARS]


def proponer(texto, proyectos):
    cuerpo = {"model": MODELO, "stream": False, "think": False, "format": ESQUEMA, "keep_alive": "5m",
              "options": {"temperature": 0, "num_ctx": 16384},
              "messages": [{"role": "system", "content": INSTRUCCIONES.format(proyectos=proyectos)},
                           {"role": "user", "content": "TEXTO DE LA PRIMERA PÁGINA:\n\n" + texto}]}
    req = urllib.request.Request(OLLAMA, json.dumps(cuerpo).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.loads(json.load(r)["message"]["content"])


def comparar(esperado, propuesto):
    ok = {c: norm(esperado[c]) == norm(propuesto.get(c, "")) for c in ("titulo", "tipo", "idioma", "proyecto")}
    ok["anio"] = str(propuesto.get("anio")) == esperado["anio"]
    esp = {norm(a) for a in esperado["autores"].split(",") if a.strip()}
    pro = {norm(a) for a in propuesto.get("autores", []) if str(a).strip()}
    ok["autores"] = esp == pro
    return ok, len(esp & pro), len(esp)


def main():
    filas = list(csv.DictReader(open(CSV, encoding="utf-8"), delimiter=";"))
    with psycopg.connect(host="127.0.0.1", port=5432, dbname="coriot_rag", user="rag_app",
                         password=CLAVE.read_text().strip()) as con:
        proyectos = [r[0] for r in con.execute("SELECT nombre FROM proyectos ORDER BY nombre")]
    lista = "\n".join(f"- {p}" for p in proyectos) or "(ninguno)"
    aciertos = {c: 0 for c in CAMPOS}
    md = [f"# Metadatos propuestos por {MODELO} · {date.today()}\n", f"Proyectos existentes: {', '.join(proyectos)}\n"]
    print(f"{'archivo':24} {'tiempo':>6}  " + " ".join(f"{c[:7]:>7}" for c in CAMPOS))
    for f in filas:
        t0 = time.perf_counter()
        try:
            p = proponer(primera_pagina(CSV.parent / f["archivo"]), lista)
            ok, a_ok, a_tot = comparar(f, p)
        except Exception as e:
            print(f"{f['archivo']:24} ERROR: {e}")
            md.append(f"## {f['archivo']}\nERROR: {e}\n")
            continue
        seg = time.perf_counter() - t0
        marcas = []
        for c in CAMPOS:
            aciertos[c] += ok[c]
            marcas.append(f"{a_ok}/{a_tot}" if c == "autores" else ("ok" if ok[c] else "X"))
        print(f"{f['archivo']:24} {seg:5.1f}s  " + " ".join(f"{m:>7}" for m in marcas))
        md.append(f"## {f['archivo']} ({seg:.1f} s)")
        for c in CAMPOS:
            propuesto = ", ".join(p.get(c, [])) if c == "autores" else p.get(c, "")
            md.append(f"- {'ok' if ok[c] else '**X**'} {c}: propuesto «{propuesto}»"
                      + ("" if ok[c] else f" · esperado «{f[c]}»"))
        md.append("")
    SALIDA.write_text("\n".join(md), encoding="utf-8")
    print("\nAciertos por campo: " + ", ".join(f"{c} {aciertos[c]}/{len(filas)}" for c in CAMPOS))
    print(f"Detalle (propuesto frente a esperado): {SALIDA}")


if __name__ == "__main__":
    main()
