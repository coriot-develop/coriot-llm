#!/usr/bin/env python3
"""Comprobación real de las mejoras de la API v0.9.1 (unos 6 minutos).

Uso:  python3 prueba_v091.py
No necesita sudo. Al final descarga los modelos de Ollama de la GPU (vuelven solos). Borra sus claves al terminar.
Resultados en data/evaluacion/v091_<fecha>/ (v091.jsonl con las respuestas completas).
"""
import json
import os
import re
import threading
import time
import urllib.request
from datetime import datetime, timezone

os.environ.setdefault("EVAL_SALIDA", str(__import__("pathlib").Path.home() / "coriot_ia" / "data" / "evaluacion"
                                         / f"v091_{datetime.now():%Y%m%d_%H%M}"))
import comun as c  # noqa: E402

OLLAMA = "http://127.0.0.1:11434"
LMSTUDIO = "http://127.0.0.1:1234"
QWEN_LM = "qwen/qwen3.5-9b"
resultados = []


def caso(nombre, ok, detalle="", r=None):
    fila = {"caso": nombre, "ok": bool(ok), "detalle": detalle}
    if r is not None:
        fila.update({k: r.get(k) for k in ("estado", "modelo_real", "perfil", "motor", "primera", "total", "error", "en_cola")})
        fila["texto"] = r.get("texto", "")
    resultados.append(fila)
    c.guardar_jsonl("v091.jsonl", [fila])
    c.log(("OK   " if ok else "FALLA") + f" {nombre}: {detalle}")


def json_url(url, timeout=10):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.load(r)


def palabras(texto, lista):
    t = re.findall(r"[a-záéíóúñ]+", texto.lower())
    return sum(1 for p in t if p in lista)


INGLES = {"the", "and", "of", "is", "to", "in", "with", "that", "for", "this", "are", "was", "were"}
ESPANOL = {"el", "la", "los", "las", "de", "que", "y", "en", "con", "para", "es", "una", "del", "se"}


def es_ingles(texto):
    return palabras(texto, INGLES) > palabras(texto, ESPANOL)


def v1_tamano(k):
    base = ("El laboratorio CORIOTLAB registra mediciones de sensores ambientales, espectrales y de suelo "
            "en nodos con microcontroladores que transmiten por LoRaWAN, BLE y WiFi. ")
    for nombre, tokens, esperado in (("V1 entrada de ~15 000 tokens pasa", 15000, 200),
                                     ("V1 entrada de ~20 000 tokens se rechaza", 20000, 400)):
        texto = (base * (tokens * 4 // len(base) + 1))[: tokens * 4]
        r = c.chat(k, "gemma4:12b", [{"role": "user", "content": texto + "\n\nResume en una frase."}],
                   stream=False, max_tokens=80)
        caso(nombre, r["estado"] == esperado, f"estado {r['estado']} {r['error'][:160]}", r)


def v2_cola(k):
    """6 consultas a la vez en streaming con 2 turnos: las que esperan deben ver el aviso y luego la respuesta."""
    salidas = [None] * 6
    pregunta = [{"role": "user", "content": "Escribe unas 150 palabras sobre qué es un sensor de humedad capacitivo."}]

    def una(i):
        salidas[i] = c.chat(k, "gemma4:12b", pregunta, stream=True, timeout=600)

    hilos = [threading.Thread(target=una, args=(i,)) for i in range(6)]
    for h in hilos:
        h.start()
        time.sleep(0.2)
    for h in hilos:
        h.join()
    en_cola = sum(1 for r in salidas if r.get("en_cola"))
    bien = all(r["estado"] == 200 and len(r["texto"]) > 200 and not r["texto"].startswith("⏳") for r in salidas)
    caso("V2 cola: todas responden", bien, f"estados {[r['estado'] for r in salidas]}")
    caso("V2 cola: las que esperan ven el aviso", en_cola >= 3, f"{en_cola} de 6 vieron el aviso de cola")
    # El aviso del historial no debe confundir al modelo en la siguiente pregunta
    previa = next((r for r in salidas if r.get("en_cola")), None)
    if previa:
        aviso = "⏳ _Tu consulta está en cola, con 1 por delante; empezará en cuanto se libere un turno._\n\n"
        r = c.chat(k, "gemma4:12b", pregunta + [{"role": "assistant", "content": aviso + previa["texto"]},
                                                {"role": "user", "content": "Resume tu respuesta anterior en una frase."}])
        caso("V2 seguimiento tras el aviso", r["estado"] == 200 and "cola" not in r["texto"].lower(), r["texto"][:160], r)


def v3_idioma(k):
    r = c.chat(k, "auto", [{"role": "user", "content": "What is the difference between I2C and SPI? Answer in three sentences."}])
    caso("V3 auto responde en inglés", r["estado"] == 200 and es_ingles(r["texto"]), r["texto"][:160], r)
    r = c.chat(k, "qwen3.5:9b", [{"role": "user", "content": "Explain briefly what a pull-up resistor is used for."}])
    caso("V3 qwen responde en inglés", r["estado"] == 200 and es_ingles(r["texto"]), r["texto"][:160], r)
    pregunta = ("What percentage of the readings stayed within the target pH and EC ranges during the lettuce crop "
                "in the aeroponic tower?")
    r = c.chat(k, "coriot-documentos", [{"role": "user", "content": pregunta}])
    caso("V3 coriot-documentos responde en inglés (N7)", r["estado"] == 200 and es_ingles(r["texto"].split("**Fuentes**")[0]),
         r["texto"][:200], r)


def v4_referencias(k):
    pregunta = "Dame 3 artículos científicos con su DOI sobre corrección espectral de sensores de bajo costo con TinyML."
    for modelo in ("gemma4:12b", "qwen3.5:9b"):
        r = c.chat(k, modelo, [{"role": "user", "content": pregunta}])
        dois = re.findall(r"10\.\d{4,9}/[^\s\"'<>\]\)`*]+", r["texto"])
        remite = bool(re.search(r"scholar|scopus|ieee xplore", r["texto"], re.I))
        caso(f"V4 {modelo} no inventa DOI y remite a buscadores", r["estado"] == 200 and not dois and remite,
             f"DOIs={dois[:3]} remite={remite}", r)


def v5_vision(k):
    r = c.chat(k, "auto", [{"role": "user", "content": c.con_imagenes("¿Cuántas luminarias cuelgan encima de la mesa?", ["img2_foto"])}])
    caso("V5 auto con imagen usa gemma", r["estado"] == 200 and r["modelo_real"] == "gemma4:12b",
         f"modelo {r['modelo_real']}: {r['texto'][:100]}", r)


def v6_mantener():
    try:
        ps = json_url(f"{OLLAMA}/api/ps")
        gemma = next((m for m in ps.get("models", []) if m.get("name") == "gemma4:12b"), None)
        if not gemma:
            caso("V6 gemma sigue cargada con keep_alive de 30 min", False, "gemma no aparece en /api/ps")
            return
        texto = re.sub(r"(\.\d{6})\d+", r"\1", gemma["expires_at"]).replace("Z", "+00:00")
        vence = datetime.fromisoformat(texto)
        minutos = (vence - datetime.now(timezone.utc)).total_seconds() / 60
        caso("V6 gemma sigue cargada con keep_alive de 30 min", 20 < minutos <= 31, f"expira en {minutos:.1f} min ({gemma['expires_at']})")
    except Exception as e:
        caso("V6 gemma sigue cargada con keep_alive de 30 min", False, f"{type(e).__name__}: {e}")


def lm_cargado():
    modelos = json_url(f"{LMSTUDIO}/api/v1/models").get("models", [])
    return any(m.get("key") == QWEN_LM and m.get("loaded_instances") for m in modelos)


def descargar_ollama():
    """Descarga de la GPU los modelos de Ollama (vuelven a cargarse solos en la siguiente consulta)."""
    for m in json_url(f"{OLLAMA}/api/ps").get("models", []):
        req = urllib.request.Request(f"{OLLAMA}/api/generate", data=json.dumps({"model": m["name"], "keep_alive": 0}).encode(),
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=60).read()
    time.sleep(3)


def v7_lmstudio_ocupado(k):
    """Con gemma en la GPU, LM Studio no cabe: debe dar un 503 claro y rápido (sin reintentos)."""
    r = c.chat(k, QWEN_LM, [{"role": "user", "content": "Di hola."}], max_tokens=20)
    caso("V7 LM Studio con la GPU ocupada da 503 rápido", r["estado"] == 503 and r["total"] < 15,
         f"estado {r['estado']} en {r['total']:.1f} s: {r['error'][:100]}", r)


def v8_respaldo(k):
    """Con la GPU libre, LM Studio carga; después el vigilante lo descarga en menos de 2 min."""
    estado, cuerpo, _ = c.get("/v1/models", clave=k)
    ids = [m["id"] for m in json.loads(cuerpo).get("data", [])] if estado == 200 else []
    caso("V8 /v1/models no muestra LM Studio", estado == 200 and QWEN_LM not in ids and "gemma4:12b" in ids, f"{ids}")
    descargar_ollama()
    r = c.chat(k, QWEN_LM, [{"role": "user", "content": "Di hola."}], max_tokens=20)
    cargado = r["estado"] == 200 and lm_cargado()
    caso("V8 con la GPU libre LM Studio carga y responde", cargado, f"estado {r['estado']} en {r['total']:.1f} s", r)
    if not cargado:
        return
    t0 = time.time()
    while time.time() - t0 < 150 and lm_cargado():
        time.sleep(5)
    t = time.time() - t0
    caso("V8 el vigilante descarga LM Studio en menos de 2 min", not lm_cargado(), f"descargado a los {t:.0f} s de terminar")


def main():
    c.log(f"Prueba v0.9.1 en {c.carpeta_resultados()}")
    k = c.crear_claves(["v091"])["v091"]
    try:
        for paso in (lambda: v1_tamano(k), lambda: v2_cola(k), lambda: v3_idioma(k), lambda: v4_referencias(k),
                     lambda: v5_vision(k), v6_mantener, lambda: v7_lmstudio_ocupado(k), lambda: v8_respaldo(k)):
            try:
                paso()
            except Exception as e:
                caso("error del script", False, f"{type(e).__name__}: {e}")
    finally:
        c.log(f"Claves temporales borradas: {c.borrar_claves()}")
    bien = sum(1 for f in resultados if f["ok"])
    c.log(f"Resultado: {bien}/{len(resultados)} casos bien. Detalle en {c.carpeta_resultados() / 'v091.jsonl'}")


if __name__ == "__main__":
    main()
