#!/usr/bin/env python3
"""Repite un escalón de la prueba de carga (bloque G) para comparar configuraciones de paralelismo.

Uso:  python3 carga_paralelo.py --etiqueta p2            (7 usuarios, 12 min: el G3 del 11-12-2026)
      python3 carga_paralelo.py --etiqueta p3 --usuarios 12 --minutos 12 --escalon G4
Con el mismo --escalon, cada usuario hace exactamente la misma secuencia de preguntas que en la evaluación
integral, así que los resultados se pueden comparar. Borra sus claves y archivos al terminar.
"""
import argparse
import json
import os
import urllib.request
from datetime import datetime
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--etiqueta", required=True, help="nombre corto de la configuración, p. ej. p2")
parser.add_argument("--usuarios", type=int, default=7)
parser.add_argument("--minutos", type=float, default=12)
parser.add_argument("--escalon", default="G3", help="nombre del escalón (fija las preguntas de cada usuario)")
args = parser.parse_args()
os.environ.setdefault("EVAL_SALIDA", str(Path.home() / "coriot_ia" / "data" / "evaluacion"
                                         / f"paralelo_{datetime.now():%Y%m%d_%H%M}_{args.etiqueta}"))

import comun as c  # noqa: E402
import bloque_carga as bc  # noqa: E402
import bloques_sistema as bs  # noqa: E402


def ollama_ps():
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/ps", timeout=5) as r:
            return [(m["name"], m.get("size_vram"), m.get("size")) for m in json.load(r).get("models", [])]
    except Exception as e:
        return f"{type(e).__name__}: {e}"


def main():
    bc.ESCALONES = [(args.escalon, args.usuarios, args.minutos)]
    c.log(f"Carga '{args.etiqueta}': escalón {args.escalon}, {args.usuarios} usuarios, {args.minutos} min "
          f"→ {c.carpeta_resultados()}")
    c.log(f"Ollama antes: {ollama_ps()}")
    claves = c.crear_claves([f"u{i:02d}" for i in range(1, args.usuarios + 1)])
    monitor = bc.Monitor()
    monitor.start()
    try:
        res = bc.bloque_g(claves, bs.anotar_enlaces)[0]
    finally:
        monitor.parar.set()
        c.log(f"Ollama después: {ollama_ps()}")
        c.log(f"Claves borradas: {c.borrar_claves()}; archivos borrados: {bs.limpiar_archivos()[0]}")
    p, t = res["primera_s"], res["total_s"]
    c.log(f"RESUMEN {args.etiqueta}: {res['peticiones']} peticiones en {res['duracion_real_s'] / 60:.1f} min "
          f"({res['peticiones'] / (res['duracion_real_s'] / 60):.1f}/min), {res['errores']} errores; primera palabra "
          f"mediana {p.get('mediana')} s, p90 {p.get('p90')} s; total mediana {t.get('mediana')} s; "
          f"{res['sobre_15s']} por encima de 15 s")
    for tipo, r in res["primera_por_tipo"].items():
        c.log(f"   {tipo}: mediana {r.get('mediana')} s, p90 {r.get('p90')} s (n={r.get('n')})")


if __name__ == "__main__":
    main()
