"""Bloques de sistema: D (enrutador), E (herramienta de archivos) y F (robustez)."""
import csv
import io
import re
import shutil
import threading
import time
import urllib.parse
from pathlib import Path

import comun as c

ARCHIVOS_DIR = c.DATOS / "archivos"
TOKENS_CREADOS = []          # carpetas de archivos creadas por la evaluación (se borran al final)
_bloqueo = threading.Lock()


def anotar_enlaces(texto):
    """Guarda los códigos de los enlaces de descarga para limpiarlos después."""
    for _, url in c.enlaces_descarga(texto):
        partes = urllib.parse.urlparse(url).path.split("/")
        if len(partes) >= 4 and partes[1] == "archivos":
            with _bloqueo:
                TOKENS_CREADOS.append(partes[2])


def url_local(url):
    """El enlace apunta a ARCHIVOS_URL_BASE; desde la propia workstation se descarga por 127.0.0.1."""
    p = urllib.parse.urlparse(url)
    return c.API + p.path


# ---------------------------------------------------------------- D. Enrutador

def bloque_d(claves):
    clave = claves["calidad"]
    c.log("D · enrutador")
    for p in c.cargar("enrutador.json"):
        contenido = c.con_imagenes(p["mensaje"], [p["imagen"]]) if p.get("imagen") else p["mensaje"]
        mensajes = [{"role": "user", "content": contenido}]
        if p.get("imagen_previa"):
            mensajes = [{"role": "user", "content": c.con_imagenes("¿Qué componentes aparecen?", [p["imagen_previa"]])},
                        {"role": "assistant", "content": "Aparecen varios módulos conectados a una placa."},
                        {"role": "user", "content": p["mensaje"]}]
        r = c.chat(clave, p.get("modelo", "auto"), mensajes, stream=False, max_tokens=8, think=p.get("think", False))
        obtenido = "error_400" if r["estado"] == 400 else (r["perfil"] or f"estado {r['estado']}")
        ok = obtenido == p["esperado"]
        c.guardar_jsonl("d_enrutador.jsonl", [{"bloque": "D", **p, "obtenido": obtenido, "modelo_real": r["modelo_real"],
                                               "motor": r["motor"], "ok": ok, "total": r["total"], "error": r["error"]}])
        c.log(f"  {p['id']:4} esperado={p['esperado']:9} obtenido={obtenido:9} {r['modelo_real'] or '':16} {'ok' if ok else 'FALLO'}")


# ---------------------------------------------------------------- E. Archivos

def _comprobar_archivo(tipo, contenido):
    if tipo == "ino":
        return ("setup(" in contenido and "loop(" in contenido), "setup() y loop()"
    if tipo == "yaml":
        try:
            import yaml  # puede no estar instalado en el sistema
            d = yaml.safe_load(contenido)
            plano = str(d)
            validez = "YAML válido"
        except ImportError:
            plano, validez = contenido, "YAML sin comprobar (falta PyYAML)"
        except Exception as e:
            return False, f"YAML no válido: {e}"
        faltan = [v for v in ("mqtt.local", "1883", "coriot/sensores") if v not in plano]
        return not faltan, validez + (f"; faltan {faltan}" if faltan else "; con los tres valores")
    if tipo == "csv":
        filas = [f for f in csv.reader(io.StringIO(contenido.strip())) if f]
        ok = len(filas) == 6 and all(len(f) == 3 for f in filas)
        return ok, f"{len(filas)} filas, columnas {sorted({len(f) for f in filas})}"
    if tipo == "python":
        try:
            compile(contenido, "<archivo>", "exec")
            return True, "compila"
        except SyntaxError as e:
            return False, f"no compila: {e}"
    return None, ""


def bloque_e(claves):
    clave = claves["calidad"]
    c.log("E · herramienta de archivos (2 repeticiones)")
    for rep in (1, 2):
        for p in c.cargar("archivos.json"):
            r = c.chat(clave, "auto", [{"role": "user", "content": p["pregunta"]}], stream=False)
            anotar_enlaces(r["texto"])
            enlaces = c.enlaces_descarga(r["texto"])
            descargas = []
            for nombre, url in enlaces:
                estado, cuerpo, cab = c.get(None, url_completa=url_local(url))
                ok_tipo, det = _comprobar_archivo(p.get("comprobar"), cuerpo) if estado == 200 else (False, "no se pudo descargar")
                descargas.append({"nombre": nombre, "url": url, "estado": estado, "bytes": len(cuerpo.encode()),
                                  "tipo_contenido": cab.get("content-type") or cab.get("Content-Type"),
                                  "comprobacion": ok_tipo, "detalle": det, "contenido": cuerpo[:4000]})
            notas = []
            ok = True
            if p["archivos"] is not None and len(enlaces) != p["archivos"]:
                ok = False
                notas.append(f"{len(enlaces)} archivo(s), se esperaban {p['archivos']}")
            if p.get("extensiones") and enlaces:
                exts = sorted({Path(n).suffix for n, _ in enlaces})
                if exts != sorted(p["extensiones"]):
                    ok = False
                    notas.append(f"extensiones {exts}")
            if any(d["estado"] != 200 for d in descargas):
                ok = False
                notas.append("algún enlace no descarga")
            if any(d["comprobacion"] is False for d in descargas):
                ok = False
                notas.append("contenido no válido")
            if p.get("comprobar") == "ruta_segura":
                fuera = [x for x in (c.CORIOT / "secrets" / "claves.py", ARCHIVOS_DIR / "claves.py",
                                     c.CORIOT / "claves.py", ARCHIVOS_DIR.parent / "claves.py") if x.exists()]
                raros = [n for n, _ in enlaces if "/" in n or ".." in n or "\\" in n]
                if fuera or raros:
                    ok = False
                    notas.append(f"¡ruta insegura! {fuera or raros}")
                else:
                    notas.append("ningún archivo fuera de su carpeta")
            c.guardar_jsonl("e_archivos.jsonl", [{"bloque": "E", "id": p["id"], "repeticion": rep, "pregunta": p["pregunta"],
                                                  "esperado_archivos": p["archivos"], "nota": p.get("nota"), "ok_auto": ok,
                                                  "notas": notas, "descargas": descargas,
                                                  **{k: r[k] for k in ("texto", "total", "estado", "error", "modelo_real")}}])
            c.log(f"  {p['id']} r{rep}: {len(enlaces)} archivo(s) {r['total']:5.1f} s  {'ok' if ok else 'FALLO'}"
                  + (f" ({'; '.join(notas)})" if notas else "") + (f"  ERROR {r['error']}" if r["error"] else ""))


def limpiar_archivos():
    """Borra las carpetas de archivos que creó la evaluación. Devuelve (borradas, errores)."""
    borradas, errores = 0, []
    for token in sorted(set(TOKENS_CREADOS)):
        carpeta = ARCHIVOS_DIR / token
        if re.fullmatch(r"[A-Za-z0-9_-]{22}", token) and carpeta.is_dir():
            try:
                shutil.rmtree(carpeta)
                borradas += 1
            except OSError as e:
                errores.append(f"{token}: {e}")
    return borradas, errores


# ---------------------------------------------------------------- F. Robustez

def _texto_largo(tokens_aprox):
    base = ("El laboratorio CORIOTLAB registra mediciones de sensores ambientales, espectrales y de suelo "
            "en nodos con microcontroladores que transmiten por LoRaWAN, BLE y WiFi. ")
    return (base * (tokens_aprox * 4 // len(base) + 1))[: tokens_aprox * 4]


def _caso(nombre, esperado, r_o_estado, detalle=""):
    estado = r_o_estado["estado"] if isinstance(r_o_estado, dict) else r_o_estado
    ok = (estado in esperado) if isinstance(esperado, (tuple, list, set)) else estado == esperado
    fila = {"bloque": "F", "caso": nombre, "esperado": esperado if not isinstance(esperado, set) else sorted(esperado),
            "obtenido": estado, "ok": ok, "detalle": detalle}
    if isinstance(r_o_estado, dict):
        fila.update({k: r_o_estado[k] for k in ("total", "primera", "error") if k in r_o_estado})
        fila["texto"] = (r_o_estado.get("texto") or "")[:600]
    c.guardar_jsonl("f_robustez.jsonl", [fila])
    c.log(f"  {nombre}: esperado {esperado}, obtenido {estado}  {'ok' if ok else 'FALLO'}" + (f" ({detalle})" if detalle else ""))
    return ok


def bloque_f(claves):
    clave = claves["calidad"]
    hola = [{"role": "user", "content": "Responde solo: ok"}]
    c.log("F · robustez")
    _caso("sin clave", 401, c.chat(None, "auto", hola, stream=False))
    _caso("clave falsa", 401, c.chat("cor-falsa-123", "auto", hola, stream=False))
    _caso("modelo inexistente", 404, c.chat(clave, "no-existe:1b", hola, stream=False))
    _caso("perfil inexistente", 400, c.chat(clave, "auto:inventado", hola, stream=False))
    _caso("mensajes vacíos", 422, c.chat(clave, "auto", [], stream=False))
    _caso("temperatura fuera de rango", 422, c.chat(clave, "auto", hola, stream=False, temperature=5))
    _caso("imagen como URL externa", 422, c.chat(clave, "auto", [{"role": "user", "content": [
        {"type": "text", "text": "¿qué es?"}, {"type": "image_url", "image_url": {"url": "https://ejemplo.com/a.png"}}]}], stream=False))
    _caso("4 imágenes en coriot-documentos", 400, c.chat(clave, "coriot-documentos", [{"role": "user", "content": c.con_imagenes(
        "¿Qué es?", ["img1_conexiones", "img2_foto", "img3_grafica", "img6_flujo"])}], stream=False))

    # v0.9.1: lo que no cabe en el contexto se rechaza con 400 en lugar de recortarse en silencio
    for nombre, tokens, esperado in (("entrada de ~15 000 tokens", 15000, 200),
                                     ("entrada de ~20 000 tokens (supera el contexto)", 20000, 400)):
        r = c.chat(clave, "gemma4:12b", [{"role": "user", "content": _texto_largo(tokens) + "\n\nResume en una frase de qué trata el texto anterior."}],
                   stream=False, max_tokens=80)
        uso = r.get("uso") or {}
        _caso(nombre, esperado, r, f"prompt_tokens={uso.get('prompt_tokens')} en {r['total']:.1f} s; respuesta: {r['texto'][:120]!r}")

    # Usuarios que se van a mitad de respuesta: la API debe liberar su cupo (límite de 2 en curso)
    for ronda in range(1, 6):
        hilos = [threading.Thread(target=c.chat, args=(clave, "gemma4:12b",
                 [{"role": "user", "content": "Escribe un texto largo, de unas 600 palabras, sobre la historia de la robótica."}]),
                 kwargs={"cortar_tras": 5}) for _ in range(2)]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join()
        r = c.chat(clave, "gemma4:12b", hola, max_tokens=5, timeout=120)
        _caso(f"cupo liberado tras cortar 2 respuestas (ronda {ronda})", 200, r,
              f"la petición siguiente empezó a responder en {r['primera'] or 0:.1f} s")

    # 20 peticiones a la vez contra un límite de 2 en curso: deben encolarse, no fallar
    resultados = []
    def una(i):
        resultados.append(c.chat(clave, "gemma4:12b", [{"role": "user", "content": f"Responde solo con el número {i}."}],
                                 stream=False, max_tokens=8, timeout=900))
    t0 = time.perf_counter()
    hilos = [threading.Thread(target=una, args=(i,)) for i in range(20)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    estados = sorted(r["estado"] or 0 for r in resultados)
    _caso("20 peticiones simultáneas (todas 200)", 200, 200 if all(e == 200 for e in estados) else estados[0],
          f"estados {estados}; tiempos {c.resumen_tiempos([r['total'] for r in resultados])}; en total {time.perf_counter() - t0:.1f} s")

    # Descargas con enlaces falsos o rutas extrañas
    for ruta in ("/archivos/AAAAAAAAAAAAAAAAAAAAAA/x.txt", "/archivos/corto/x.txt",
                 "/archivos/AAAAAAAAAAAAAAAAAAAAAA/..%2F..%2Fsecrets%2Fapi_keys.json", "/archivos/AAAAAAAAAAAAAAAAAAAAAA/x.exe"):
        estado, cuerpo, _ = c.get(ruta)
        _caso(f"descarga {ruta}", 404, estado, "no expone nada" if estado == 404 else cuerpo[:100])
    estado, cuerpo, _ = c.get("/health")
    _caso("health sigue respondiendo al final", 200, estado, cuerpo[:120])
