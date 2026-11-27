#!/usr/bin/env python3
"""Prueba real de la búsqueda con contexto (v0.7.0) a través de la API, como lo haría Open WebUI.

Para las 11 conversaciones de la prueba del 27-nov hace dos turnos reales con coriot-documentos (la pregunta
completa y luego la de seguimiento, enviando el historial) y comprueba que la respuesta de seguimiento cite el
documento esperado en Fuentes. Mide el tiempo hasta la primera palabra de cada turno.
Uso: python3 tools/probar_contexto.py   (pide la clave de la API sin mostrarla)
"""
import csv, getpass, json, statistics, time, urllib.request
from datetime import date
from pathlib import Path

API = "http://127.0.0.1:8000/v1/chat/completions"
DATOS = Path.home() / "coriot_ia/data"
SALIDA = DATOS / f"evaluacion/contexto_api_{date.today():%Y%m%d}.md"
CASOS = [
    (1, "¿Y cuánto se demora en clasificar una foto?", "IA620.pdf"),
    (3, "¿De dónde sacaron los datos para entrenarlo?", "IA616.pdf"),
    (5, "¿Cuál modelo funcionó mejor con ese espectro recortado?", "IA613.pdf"),
    (7, "¿Qué porcentaje de recepción lograron juntando los dos?", "COM610.pdf"),
    (9, "¿Y qué tan débil llegó la señal a 15 metros?", "COM606.pdf"),
    (11, "¿Cómo le indica el usuario la cantidad?", "IOT618.pdf"),
    (13, "¿Y qué significa la bandera ENPK?", "IOT616.pdf"),
    (15, "¿Cuánta memoria ocupa ese modelo en el Arduino?", "engproc-163-00036.pdf"),
    (17, "¿Y cuánta energía gasta al día?", "engproc-163-00037.pdf"),
    (2, "¿Por qué no sube todas las fotos a Drive?", "IA620.pdf"),
    (1, "Ahora sobre el dosificador de agua, ¿qué sensor mide el giro de la bomba?", "IOT618.pdf"),
]


def preguntar(clave, mensajes):
    cuerpo = json.dumps({"model": "coriot-documentos", "stream": True, "messages": mensajes}).encode()
    req = urllib.request.Request(API, cuerpo, {"Content-Type": "application/json", "Authorization": f"Bearer {clave}"})
    t0, primera, texto = time.perf_counter(), None, []
    with urllib.request.urlopen(req, timeout=300) as r:
        for linea in r:
            linea = linea.decode("utf-8").strip()
            if not linea.startswith("data: ") or linea == "data: [DONE]":
                continue
            for c in json.loads(linea[6:]).get("choices", []):
                trozo = c.get("delta", {}).get("content") or ""
                if trozo:
                    primera = primera or time.perf_counter() - t0
                    texto.append(trozo)
    return "".join(texto), primera or 0.0


def main():
    titulos = {f["archivo"]: f["titulo"] for f in csv.DictReader(open(DATOS / "piloto/metadatos.csv", encoding="utf-8"), delimiter=";")}
    preguntas = {int(f["id"]): f for f in csv.DictReader(open(DATOS / "evaluacion/preguntas_piloto.csv", encoding="utf-8"), delimiter=";")}
    clave = getpass.getpass("Clave de la API: ")
    aciertos, t1s, t2s, md = 0, [], [], [f"# Búsqueda con contexto por la API · {date.today()}\n"]
    print(f"{'#':>2} {'1.ª pal. t1':>11} {'1.ª pal. t2':>11}  resultado del seguimiento")
    for n, (pid, seguimiento, archivo) in enumerate(CASOS, start=1):
        q1 = preguntas[pid]["pregunta"]
        r1, t1 = preguntar(clave, [{"role": "user", "content": q1}])
        mensajes = [{"role": "user", "content": q1}, {"role": "assistant", "content": r1}, {"role": "user", "content": seguimiento}]
        r2, t2 = preguntar(clave, mensajes)
        fuentes = r2.partition("**Fuentes**")[2]
        ok = titulos[archivo] in fuentes
        aciertos += ok; t1s.append(t1); t2s.append(t2)
        resultado = "ok: cita el documento esperado" if ok else "FALLO: no cita " + archivo
        print(f"{n:>2} {t1:10.1f}s {t2:10.1f}s  {resultado}")
        md += [f"## {n}. {seguimiento}", f"*Turno 1:* {q1}\n", r1.strip(), f"\n*Seguimiento:* {seguimiento} · *{resultado}*\n",
               r2.strip(), "\n*Revisión humana:* \n"]
    SALIDA.write_text("\n".join(md), encoding="utf-8")
    print(f"\nSeguimientos que citan el documento esperado: {aciertos}/{len(CASOS)}")
    print(f"Primera palabra: turno 1 mediana {statistics.median(t1s):.1f} s · seguimiento mediana {statistics.median(t2s):.1f} s (máx. {max(t2s):.1f} s)")
    print(f"Respuestas completas para revisar: {SALIDA}")


if __name__ == "__main__":
    main()
