"""Bloque G: carga con varios usuarios simulados, y monitor de recursos (GPU, CPU y RAM cada segundo)."""
import csv
import json
import random
import subprocess
import threading
import time

import comun as c

ESCALONES = [  # (nombre, usuarios, minutos)
    ("G1", 1, 5),
    ("G2", 3, 8),
    ("G3", 7, 12),
    ("G4", 12, 12),
    ("G5-resistencia", 7, 30),
]
MEZCLA = [("chat", 50), ("rag", 25), ("imagen", 15), ("archivo", 10)]

CHAT = [
    "Hola, ¿qué tal?",
    "Explica en 3 frases qué es un controlador PID.",
    "Escribe una función en Python que calcule la media móvil de una lista con una ventana de tamaño n.",
    "¿Qué es el protocolo I2C y en qué se diferencia de SPI? Responde en un párrafo.",
    "Compara en una tabla breve los sensores ultrasónicos, infrarrojos y LiDAR para medir distancia.",
    "Describe en unas 250 palabras cómo sintonizar un controlador PID para un motor DC.",
    "¿Cómo leo un sensor DHT22 con un ESP32? Dame un ejemplo corto.",
    "Explain in about 120 words what MQTT QoS levels mean.",
    "¿Qué ventajas tiene LoRaWAN frente a WiFi para un nodo agrícola?",
    "Gracias",
]
RAG = [
    "¿Qué placa usaron para el nodo que detecta animales en la vía?",
    "¿Cuántos bytes se ahorran mandando la telemetría en Protobuf en vez de JSON por Bluetooth?",
    "¿Qué sensor mide el giro de la bomba en el dosificador de agua?",
    "¿Cuánta energía gasta al día el sistema de la torre aeropónica?",
    "¿Qué módulo de cámara usa el nodo de los paneles solares?",
    "¿Cuánto bajó el error del sensor multiespectral al meterle las temperaturas internas al modelo?",
    "¿Cada cuánto mandan datos los nodos de suelo FERTISOIL?",
    "¿Qué sensores usa el algoritmo de sincronización multisensor?",
]
IMAGEN = [("img1_conexiones", "¿Qué componentes aparecen en esta imagen?"),
          ("img5_tabla", "¿Cuál es el RMSE del modelo B en INT8 según esta tabla?"),
          ("img6_flujo", "Resume en dos frases el flujo de este diagrama.")]
ARCHIVO = ["Dame un archivo .ino descargable que haga parpadear un LED cada 500 ms.",
           "Genérame un archivo .csv para descargar con 3 filas de ejemplo de temperatura y humedad."]


# ---------------------------------------------------------------- monitor

class Monitor(threading.Thread):
    """Registra cada segundo: GPU (uso, VRAM, temperatura, potencia), CPU y RAM del sistema."""

    def __init__(self):
        super().__init__(daemon=True)
        self.parar = threading.Event()
        self.ruta = c.carpeta_resultados() / "monitor.csv"

    @staticmethod
    def _cpu():
        with open("/proc/stat") as f:
            v = [int(x) for x in f.readline().split()[1:9]]
        return sum(v) - v[3] - v[4], sum(v)

    @staticmethod
    def _ram():
        m = {}
        with open("/proc/meminfo") as f:
            for linea in f:
                k, val = linea.split(":")
                m[k] = int(val.split()[0])
        return round((m["MemTotal"] - m["MemAvailable"]) / 1048576, 2)

    def run(self):
        nuevo = not self.ruta.exists()
        with open(self.ruta, "a", newline="") as f:
            w = csv.writer(f)
            if nuevo:
                w.writerow(["t", "gpu_pct", "vram_mib", "gpu_temp_c", "gpu_w", "cpu_pct", "ram_gib"])
            prev = self._cpu()
            while not self.parar.is_set():
                gpu = ["", "", "", ""]
                try:
                    s = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,temperature.gpu,power.draw",
                                        "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5).stdout
                    gpu = [x.strip() for x in s.strip().splitlines()[0].split(",")[:4]]
                except Exception:
                    pass
                act = self._cpu()
                cpu = round(100 * (act[0] - prev[0]) / (act[1] - prev[1]), 1) if act[1] > prev[1] else ""
                prev = act
                w.writerow([round(time.time(), 1), *gpu, cpu, self._ram()])
                f.flush()
                self.parar.wait(1)


# ---------------------------------------------------------------- usuarios simulados

def _tarea(rng):
    tipo = rng.choices([t for t, _ in MEZCLA], weights=[p for _, p in MEZCLA])[0]
    if tipo == "chat":
        return tipo, "auto", [{"role": "user", "content": rng.choice(CHAT)}]
    if tipo == "rag":
        return tipo, "coriot-documentos", [{"role": "user", "content": rng.choice(RAG)}]
    if tipo == "imagen":
        img, q = rng.choice(IMAGEN)
        return tipo, "auto", [{"role": "user", "content": c.con_imagenes(q, [img])}]
    return tipo, "auto", [{"role": "user", "content": rng.choice(ARCHIVO)}]


def _usuario(escalon, n, clave, fin, t_inicio, salida, bloqueo, anotar):
    rng = random.Random(f"{escalon}-{n}")
    c.esperar(rng.uniform(0, 10))              # que no empiecen todos en el mismo segundo
    while time.time() < fin:
        tipo, modelo, mensajes = _tarea(rng)
        t0 = time.time()
        r = c.chat(clave, modelo, mensajes, timeout=900)
        if tipo == "archivo":
            anotar(r["texto"])
        fila = {"escalon": escalon, "usuario": n, "tipo": tipo, "inicio_s": round(t0 - t_inicio, 1),
                "primera": round(r["primera"], 2) if r["primera"] else None, "total": round(r["total"], 2),
                "caracteres": len(r["texto"]), "trozos": r["trozos"], "estado": r["estado"], "error": r["error"],
                "modelo_real": r["modelo_real"], "motor": r["motor"], "perfil": r["perfil"],
                "archivos": len(c.enlaces_descarga(r["texto"])) if tipo == "archivo" else None}
        with bloqueo:
            salida.append(fila)
        c.esperar(rng.uniform(5, 20))           # tiempo de lectura antes de la siguiente pregunta


def bloque_g(claves, anotar):
    resumen = []
    for nombre, usuarios, minutos in ESCALONES:
        duracion = minutos * 60 / (20 if c.RAPIDO else 1)
        c.log(f"G · {nombre}: {usuarios} usuario(s) durante {minutos} min")
        c.marca(nombre, "inicio")
        t_inicio = time.time()
        fin = t_inicio + duracion
        filas, bloqueo = [], threading.Lock()
        hilos = [threading.Thread(target=_usuario, args=(nombre, i + 1, claves[f"u{i + 1:02d}"], fin, t_inicio, filas, bloqueo, anotar))
                 for i in range(usuarios)]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join()
        duracion_real = time.time() - t_inicio
        c.marca(nombre, "fin")
        c.guardar_jsonl("g_carga.jsonl", filas)
        ok = [f for f in filas if not f["error"]]
        res = {"escalon": nombre, "usuarios": usuarios, "minutos": minutos, "duracion_real_s": round(duracion_real, 1),
               "peticiones": len(filas), "errores": len(filas) - len(ok),
               "primera_s": c.resumen_tiempos([f["primera"] for f in ok]),
               "total_s": c.resumen_tiempos([f["total"] for f in ok]),
               "primera_por_tipo": {t: c.resumen_tiempos([f["primera"] for f in ok if f["tipo"] == t]) for t, _ in MEZCLA},
               "sobre_15s": sum(1 for f in ok if (f["primera"] or 0) > 15),
               "errores_detalle": sorted({f["error"] for f in filas if f["error"]})}
        resumen.append(res)
        p = res["primera_s"]
        c.log(f"  {len(filas)} peticiones, {res['errores']} errores; primera palabra mediana {p.get('mediana')} s, "
              f"p90 {p.get('p90')} s, máx {p.get('max')} s; {res['sobre_15s']} por encima de 15 s")
        c.esperar(60)                            # un minuto de calma entre escalones
    c.guardar_json("g_resumen.json", resumen)
    return resumen
