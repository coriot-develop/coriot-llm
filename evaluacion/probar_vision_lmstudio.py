"""Diagnóstico: ¿por qué gemma en LM Studio rechaza las imágenes? (no cambia nada; descarga los modelos al final)

Uso (usa PyMuPDF del entorno de la ingesta para preparar imágenes de distintos tamaños):
    cd ~/coriot_ia && ingest/.venv/bin/python ~/coriot_ia/evaluacion/probar_vision_lmstudio.py
Libera la GPU (descarga los modelos de Ollama; vuelven solos), carga google/gemma-4-12b en LM Studio y prueba:
imagen diminuta generada, la foto reducida en JPEG, la foto original en PNG, con y sin reasoning_effort.
Compara con qwen/qwen3.5-9b. Al final muestra lo que LM Studio escribió en su registro durante la prueba.
"""
import base64
import json
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import fitz  # PyMuPDF

LM = "http://127.0.0.1:1234"
OLLAMA = "http://127.0.0.1:11434"
FOTO = Path.home() / "coriot_ia" / "data" / "evaluacion" / "imagenes" / "img2_foto.png"
LMS = str(Path.home() / ".lmstudio" / "bin" / "lms")


def post(url, datos, t=300):
    req = urllib.request.Request(url, json.dumps(datos).encode(), {"Content-Type": "application/json"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=t) as r:
            return r.status, json.load(r), time.time() - t0
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")[:300], time.time() - t0
    except Exception as e:
        return None, f"{type(e).__name__}: {e}", time.time() - t0


def url_de(datos, tipo):
    return f"data:{tipo};base64," + base64.b64encode(datos).decode()


def imagenes():
    diminuta = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 64, 64), False)
    diminuta.set_rect(diminuta.irect, (220, 30, 30))
    original = FOTO.read_bytes()
    pix = fitz.Pixmap(str(FOTO))
    pix.shrink(1)  # mitad de ancho y alto
    return [
        ("diminuta 64x64 PNG (roja)", url_de(diminuta.tobytes("png"), "image/png"), "¿De qué color es esta imagen? Una palabra."),
        (f"foto reducida {pix.width}x{pix.height} JPEG", url_de(pix.tobytes("jpeg"), "image/jpeg"),
         "¿Cuántas luminarias cuelgan encima de la mesa?"),
        (f"foto original PNG ({len(original) // 1024} KB)", url_de(original, "image/png"),
         "¿Cuántas luminarias cuelgan encima de la mesa?"),
    ]


def consulta(modelo, url, texto, razonamiento):
    cuerpo = {"model": modelo, "max_tokens": 60, "temperature": 0,
              "messages": [{"role": "user", "content": [{"type": "text", "text": texto},
                                                        {"type": "image_url", "image_url": {"url": url}}]}]}
    if razonamiento:
        cuerpo["reasoning_effort"] = "none"
    estado, d, t = post(f"{LM}/v1/chat/completions", cuerpo)
    salida = d["choices"][0]["message"]["content"].strip()[:90] if estado == 200 else d
    return f"{estado} en {t:.1f} s -> {salida}"


def main():
    inicio = time.time()
    for m in json.load(urllib.request.urlopen(f"{OLLAMA}/api/ps")).get("models", []):
        post(f"{OLLAMA}/api/generate", {"model": m["name"], "keep_alive": 0})
    subprocess.run([LMS, "unload", "--all"], capture_output=True)
    time.sleep(3)
    pruebas = imagenes()
    for modelo in ("google/gemma-4-12b", "qwen/qwen3.5-9b"):
        estado, d, t = post(f"{LM}/api/v1/models/load", {"model": modelo, "context_length": 16384})
        print(f"\n== {modelo}: carga {estado} en {t:.1f} s" + ("" if estado == 200 else f" {d}"))
        for nombre, url, texto in pruebas:
            for razonamiento in (True, False):
                etiqueta = "con reasoning_effort" if razonamiento else "sin reasoning_effort"
                print(f"  {nombre:32s} {etiqueta:21s} {consulta(modelo, url, texto, razonamiento)}", flush=True)
        subprocess.run([LMS, "unload", "--all"], capture_output=True)
    print("\n== Registro de LM Studio durante la prueba:")
    hace = int((time.time() - inicio) / 60) + 1
    archivos = subprocess.run(["find", str(Path.home() / ".lmstudio"), "-path", "*log*", "-type", "f", "-mmin", f"-{hace}"],
                              capture_output=True, text=True).stdout.split()
    lineas = []
    for a in archivos:
        try:
            lineas += [l for l in Path(a).read_text(errors="replace").splitlines()
                       if any(p in l.lower() for p in ("mmproj", "vision", "image", "clip", "terminat", "error", "fail"))]
        except OSError:
            pass
    print("\n".join(l[:220] for l in lineas[-20:]) or "  (nada relevante)")


if __name__ == "__main__":
    main()
