#!/usr/bin/env python3
"""Evalúa los modelos con visión enviando imágenes por la API de Coriot_IA.

Uso (desde ~/coriot_ia/api):
    python3 tools/evaluar_imagenes.py
    python3 tools/evaluar_imagenes.py --modelos gemma4:12b

Lee las preguntas de <carpeta>/preguntas_imagenes.csv (separador ;, UTF-8,
columnas id;imagen;pregunta;respuesta_esperada) y busca cada imagen en la
misma carpeta por su nombre sin extensión (png, jpg, jpeg o webp).
Cada pregunta va en una conversación nueva, sin historial, con streaming
para medir el tiempo hasta la primera palabra. Antes de cada modelo hace
una consulta de calentamiento (no se mide) para que la carga en VRAM no
cuente en la primera pregunta.

Guarda en la carpeta padre (data/evaluacion):
  resultados_imagenes_<fecha>.md   respuestas junto a la esperada, para puntuar
  resultados_imagenes_<fecha>.csv  tiempos y tamaño de cada respuesta

Solo usa la biblioteca estándar de Python.
"""
import argparse
import base64
import csv
import getpass
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

CARPETA = Path.home() / "coriot_ia/data/evaluacion/imagenes"
MODELOS = "gemma4:12b,qwen3.5:9b"
TIPOS = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


def buscar_imagen(carpeta, nombre):
    encontradas = [p for p in carpeta.glob(nombre + ".*") if p.suffix.lower() in TIPOS]
    if len(encontradas) != 1:
        sys.exit(f"Imagen «{nombre}»: se esperaba 1 archivo en {carpeta}, hay {len(encontradas)}")
    return encontradas[0]


def data_url(ruta):
    b64 = base64.b64encode(ruta.read_bytes()).decode("ascii")
    return f"data:{TIPOS[ruta.suffix.lower()]};base64,{b64}"


def consultar(url, clave, modelo, contenido, timeout=300):
    """Devuelve (texto, segundos hasta la primera palabra, segundos totales, usage o None)."""
    cuerpo = {"model": modelo, "stream": True, "messages": [{"role": "user", "content": contenido}]}
    pet = urllib.request.Request(
        url + "/v1/chat/completions",
        data=json.dumps(cuerpo).encode("utf-8"),
        headers={"Authorization": f"Bearer {clave}",
                 "Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    t0 = time.perf_counter()
    primera, partes, uso = None, [], None
    with urllib.request.urlopen(pet, timeout=timeout) as resp:
        for linea in resp:
            linea = linea.decode("utf-8").strip()
            if not linea.startswith("data:"):
                continue
            dato = linea[5:].strip()
            if dato == "[DONE]":
                break
            trozo = json.loads(dato)
            if trozo.get("usage"):
                uso = trozo["usage"]
            for c in trozo.get("choices", []):
                texto = (c.get("delta") or {}).get("content") or ""
                if texto:
                    if primera is None:
                        primera = time.perf_counter() - t0
                    partes.append(texto)
    return "".join(partes), primera, time.perf_counter() - t0, uso


def seg(x):
    return "" if x is None else f"{x:.1f}"


def main():
    ap = argparse.ArgumentParser(description="Evaluación de modelos con imágenes")
    ap.add_argument("--modelos", default=MODELOS, help=f"separados por comas (por defecto {MODELOS})")
    ap.add_argument("--carpeta", type=Path, default=CARPETA)
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    a = ap.parse_args()

    with open(a.carpeta / "preguntas_imagenes.csv", encoding="utf-8", newline="") as f:
        preguntas = list(csv.DictReader(f, delimiter=";"))
    # Comprobar todas las imágenes antes de pedir la clave
    imagenes = {p["imagen"]: buscar_imagen(a.carpeta, p["imagen"]) for p in preguntas}
    modelos = [m.strip() for m in a.modelos.split(",") if m.strip()]
    print(f"{len(preguntas)} preguntas, {len(imagenes)} imágenes, modelos: {', '.join(modelos)}")

    clave = getpass.getpass("Clave de API: ")
    sello = datetime.now().strftime("%Y%m%d_%H%M")
    ruta_md = a.carpeta.parent / f"resultados_imagenes_{sello}.md"
    ruta_csv = a.carpeta.parent / f"resultados_imagenes_{sello}.csv"
    filas = []

    with open(ruta_md, "w", encoding="utf-8") as md:
        md.write(f"# Evaluación con imágenes ({sello})\n\nModelos: {', '.join(modelos)}\n")
        for modelo in modelos:
            print(f"\n== {modelo}: calentando...")
            try:
                consultar(a.url, clave, modelo, "Responde solo: listo")
            except urllib.error.HTTPError as e:
                if e.code == 401:
                    sys.exit("Clave de API rechazada (401)")
                print(f"  aviso en el calentamiento: HTTP {e.code}")
            except Exception as e:
                print(f"  aviso en el calentamiento: {type(e).__name__}: {e}")

            md.write(f"\n## {modelo}\n")
            for p in preguntas:
                contenido = [
                    {"type": "text", "text": p["pregunta"]},
                    {"type": "image_url", "image_url": {"url": data_url(imagenes[p["imagen"]])}},
                ]
                texto, primera, total, uso, error = "", None, None, None, ""
                try:
                    texto, primera, total, uso = consultar(a.url, clave, modelo, contenido)
                except urllib.error.HTTPError as e:
                    error = f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:300]}"
                except Exception as e:
                    error = f"{type(e).__name__}: {e}"
                tokens = (uso or {}).get("completion_tokens", "")
                estado = error or f"primera {seg(primera)} s, total {seg(total)} s, {len(texto)} caracteres"
                print(f"  {p['id']:>2} {p['imagen']}: {estado}")

                md.write(f"\n### {p['id']}. {p['pregunta']} ({p['imagen']})\n\n")
                md.write(f"- Tiempos: primera palabra {seg(primera)} s, total {seg(total)} s\n")
                md.write(f"- Esperada: {p['respuesta_esperada']}\n\n")
                md.write(f"**Error:** {error}\n" if error else texto.strip() + "\n")
                md.flush()
                filas.append({"modelo": modelo, "id": p["id"], "imagen": p["imagen"],
                              "primera_s": seg(primera), "total_s": seg(total),
                              "caracteres": len(texto), "tokens": tokens, "error": error})

    with open(ruta_csv, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0]), delimiter=";")
        w.writeheader()
        w.writerows(filas)

    print("\nResumen:")
    for modelo in modelos:
        mias = [f for f in filas if f["modelo"] == modelo]
        ok = [f for f in mias if not f["error"]]
        suma = sum(float(f["total_s"]) for f in ok)
        print(f"  {modelo}: {len(ok)}/{len(mias)} sin error, {suma:.1f} s en total")
    print(f"\nRespuestas: {ruta_md}\nTiempos:    {ruta_csv}")


if __name__ == "__main__":
    main()
