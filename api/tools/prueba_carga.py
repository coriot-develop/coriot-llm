#!/usr/bin/env python3
"""Prueba de carga de Coriot_IA: N usuarios simultáneos contra la API, en streaming.

Uso:
  python3 tools/prueba_carga.py --modelos gemma4:12b qwen3.5:9b --usuarios 1 2 4 7 --etiqueta "comparacion"
La clave se pide sin mostrarla (o se toma de la variable CORIOT_CLAVE).
Resultados: una fila por prueba en ~/coriot_ia/docs/pruebas_carga.csv
Tokens aproximados = trozos recibidos en el stream (en Ollama y LM Studio, ~1 trozo por token).
"""
import argparse, csv, getpass, json, os, statistics, subprocess, threading, time, urllib.error, urllib.request
from datetime import datetime

PREGUNTAS = [
    "Hola, ¿qué tal?",
    "Explica en 3 frases qué es un controlador PID.",
    "Escribe una función en Python que calcule la media móvil de una lista con una ventana de tamaño n, con un ejemplo de uso.",
    "Explain in about 150 words the difference between forward and inverse kinematics in a robotic arm.",
    "Compara en una tabla breve los sensores ultrasónicos, infrarrojos y LiDAR para medir distancia en un robot móvil.",
    "Describe en unas 300 palabras cómo sintonizar un controlador PID para un motor DC.",
    "¿Qué es el protocolo I2C y en qué se diferencia de SPI? Responde en un párrafo.",
]


def consulta(url, clave, modelo, pregunta, max_tokens):
    cuerpo = json.dumps({"model": modelo, "stream": True, "max_tokens": max_tokens,
                         "messages": [{"role": "user", "content": pregunta}]}).encode("utf-8")
    req = urllib.request.Request(url, data=cuerpo, headers={
        "Authorization": f"Bearer {clave}", "Content-Type": "application/json; charset=utf-8"})
    r = {"ttft": None, "total": None, "trozos": 0, "error": "", "modelo_real": "", "motor": ""}
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=600) as resp:
            for linea in resp:
                linea = linea.decode("utf-8").strip()
                if not linea.startswith("data: "):
                    continue
                dato = linea[6:]
                if dato == "[DONE]":
                    break
                d = json.loads(dato)
                if "error" in d:
                    r["error"] = d["error"].get("message", "error")
                    continue
                if "coriot" in d:
                    r["modelo_real"], r["motor"] = d.get("model", ""), d["coriot"].get("motor", "")
                for c in d.get("choices", []):
                    if (c.get("delta") or {}).get("content"):
                        if r["ttft"] is None:
                            r["ttft"] = time.perf_counter() - t0
                        r["trozos"] += 1
    except urllib.error.HTTPError as e:
        r["error"] = f"HTTP {e.code}"
    except Exception as e:
        r["error"] = type(e).__name__
    r["total"] = time.perf_counter() - t0
    return r


def leer_cpu():
    with open("/proc/stat") as f:
        v = [int(x) for x in f.readline().split()[1:9]]
    ocioso = v[3] + v[4]
    return sum(v) - ocioso, sum(v)


def ram_usada_gib():
    m = {}
    with open("/proc/meminfo") as f:
        for linea in f:
            k, val = linea.split(":")
            m[k] = int(val.split()[0])
    return (m["MemTotal"] - m["MemAvailable"]) / 1048576


class Monitor(threading.Thread):
    """Mide GPU, CPU y RAM cada 0,5 s mientras dura una prueba."""

    def __init__(self):
        super().__init__(daemon=True)
        self.parar = threading.Event()
        self.vram, self.gpu, self.pot, self.cpu, self.ram = [], [], [], [], []

    def run(self):
        prev = leer_cpu()
        while not self.parar.is_set():
            try:
                s = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,utilization.gpu,power.draw",
                                    "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5).stdout
                v, g, p = [float(x) for x in s.strip().split(",")[:3]]
                self.vram.append(v); self.gpu.append(g); self.pot.append(p)
            except Exception:
                pass
            act = leer_cpu()
            if act[1] > prev[1]:
                self.cpu.append(100 * (act[0] - prev[0]) / (act[1] - prev[1]))
            prev = act
            self.ram.append(ram_usada_gib())
            time.sleep(0.5)


def prueba(url, clave, modelo, n, max_tokens, etiqueta, rondas=1):
    mon = Monitor()
    mon.start()
    res = []
    bloqueo = threading.Lock()

    def usuario(i):
        for k in range(rondas):
            r = consulta(url, clave, modelo, PREGUNTAS[(i + k) % len(PREGUNTAS)], max_tokens)
            with bloqueo:
                res.append(r)

    hilos = [threading.Thread(target=usuario, args=(i,)) for i in range(n)]
    t0 = time.perf_counter()
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    dur = time.perf_counter() - t0
    mon.parar.set()
    mon.join()
    ok = [r for r in res if not r["error"]]
    ttft = [r["ttft"] for r in ok if r["ttft"] is not None]
    tot = [r["total"] for r in ok]
    trozos = sum(r["trozos"] for r in ok)
    red = lambda x, d=2: round(x, d)
    return {
        "fecha": datetime.now().isoformat(timespec="seconds"), "etiqueta": etiqueta, "modelo": modelo,
        "modelo_real": ok[0]["modelo_real"] if ok else "", "motor": ok[0]["motor"] if ok else "",
        "usuarios": n, "rondas": rondas, "peticiones": len(res), "errores": len(res) - len(ok), "max_tokens": max_tokens,
        "ttft_mediana_s": red(statistics.median(ttft)) if ttft else "", "ttft_max_s": red(max(ttft)) if ttft else "",
        "total_mediana_s": red(statistics.median(tot)) if tot else "", "total_max_s": red(max(tot)) if tot else "",
        "duracion_s": red(dur), "tokens_aprox": trozos, "tok_s_agregado": red(trozos / dur, 1) if dur else "",
        "vram_max_mib": int(max(mon.vram)) if mon.vram else "", "gpu_media_pct": int(statistics.mean(mon.gpu)) if mon.gpu else "",
        "potencia_max_w": red(max(mon.pot), 1) if mon.pot else "", "cpu_media_pct": red(statistics.mean(mon.cpu), 1) if mon.cpu else "",
        "ram_max_gib": red(max(mon.ram)) if mon.ram else "",
        "detalle_errores": ";".join(sorted({r["error"] for r in res if r["error"]})),
    }


def main():
    ap = argparse.ArgumentParser(description="Prueba de carga de Coriot_IA")
    ap.add_argument("--url", default="http://127.0.0.1:8000/v1/chat/completions")
    ap.add_argument("--modelos", nargs="+", default=["auto"])
    ap.add_argument("--usuarios", nargs="+", type=int, default=[1])
    ap.add_argument("--max-tokens", type=int, default=400)
    ap.add_argument("--rondas", type=int, default=1, help="preguntas seguidas por cada usuario")
    ap.add_argument("--etiqueta", default="")
    ap.add_argument("--salida", default=os.path.expanduser("~/coriot_ia/docs/pruebas_carga.csv"))
    ap.add_argument("--sin-calentar", action="store_true", help="no hacer la consulta previa de calentamiento")
    a = ap.parse_args()
    clave = os.environ.get("CORIOT_CLAVE") or getpass.getpass("Clave de API: ")
    filas = []
    for modelo in a.modelos:
        if not a.sin_calentar:
            c = consulta(a.url, clave, modelo, "hola", 5)
            print(f"[{modelo}] calentamiento: {c['total']:.1f} s" + (f"  ERROR: {c['error']}" if c["error"] else ""))
        for n in a.usuarios:
            f = prueba(a.url, clave, modelo, n, a.max_tokens, a.etiqueta, a.rondas)
            filas.append(f)
            print(f"[{modelo} -> {f['modelo_real'] or '?'} / {f['motor'] or '?'}] {n} usuario(s) x {a.rondas} ronda(s): errores={f['errores']}/{f['peticiones']}  "
                  f"primer token mediana={f['ttft_mediana_s']} s (máx {f['ttft_max_s']})  total mediana={f['total_mediana_s']} s "
                  f"(máx {f['total_max_s']})  ~{f['tok_s_agregado']} tok/s agregados  VRAM máx={f['vram_max_mib']} MiB  "
                  f"GPU media={f['gpu_media_pct']} %  CPU media={f['cpu_media_pct']} %  RAM máx={f['ram_max_gib']} GiB"
                  + (f"  [{f['detalle_errores']}]" if f["detalle_errores"] else ""))
    nuevo = not os.path.exists(a.salida)
    with open(a.salida, "a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(filas[0].keys()))
        if nuevo:
            w.writeheader()
        w.writerows(filas)
    print(f"{len(filas)} fila(s) añadidas a {a.salida}")


if __name__ == "__main__":
    main()
