#!/usr/bin/env python3
"""Prueba real de la v0.9.2: varios archivos en una respuesta, a través de la API (unos 3 minutos).

Uso:  cd ~/coriot_ia/evaluacion && python3 prueba_v092.py
Hace cada pedido 3 veces (la mitad en streaming), descarga los archivos y comprueba que están todos y no vacíos.
Borra sus claves y los archivos creados al terminar.
"""
import os
from datetime import datetime
from pathlib import Path

os.environ.setdefault("EVAL_SALIDA", str(Path.home() / "coriot_ia" / "data" / "evaluacion" / f"v092_{datetime.now():%Y%m%d_%H%M}"))
import comun as c  # noqa: E402
import bloques_sistema as bs  # noqa: E402

PEDIDOS = [
    ("Crea dos archivos para descargar: main.c y led.h de un módulo para controlar un LED.", ["main.c", "led.h"]),
    ("Dame para descargar tres archivos: sensor.h, sensor.cpp y config.h para leer un DHT22 con un ESP32.",
     ["sensor.h", "sensor.cpp", "config.h"]),
    ("Genérame un .csv para descargar con 3 filas de temperatura y humedad, y un README.md que explique sus columnas.",
     ["*.csv", "README.md"]),
    ("Dame un archivo .ino descargable que haga parpadear un LED cada 500 ms.", ["*.ino"]),
    ("Explícame qué es PWM con un ejemplo corto de código para Arduino.", []),
]


def coincide(esperado, nombre):
    return nombre.lower().endswith(esperado[1:].lower()) if esperado.startswith("*") else nombre.lower() == esperado.lower()


def main():
    k = c.crear_claves(["v092"])["v092"]
    bien = total = 0
    try:
        import re
        estado, cuerpo, _ = c.get("/openapi.json")
        m = re.search(r'"version":\s*"([^"]+)"', cuerpo)
        c.log("Versión de la API:", m.group(1) if m else f"desconocida ({estado})")
        for pregunta, esperados in PEDIDOS:
            for rep in range(1, 4):
                r = c.chat(k, "auto", [{"role": "user", "content": pregunta}], stream=(rep == 2))
                bs.anotar_enlaces(r["texto"])
                enlaces = c.enlaces_descarga(r["texto"])
                descargas = []
                for nombre, url in enlaces:
                    est, contenido, _ = c.get("", url_completa=bs.url_local(url))
                    descargas.append((nombre, est, len(contenido.strip())))
                nombres = [n for n, _, _ in descargas]
                faltan = [e for e in esperados if not any(coincide(e, n) for n in nombres)]
                malas = [f"{n} ({est}, {tam} car.)" for n, est, tam in descargas if est != 200 or tam == 0]
                ok = r["estado"] == 200 and not faltan and not malas and (bool(esperados) or not enlaces)
                aviso = "No se pudo crear" in r["texto"]
                total += 1
                bien += ok
                c.log(f"{'OK ' if ok else 'MAL'} [{rep}{' stream' if rep == 2 else ''}] {pregunta[:50]:50s} "
                      f"modelo={r['modelo_real']} archivos={nombres or '-'}"
                      + (f" FALTAN={faltan}" if faltan and esperados else "") + (f" MALAS={malas}" if malas else "")
                      + (" (con aviso de error)" if aviso else ""))
    finally:
        c.log(f"Claves borradas: {c.borrar_claves()}; archivos borrados: {bs.limpiar_archivos()[0]}")
    c.log(f"Resultado: {bien}/{total} correctos")


if __name__ == "__main__":
    main()
