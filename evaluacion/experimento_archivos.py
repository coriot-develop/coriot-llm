"""Experimento: varios archivos en una misma respuesta (caso A7). Solo consulta a Ollama; no guarda archivos.

Se ejecuta dentro del contenedor de la API:
    sudo docker compose -f ~/coriot_ia/compose/docker-compose.yml exec -T api python - < experimento_archivos.py
Compara tres variantes con gemma4:12b, 3 repeticiones por pregunta:
  V1  la herramienta y el mensaje de sistema actuales (una llamada por archivo)
  V2  igual, más una frase en el sistema: «si piden varios archivos, llama a crear_archivo una vez por cada uno»
  V3  una herramienta que recibe una LISTA de archivos en una sola llamada
Mide cuántos archivos crearía, si el texto dice haber creado alguno que no está y si llama cuando no debe.
"""
import asyncio
import copy
import re

import httpx

from app import archivos, main

PREGUNTAS = [  # (pregunta, nombres esperados; [] = no debe crear archivos)
    ("Crea dos archivos para descargar: main.c y led.h de un módulo para controlar un LED.", ["main.c", "led.h"]),
    ("Dame para descargar tres archivos: sensor.h, sensor.cpp y config.h para leer un DHT22 con un ESP32.",
     ["sensor.h", "sensor.cpp", "config.h"]),
    ("Genérame un .csv para descargar con 3 filas de temperatura y humedad, y un README.md que explique sus columnas.",
     ["*.csv", "README.md"]),
    ("Dame un archivo .ino descargable que haga parpadear un LED cada 500 ms.", ["*.ino"]),
    ("Explícame qué es PWM con un ejemplo corto de código para Arduino.", []),
]
REPETICIONES = 3
FRASE_V2 = (" Si el usuario pide varios archivos, llama a crear_archivo una vez por cada archivo, todas en la misma "
            "respuesta, y no digas que creaste un archivo si no lo incluiste en una llamada.")
HERRAMIENTA_V3 = {
    "type": "function",
    "function": {
        "name": "crear_archivos",
        "description": ("Guarda uno o varios archivos de texto para que el usuario los descargue. Úsala SOLO si el usuario "
                        "pide explícitamente archivos para descargar o guardar. Incluye TODOS los archivos pedidos en la "
                        "lista, en una sola llamada. Extensiones permitidas: " + ", ".join(sorted(archivos.EXTENSIONES)) + "."),
        "parameters": {
            "type": "object",
            "properties": {
                "archivos": {
                    "type": "array",
                    "description": "Un elemento por archivo pedido",
                    "items": {
                        "type": "object",
                        "properties": {
                            "nombre": {"type": "string", "description": "Nombre con extensión, p. ej. led.h"},
                            "contenido": {"type": "string", "description": "Contenido completo, sin bloques ``` de Markdown"},
                        },
                        "required": ["nombre", "contenido"],
                    },
                },
            },
            "required": ["archivos"],
        },
    },
}
NOMBRE_EN_TEXTO = re.compile(r"\b[\w-]+\.(?:" + "|".join(e[1:] for e in archivos.EXTENSIONES) + r")\b", re.I)


def variante(v):
    sistema = main.SISTEMA_ARCHIVOS
    herramienta = archivos.HERRAMIENTA
    if v == "V2":
        sistema = sistema + FRASE_V2
    if v == "V3":
        sistema = sistema.replace("crear_archivo", "crear_archivos").replace(
            "Úsala solo cuando", "Si piden varios archivos, inclúyelos todos en la lista de una sola llamada. Úsala solo cuando")
        herramienta = HERRAMIENTA_V3
    return sistema, herramienta


def nombres_creados(llamadas):
    salida = []
    for ll in llamadas:
        nombre, args = archivos._argumentos(ll)
        if nombre == "crear_archivos":
            for a in args.get("archivos") or []:
                if isinstance(a, dict):
                    salida.append((str(a.get("nombre")), str(a.get("contenido") or "")))
        elif nombre == "crear_archivo":
            salida.append((str(args.get("nombre")), str(args.get("contenido") or "")))
    return salida


def coincide(esperado, nombre):
    if esperado.startswith("*"):
        return nombre.lower().endswith(esperado[1:].lower())
    return nombre.lower() == esperado.lower()


async def una(client, v, pregunta):
    sistema, herramienta = variante(v)
    cuerpo = {"model": "gemma4:12b", "stream": False, "think": False, "keep_alive": "30m",
              "options": {"num_ctx": main.NUM_CTX},
              "messages": [{"role": "system", "content": sistema}, {"role": "user", "content": pregunta}],
              "tools": [herramienta]}
    r = await client.post(f"{main.OLLAMA_URL}/api/chat", json=cuerpo)
    r.raise_for_status()
    m = r.json().get("message") or {}
    return m.get("content") or "", nombres_creados(m.get("tool_calls") or [])


async def main_():
    totales = {}
    async with httpx.AsyncClient(timeout=300) as client:
        for v in ("V1", "V2", "V3"):
            bien = falsos = sobran = 0
            print(f"\n===== {v}")
            for pregunta, esperados in PREGUNTAS:
                for rep in range(1, REPETICIONES + 1):
                    texto, creados = await una(client, v, pregunta)
                    nombres = [n for n, _ in creados]
                    faltan = [e for e in esperados if not any(coincide(e, n) for n in nombres)]
                    ok = not faltan and (bool(esperados) or not creados)
                    vacios = [n for n, c in creados if not c.strip()]
                    mencionados = {x.lower() for x in NOMBRE_EN_TEXTO.findall(texto)}
                    falso = sorted(x for x in mencionados if esperados and x not in {n.lower() for n in nombres}
                                   and any(coincide(e, x) for e in esperados))
                    bien += ok
                    falsos += bool(falso)
                    sobran += (not esperados and bool(creados))
                    print(f"  {'OK ' if ok else 'MAL'} [{rep}] {pregunta[:55]:55s} creados={nombres or '-'}"
                          + (f" FALTAN={faltan}" if faltan and esperados else "")
                          + (f" VACÍOS={vacios}" if vacios else "")
                          + (f" TEXTO DICE QUE CREÓ={falso}" if falso else ""), flush=True)
            totales[v] = (bien, falsos, sobran)
    n = len(PREGUNTAS) * REPETICIONES
    print("\nRESUMEN")
    for v, (bien, falsos, sobran) in totales.items():
        print(f"  {v}: {bien}/{n} correctas; {falsos} respuestas dicen haber creado un archivo que no creó; "
              f"{sobran} veces creó archivos sin que se pidieran")


asyncio.run(main_())
