#!/usr/bin/env python3
"""Evaluación integral de Coriot IA: ejecuta los bloques A, R, B, C, D, E, F y G sin intervención.

Uso normal (lo lanza lanzar.sh en segundo plano):  python3 ejecutar.py
Solo algunos bloques:                               python3 ejecutar.py --bloques D,E,F
Al terminar (aunque algo falle) borra las claves temporales y los archivos creados por la prueba.
La prueba de fallo (bloque H) va aparte: h_fallo.py, porque necesita sudo.
"""
import argparse
import json
import signal
import subprocess
import sys
import time
import traceback
from datetime import datetime

import comun as c
import bloques_calidad as bq
import bloques_sistema as bs
import bloque_carga as bc

BLOQUES = {
    "A": ("Calidad de texto", lambda k: bq.bloque_a(k)),
    "R": ("Referencias científicas", lambda k: bq.bloque_r(k)),
    "B": ("RAG", lambda k: bq.bloque_b(k)),
    "C": ("Imágenes", lambda k: bq.bloque_c(k)),
    "D": ("Enrutador", lambda k: bs.bloque_d(k)),
    "E": ("Herramienta de archivos", lambda k: bs.bloque_e(k)),
    "F": ("Robustez", lambda k: bs.bloque_f(k)),
    "G": ("Carga", lambda k: bc.bloque_g(k, bs.anotar_enlaces)),
}


def _salir(signum, _frame):
    raise SystemExit(f"señal {signum}")


def comprobar_requisitos():
    faltan = []
    for ruta in (c.RUTA_CLAVES, c.DATOS / "piloto" / "metadatos.csv", c.DATOS / "evaluacion" / "preguntas_piloto.csv",
                 c.IMAGENES / "preguntas_imagenes.csv"):
        if not ruta.exists():
            faltan.append(str(ruta))
    for img in ("img1_conexiones", "img2_foto", "img3_grafica", "img5_tabla", "img6_flujo"):
        try:
            c.imagen(img)
        except FileNotFoundError as e:
            faltan.append(str(e))
    return faltan


def info_sistema():
    def cmd(*a):
        try:
            return subprocess.run(a, capture_output=True, text=True, timeout=20).stdout.strip()
        except Exception as e:
            return f"({type(e).__name__})"
    estado, cuerpo, _ = c.get("/openapi.json")
    version = json.loads(cuerpo)["info"]["version"] if estado == 200 else None
    return {"fecha": datetime.now().isoformat(timespec="seconds"), "api_version": version, "health": c.salud(),
            "git": cmd("git", "-C", str(c.CORIOT), "log", "-1", "--oneline"),
            "gpu": cmd("nvidia-smi", "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader"),
            "ollama": cmd("ollama", "list"), "ollama_ps": cmd("ollama", "ps")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bloques", default="A,R,B,C,D,E,F,G")
    a = ap.parse_args()
    elegidos = [b.strip().upper() for b in a.bloques.split(",") if b.strip()]
    signal.signal(signal.SIGTERM, _salir)

    carpeta = c.carpeta_resultados()
    c.log(f"Evaluación integral de Coriot IA · bloques {','.join(elegidos)} · resultados en {carpeta}")
    faltan = comprobar_requisitos()
    if faltan:
        c.log("No se puede empezar, falta:", *faltan)
        sys.exit(1)
    info = info_sistema()
    c.guardar_json("sistema_inicio.json", info)
    c.log(f"API {info['api_version']} · health {info['health']}")
    if info["health"].get("api") != "ok":
        c.log("La API no responde: se cancela la evaluación.")
        sys.exit(1)

    borradas = c.borrar_claves()
    if borradas:
        c.log(f"Se borraron {borradas} claves temporales de una ejecución anterior")
    claves = c.crear_claves(["calidad"] + [f"u{i:02d}" for i in range(1, 13)])
    claves = {k: v for k, v in claves.items()}
    c.log(f"Creadas {len(claves)} claves temporales (usuarios eval_*)")

    monitor = bc.Monitor()
    monitor.start()
    estado_bloques = {}
    t_total = time.time()
    try:
        for b in elegidos:
            nombre, funcion = BLOQUES[b]
            c.log(f"=== Bloque {b}: {nombre} ===")
            c.marca(b, "inicio")
            t0 = time.time()
            try:
                funcion(claves)
                estado_bloques[b] = {"estado": "completo", "minutos": round((time.time() - t0) / 60, 1)}
            except (KeyboardInterrupt, SystemExit):
                estado_bloques[b] = {"estado": "interrumpido", "minutos": round((time.time() - t0) / 60, 1)}
                raise
            except Exception:
                estado_bloques[b] = {"estado": "error", "minutos": round((time.time() - t0) / 60, 1),
                                     "traza": traceback.format_exc()[-2000:]}
                c.log(f"ERROR en el bloque {b} (se sigue con el siguiente):\n{traceback.format_exc()}")
            c.marca(b, "fin")
            c.log(f"Bloque {b}: {estado_bloques[b]['estado']} en {estado_bloques[b]['minutos']} min")
    finally:
        monitor.parar.set()
        monitor.join(timeout=5)
        n = c.borrar_claves()
        archivos, errores = bs.limpiar_archivos()
        c.log(f"Limpieza: {n} claves temporales borradas; {archivos} carpetas de archivos borradas"
              + (f"; errores: {errores}" if errores else ""))
        c.guardar_json("estado_bloques.json", {"bloques": estado_bloques, "minutos_totales": round((time.time() - t_total) / 60, 1),
                                               "limpieza": {"claves": n, "archivos": archivos, "errores": errores},
                                               "health_final": c.salud()})
        c.log(f"Terminado en {round((time.time() - t_total) / 60, 1)} min. Siguiente paso: la prueba de fallo (h_fallo.py).")


if __name__ == "__main__":
    main()
