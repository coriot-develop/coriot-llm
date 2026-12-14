#!/usr/bin/env python3
"""Bloque H: prueba de fallo. Detiene motores y servicios a propósito y comprueba que la API reacciona bien
y que todo se recupera. Necesita sudo (systemctl y docker), por eso va aparte y en primer plano.

Uso:  sudo -v && python3 h_fallo.py
Pase lo que pase, al final vuelve a arrancar Ollama, LM Studio, la base de datos y la API, guarda el registro
de la API de toda la evaluación y empaqueta los resultados en ~/resultados_eval_<fecha>.tgz.
"""
import json
import os
import signal
import subprocess
import sys
import tarfile
import threading
import time
from datetime import datetime
from pathlib import Path

import comun as c

SIMULAR = os.getenv("EVAL_SIMULAR") == "1"    # solo para probar el script: imprime los comandos sin ejecutarlos
COMPOSE = ["sudo", "-n", "docker", "compose", "-f", str(c.CORIOT / "compose" / "docker-compose.yml")]
LMS = str(Path.home() / ".lmstudio" / "bin" / "lms")
PREGUNTA = [{"role": "user", "content": "Explica en una frase qué es un controlador PID."}]
LARGA = [{"role": "user", "content": "Escribe un texto de unas 800 palabras sobre la historia de los microcontroladores."}]
_refresco = threading.Event()


def ultima_carpeta():
    if os.getenv("EVAL_SALIDA"):
        return Path(os.environ["EVAL_SALIDA"])
    candidatas = sorted((c.DATOS / "evaluacion").glob("integral_*"))
    if not candidatas:
        sys.exit("No encuentro la carpeta de la evaluación (data/evaluacion/integral_*). ¿Se ejecutó lanzar.sh?")
    os.environ["EVAL_SALIDA"] = str(candidatas[-1])
    return candidatas[-1]


def sh(args, timeout=120, como_usuario=False):
    """Ejecuta un comando y devuelve (código, salida). En simulación solo lo anota."""
    texto = " ".join(args)
    if SIMULAR:
        c.log(f"    (simulado) $ {texto}")
        _simular(texto)
        return 0, ""
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        salida = (p.stdout + p.stderr).strip()
        c.log(f"    $ {texto}  → código {p.returncode}" + (f"  {salida[-200:]}" if p.returncode and salida else ""))
        return p.returncode, salida
    except Exception as e:
        c.log(f"    $ {texto}  → {type(e).__name__}: {e}")
        return -1, str(e)


def _simular(texto):
    """Solo en pruebas (EVAL_SIMULAR=1): traduce el comando a un cambio de estado de la API falsa."""
    cambios = {"server stop": {"lmstudio": "caido"}, "restart lmstudio": {"lmstudio": "ok"},
               "stop ollama": {"ollama": "caido"}, "start ollama": {"ollama": "ok"},
               "stop rag-db": {"bd": False}, "start rag-db": {"bd": True}, "up -d": {"bd": True}}
    for clave, cambio in cambios.items():
        if clave in texto:
            import urllib.request
            urllib.request.urlopen(urllib.request.Request(c.API + "/_estado", json.dumps(cambio).encode(),
                                                          {"Content-Type": "application/json"}), timeout=5).read()


def refrescar_sudo():
    """Mantiene vivo el permiso de sudo mientras dura la prueba."""
    while not _refresco.wait(60):
        subprocess.run(["sudo", "-n", "-v"], capture_output=True)


def esperar_salud(campo, valor, maximo=90):
    """Espera hasta que /health tenga campo == valor. Devuelve los segundos que tardó, o None."""
    t0 = time.time()
    maximo = maximo / 30 if SIMULAR else maximo
    while time.time() - t0 < maximo:
        if c.salud().get(campo) == valor:
            return round(time.time() - t0, 1)
        time.sleep(1 if not SIMULAR else 0.05)
    return None


def caso(nombre, ok, detalle, r=None):
    fila = {"bloque": "H", "caso": nombre, "ok": ok, "detalle": detalle}
    if r:
        fila.update({k: r[k] for k in ("estado", "modelo_real", "motor", "perfil", "primera", "total", "error")})
        fila["texto"] = (r.get("texto") or "")[:400]
    c.guardar_jsonl("h_fallo.jsonl", [fila])
    c.log(f"  {'ok   ' if ok else 'FALLO'} {nombre}: {detalle}")


def pedir(clave, modelo="auto", mensajes=PREGUNTA, **kw):
    return c.chat(clave, modelo, mensajes, timeout=300, **kw)


# ---------------------------------------------------------------- pasos

def detener_lmstudio():
    sh([LMS, "server", "stop"], timeout=60)
    if esperar_salud("lmstudio", "caido", 20) is None:
        sh(["sudo", "-n", "systemctl", "stop", "lmstudio"])
    return esperar_salud("lmstudio", "caido", 30)


def arrancar_lmstudio():
    sh(["sudo", "-n", "systemctl", "restart", "lmstudio"], timeout=180)
    t = esperar_salud("lmstudio", "ok", 90)
    if t is None:
        sh([LMS, "server", "start"], timeout=120)
        t = esperar_salud("lmstudio", "ok", 60)
    return t


def h1_h2(clave):
    c.log("H1 · LM Studio detenido")
    t = detener_lmstudio()
    caso("H1 LM Studio se detiene", t is not None, f"health marca lmstudio caído en {t} s")
    r = pedir(clave)
    caso("H1 auto sigue funcionando", r["estado"] == 200 and not r["error"], f"{r['estado']} con {r['modelo_real']} ({r['motor']})", r)
    r = pedir(clave, "qwen/qwen3.5-9b")
    caso("H1 pedir el modelo de LM Studio da un error claro", r["estado"] in (404, 502, 503), f"{r['estado']}: {r['error']}", r)

    c.log("H2 · LM Studio arranca de nuevo")
    t = arrancar_lmstudio()
    caso("H2 LM Studio vuelve", t is not None, f"health ok en {t} s, sin reiniciar la API")
    r = pedir(clave, "qwen/qwen3.5-9b")
    caso("H2 el modelo de LM Studio responde", r["estado"] == 200 and not r["error"], f"{r['estado']} en {r['total']:.1f} s", r)


def h3_h5(clave):
    c.log("H3 · Ollama detenido")
    sh(["sudo", "-n", "systemctl", "stop", "ollama"])
    t = esperar_salud("ollama", "caido", 30)
    caso("H3 Ollama se detiene", t is not None, f"health marca ollama caído en {t} s")
    r = pedir(clave)
    caso("H3 auto pasa a LM Studio", r["estado"] == 200 and r["motor"] == "lmstudio",
         f"{r['estado']} con {r['modelo_real']} ({r['motor']}) en {r['total']:.1f} s", r)
    r = pedir(clave, "auto:analisis")
    caso("H3 auto:analisis pasa a LM Studio", r["estado"] == 200 and r["motor"] == "lmstudio",
         f"{r['estado']} con {r['modelo_real']} ({r['motor']})", r)
    r = pedir(clave, "coriot-documentos", [{"role": "user", "content": "¿Qué sensor mide el giro de la bomba en el dosificador de agua?"}])
    caso("H3 coriot-documentos da 503 (embeddings en Ollama)", r["estado"] == 503, f"{r['estado']}: {r['error']}", r)
    r = pedir(clave, "auto", [{"role": "user", "content": c.con_imagenes("¿Qué ves?", ["img1_conexiones"])}])
    caso("H3 auto con imagen da un error claro (vision solo usa Ollama)", r["estado"] in (502, 503), f"{r['estado']}: {r['error']}", r)

    c.log("H5 · Ollama arranca de nuevo")
    sh(["sudo", "-n", "systemctl", "start", "ollama"])
    t = esperar_salud("ollama", "ok", 60)
    caso("H5 Ollama vuelve", t is not None, f"health ok en {t} s")
    r = pedir(clave)
    caso("H5 auto vuelve a gemma4:12b", r["estado"] == 200 and r["modelo_real"] == "gemma4:12b",
         f"{r['estado']} con {r['modelo_real']} en {r['total']:.1f} s (incluye cargar el modelo)", r)


def h4(clave):
    c.log("H4 · Ollama se cae a mitad de una respuesta")
    pedir(clave)                                         # gemma ya cargada en la GPU
    resultado = {}
    hilo = threading.Thread(target=lambda: resultado.update(pedir(clave, "gemma4:12b", LARGA)))
    hilo.start()
    time.sleep(6 if not SIMULAR else 0.2)
    t_corte = time.time()
    sh(["sudo", "-n", "systemctl", "stop", "ollama"])
    hilo.join(timeout=180)
    colgado = hilo.is_alive()
    tras_corte = round(time.time() - t_corte, 1)
    r = resultado or {"estado": None, "error": "sin respuesta", "texto": "", "total": 0, "primera": None,
                      "modelo_real": None, "motor": None, "perfil": None}
    termino_bien = bool(r.get("error")) and not colgado
    detalle = (f"el usuario recibió: «{r['error']}» {tras_corte} s después del corte, con {len(r.get('texto') or '')} caracteres ya mostrados"
               if termino_bien else ("la respuesta quedó colgada" if colgado else "la respuesta terminó antes del corte (no concluyente)"))
    caso("H4 la respuesta cortada termina con un mensaje de error", termino_bien, detalle, r)
    estado, _, _ = c.get("/health")
    caso("H4 la API sigue atendiendo", estado == 200, f"/health respondió {estado}")
    sh(["sudo", "-n", "systemctl", "start", "ollama"])
    t = esperar_salud("ollama", "ok", 60)
    r = pedir(clave)
    caso("H4 todo vuelve tras arrancar Ollama", r["estado"] == 200 and r["modelo_real"] == "gemma4:12b",
         f"Ollama ok en {t} s; {r['estado']} con {r['modelo_real']}", r)


def h6_h7(clave):
    c.log("H6 · base de datos detenida")
    sh(COMPOSE + ["stop", "rag-db"])
    r = pedir(clave, "coriot-documentos", [{"role": "user", "content": "¿Qué sensor mide el giro de la bomba en el dosificador de agua?"}])
    caso("H6 coriot-documentos da 503", r["estado"] == 503, f"{r['estado']}: {r['error']} en {r['total']:.1f} s", r)
    r = pedir(clave)
    caso("H6 el chat normal no se ve afectado", r["estado"] == 200 and not r["error"], f"{r['estado']} con {r['modelo_real']}", r)

    c.log("H7 · base de datos arranca de nuevo")
    sh(COMPOSE + ["start", "rag-db"])
    t0 = time.time()
    ok, intentos, r = False, 0, {}
    while time.time() - t0 < 120:
        intentos += 1
        r = pedir(clave, "coriot-documentos", [{"role": "user", "content": "¿Qué sensor mide el giro de la bomba en el dosificador de agua?"}])
        if r["estado"] == 200 and "AS5600" in (r["texto"] or ""):
            ok = True
            break
        time.sleep(5 if not SIMULAR else 0.05)
    caso("H7 coriot-documentos vuelve sin reiniciar la API", ok,
         f"respondió bien a los {round(time.time() - t0, 1)} s ({intentos} intento(s))" if ok else f"sigue fallando: {r.get('estado')} {r.get('error')}", r)


def h8(clave):
    c.log("H8 · reinicio de la API con 3 usuarios activos")
    pedir(clave)
    resultados, hilos = [], []
    for _ in range(3):
        h = threading.Thread(target=lambda: resultados.append(pedir(clave, "gemma4:12b", LARGA)))
        h.start()
        hilos.append(h)
    time.sleep(5 if not SIMULAR else 0.2)
    t0 = time.time()
    sh(COMPOSE + ["restart", "api"], timeout=180)
    for h in hilos:
        h.join(timeout=180)
    colgados = sum(h.is_alive() for h in hilos)
    t = esperar_salud("api", "ok", 120)
    caidas = sum(1 for r in resultados if r["error"])
    caso("H8 los usuarios en curso reciben un error (no se cuelgan)", colgados == 0,
         f"{caidas} de 3 cortadas con error, {colgados} colgadas: " + "; ".join(r["error"][:80] for r in resultados if r["error"]))
    caso("H8 la API vuelve sola", t is not None, f"health ok {round(time.time() - t0, 1)} s después de pedir el reinicio")
    r = pedir(clave)
    caso("H8 responde con normalidad tras el reinicio", r["estado"] == 200 and not r["error"], f"{r['estado']} con {r['modelo_real']}", r)


# ---------------------------------------------------------------- final

def asegurar_todo_arriba():
    c.log("Comprobación final: todo arriba")
    sh(["sudo", "-n", "systemctl", "start", "ollama"])
    sh(COMPOSE + ["up", "-d", "rag-db", "api"], timeout=300)
    if esperar_salud("lmstudio", "ok", 15) is None:
        arrancar_lmstudio()
    esperar_salud("api", "ok", 120)
    esperar_salud("ollama", "ok", 60)
    final = c.salud()
    c.log(f"health final: {final}")
    return final


def guardar_registro_api():
    try:
        inicio = json.loads((c.carpeta_resultados() / "sistema_inicio.json").read_text())["fecha"]
    except Exception:
        inicio = (datetime.now().replace(microsecond=0)).isoformat()
    codigo, salida = sh(COMPOSE + ["logs", "--no-color", "--since", inicio, "api"], timeout=300)
    if not SIMULAR:
        (c.carpeta_resultados() / "api.log").write_text(salida, encoding="utf-8")
        _, sal_ing = sh(COMPOSE + ["logs", "--no-color", "--since", inicio, "ingesta"], timeout=120)
        (c.carpeta_resultados() / "ingesta.log").write_text(sal_ing, encoding="utf-8")


def empaquetar():
    carpeta = c.carpeta_resultados()
    destino = Path.home() / f"resultados_eval_{carpeta.name.replace('integral_', '')}.tgz"
    with tarfile.open(destino, "w:gz") as t:
        t.add(carpeta, arcname=carpeta.name)
    return destino


def main():
    carpeta = ultima_carpeta()
    for senal in (signal.SIGTERM, signal.SIGHUP):   # SIGHUP: se cortó la sesión SSH → igualmente levanta todo
        signal.signal(senal, lambda s, f: (_ for _ in ()).throw(SystemExit(f"señal {s}")))
    c.log(f"=== Bloque H: prueba de fallo · resultados en {carpeta} ===")
    if not SIMULAR and subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode != 0:
        sys.exit("sudo pide contraseña: ejecuta primero «sudo -v» y luego este script (sudo -v && python3 h_fallo.py)")
    threading.Thread(target=refrescar_sudo, daemon=True).start()
    _, servicio = sh(["systemctl", "cat", "lmstudio"], timeout=20)
    (carpeta / "lmstudio_servicio.txt").write_text(servicio, encoding="utf-8")
    c.borrar_claves()
    clave = c.crear_claves(["fallo"])["fallo"]
    c.marca("H", "inicio")
    final = {}
    try:
        inicial = c.salud()
        c.log(f"health inicial: {inicial}")
        if inicial != {"api": "ok", "ollama": "ok", "lmstudio": "ok"}:
            c.log("Aviso: no todo estaba arriba al empezar")
        for paso in (h1_h2, h3_h5, h4, h6_h7, h8):
            try:
                paso(clave)
            except Exception as e:
                caso(f"{paso.__name__} terminó con una excepción", False, f"{type(e).__name__}: {e}")
    finally:
        c.marca("H", "fin")
        try:
            final = asegurar_todo_arriba()
        finally:
            n = c.borrar_claves()
            c.log(f"Claves temporales borradas: {n}")
            guardar_registro_api()
            _refresco.set()
            c.guardar_json("h_estado_final.json", {"health_final": final, "fecha": datetime.now().isoformat(timespec="seconds")})
            destino = empaquetar()
            c.log(f"Resultados empaquetados en {destino}")
            if final != {"api": "ok", "ollama": "ok", "lmstudio": "ok"}:
                c.log("ATENCIÓN: no todo quedó arriba; revisa el health final de arriba.")


if __name__ == "__main__":
    main()
