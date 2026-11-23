#!/usr/bin/env python3
"""Evalúa el modelo coriot-documentos (RAG) con el conjunto de evaluación, a través de la API real.

Mide el tiempo hasta la primera palabra y el total (en streaming), comprueba que la respuesta cite
el documento esperado y que las preguntas sin respuesta no inventen. Guarda todas las respuestas en
un Markdown para revisarlas a mano junto a la respuesta esperada.
Uso: python3 tools/evaluar_rag.py   (pide la clave de la API sin mostrarla)
"""
import csv
import getpass
import json
import statistics
import sys
import time
import urllib.request
from datetime import date
from pathlib import Path

API = "http://127.0.0.1:8000/v1/chat/completions"
DATOS = Path.home() / "coriot_ia/data"
PREGUNTAS = DATOS / "evaluacion/preguntas_piloto.csv"
METADATOS = DATOS / "piloto/metadatos.csv"
SALIDA = DATOS / f"evaluacion/respuestas_rag_{date.today():%Y%m%d}.md"
SIN_EVIDENCIA = "No encontré evidencia suficiente"
LIMITE_PRIMERA_PALABRA_S = 15


def preguntar(clave, pregunta):
    cuerpo = json.dumps({"model": "coriot-documentos", "stream": True,
                         "messages": [{"role": "user", "content": pregunta}]}).encode()
    req = urllib.request.Request(API, cuerpo, {"Content-Type": "application/json",
                                               "Authorization": f"Bearer {clave}"})
    t0, primera, texto = time.perf_counter(), None, []
    with urllib.request.urlopen(req, timeout=300) as r:
        for linea in r:
            linea = linea.decode("utf-8").strip()
            if not linea.startswith("data: ") or linea == "data: [DONE]":
                continue
            d = json.loads(linea[6:])
            if "error" in d:
                raise RuntimeError(d["error"].get("message", "error"))
            for c in d.get("choices", []):
                trozo = c.get("delta", {}).get("content") or ""
                if trozo:
                    primera = primera or time.perf_counter() - t0
                    texto.append(trozo)
    return "".join(texto), primera or 0.0, time.perf_counter() - t0


def main():
    titulos = {f["archivo"]: f["titulo"] for f in csv.DictReader(open(METADATOS, encoding="utf-8"), delimiter=";")}
    preguntas = list(csv.DictReader(open(PREGUNTAS, encoding="utf-8"), delimiter=";"))
    clave = getpass.getpass("Clave de la API: ")
    filas, md = [], [f"# Respuestas del RAG · {date.today()}\n"]
    print(f"{'id':>3} {'tipo':12} {'1.ª pal.':>8} {'total':>6}  resultado")
    for p in preguntas:
        try:
            texto, primera, total = preguntar(clave, p["pregunta"])
        except Exception as e:
            texto, primera, total = f"ERROR: {e}", 0.0, 0.0
        respuesta, _, fuentes = texto.partition("**Fuentes**")
        dice_sin_evidencia = SIN_EVIDENCIA in respuesta
        if p["tipo"] == "sin_respuesta":
            ok = dice_sin_evidencia  # puede citar dónde consta que el dato no existe
            resultado = "ok: no inventa" if ok else "FALLO: respondió algo"
        else:
            esperados = [titulos[a] for a in p["documento"].split(",")]
            faltan = [t for t in esperados if t not in fuentes]
            ok = not dice_sin_evidencia and not faltan and not texto.startswith("ERROR")
            if texto.startswith("ERROR"):
                resultado = "FALLO: " + texto
            elif dice_sin_evidencia:
                resultado = "FALLO: dijo que no hay evidencia"
            elif faltan:
                resultado = f"FALLO: no cita {len(faltan)} documento(s) esperado(s)"
            else:
                resultado = "ok: cita el documento esperado"
        filas.append((p, ok, primera, total))
        print(f"{p['id']:>3} {p['tipo']:12} {primera:7.1f}s {total:5.1f}s  {resultado}")
        md += [f"## {p['id']}. {p['pregunta']}",
               f"*Tipo:* {p['tipo']} · *Esperado:* {p['respuesta_esperada']} "
               f"({p['documento'] or '-'}, p. {p['pagina'] or '-'}) · *Resultado automático:* {resultado} · "
               f"*Tiempos:* {primera:.1f} s / {total:.1f} s\n",
               texto.strip(), "\n*Revisión humana (¿la respuesta es correcta y las citas la respaldan?):* \n"]
    SALIDA.write_text("\n".join(md), encoding="utf-8")

    con_resp = [f for f in filas if f[0]["tipo"] != "sin_respuesta"]
    sin_resp = [f for f in filas if f[0]["tipo"] == "sin_respuesta"]
    primeras = [f[2] for f in filas if f[2]]
    print(f"\nCon respuesta: {sum(f[1] for f in con_resp)}/{len(con_resp)} citan el documento esperado")
    print(f"Sin respuesta: {sum(f[1] for f in sin_resp)}/{len(sin_resp)} no inventan")
    print(f"Primera palabra: mediana {statistics.median(primeras):.1f} s · máx. {max(primeras):.1f} s "
          f"(límite {LIMITE_PRIMERA_PALABRA_S} s) · total mediana {statistics.median(f[3] for f in filas):.1f} s")
    print(f"Respuestas completas para revisar: {SALIDA}")
    sys.exit(0 if all(f[1] for f in filas) else 1)


if __name__ == "__main__":
    main()
