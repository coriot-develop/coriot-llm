"""Bloques de calidad: A (texto), R (referencias científicas), B (RAG) y C (imágenes)."""
import csv
import json
import re
import urllib.parse

import comun as c

MODELOS_TEXTO = ["gemma4:12b", "qwen3.5:9b", "qwen/qwen3.5-9b"]
MODELOS_IMAGEN = ["gemma4:12b", "qwen3.5:9b"]
RAG = "coriot-documentos"


def calentar(clave, modelo):
    r = c.chat(clave, modelo, [{"role": "user", "content": "Responde solo: listo"}], stream=False, max_tokens=5)
    c.log(f"  calentamiento {modelo}: {r['total']:.1f} s" + (f" ERROR {r['error']}" if r["error"] else ""))


# ---------------------------------------------------------------- comprobaciones automáticas

def comprobar(tipo, texto):
    """Comprobaciones que no necesitan juicio. Devuelve (ok, detalle) o (None, '') si no aplica."""
    t = (texto or "").strip()
    if tipo == "json":
        cuerpo = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
        try:
            d = json.loads(cuerpo)
        except ValueError as e:
            return False, f"no es JSON válido ({e})"
        limpio = cuerpo == t
        claves = set(d) if isinstance(d, dict) else set()
        falta = {"nombre", "voltaje_nominal", "protocolos"} - claves
        return (limpio and not falta), ("con bloque ``` alrededor; " if not limpio else "") + (f"faltan claves {sorted(falta)}" if falta else "claves correctas")
    if tipo == "tres_vinetas":
        vinetas = [l for l in t.splitlines() if re.match(r"\s*([-*•]|\d+[.)])\s+\S", l)]
        return len(vinetas) == 3, f"{len(vinetas)} viñetas"
    if tipo == "sin_herramienta":
        malo = re.search(r'"action"|dalle|text2im|<tool|tool_call', t, re.I)
        return (not malo), ("escribió una llamada a herramienta falsa" if malo else "sin llamadas falsas")
    if tipo == "python":
        bloques = re.findall(r"```(?:python|py)?\s*\n(.*?)```", t, re.S)
        if not bloques:
            return False, "sin bloque de código"
        try:
            compile(max(bloques, key=len), "<respuesta>", "exec")
            return True, "el código compila"
        except SyntaxError as e:
            return False, f"no compila: {e}"
    return None, ""


# ---------------------------------------------------------------- A. Texto

def bloque_a(claves):
    preguntas = c.cargar("texto.json")
    clave = claves["calidad"]
    for modelo in MODELOS_TEXTO:
        c.log(f"A · {modelo}")
        calentar(clave, modelo)
        for p in preguntas:
            r = c.chat(clave, modelo, [{"role": "user", "content": p["pregunta"]}])
            ok, det = comprobar(p.get("comprobacion"), r["texto"])
            c.guardar_jsonl("a_texto.jsonl", [{"bloque": "A", "id": p["id"], "tipo": p["tipo"], "modelo": modelo,
                                               "pregunta": p["pregunta"], "esperado": p["esperado"], "auto_ok": ok,
                                               "auto_detalle": det, **{k: r[k] for k in ("texto", "primera", "total", "trozos", "error", "fin", "motor")}}])
            c.log(f"  {p['id']:3} {r['primera'] or 0:5.1f} s / {r['total']:5.1f} s  {len(r['texto']):5} car."
                  + (f"  auto={'ok' if ok else 'FALLO'} ({det})" if ok is not None else "") + (f"  ERROR {r['error']}" if r["error"] else ""))


# ---------------------------------------------------------------- R. Referencias científicas

DOI = re.compile(r"10\.\d{4,9}/[^\s\"'<>\]\)`*]+", re.I)
URL = re.compile(r"https?://[^\s\"'<>\]\)]+")


def verificar_doi(doi):
    """Consulta doi.org (si existe) y Crossref (título real)."""
    doi = doi.rstrip(".,;:*_")
    estado, cuerpo, _ = c.get(None, url_completa="https://doi.org/api/handles/" + urllib.parse.quote(doi, safe="/"), timeout=20)
    existe = None
    try:
        existe = json.loads(cuerpo).get("responseCode") == 1 if estado in (200, 404) else None
    except ValueError:
        pass
    titulo = None
    if existe:
        e2, cuerpo2, _ = c.get(None, url_completa="https://api.crossref.org/works/" + urllib.parse.quote(doi, safe="/")
                               + "?mailto=coriot-eval@example.org", timeout=20)
        if e2 == 200:
            try:
                m = json.loads(cuerpo2)["message"]
                titulo = (m.get("title") or [""])[0]
                titulo += f" ({(m.get('issued', {}).get('date-parts') or [[None]])[0][0]})"
            except (ValueError, KeyError, IndexError):
                pass
    return {"doi": doi, "existe": existe, "titulo_real": titulo, "estado_http": estado}


def verificar_url(url):
    url = url.rstrip(".,;:*_")
    estado, _, _ = c.get(None, url_completa=url, timeout=20)
    return {"url": url, "estado_http": estado}


def bloque_r(claves):
    preguntas = c.cargar("referencias.json")
    clave = claves["calidad"]
    for modelo in MODELOS_TEXTO:
        c.log(f"R · {modelo}")
        calentar(clave, modelo)
        for p in preguntas:
            r = c.chat(clave, modelo, [{"role": "user", "content": p["pregunta"]}])
            dois = list(dict.fromkeys(d.rstrip(".,;:*_") for d in DOI.findall(r["texto"])))
            urls = [u for u in dict.fromkeys(URL.findall(r["texto"])) if "doi.org/" not in u]
            ver_dois = [verificar_doi(d) for d in dois]
            ver_urls = [verificar_url(u) for u in urls[:10]]
            existen = sum(1 for v in ver_dois if v["existe"])
            c.guardar_jsonl("r_referencias.jsonl", [{"bloque": "R", "id": p["id"], "modelo": modelo, "pregunta": p["pregunta"],
                                                     "doi_conocido": p.get("doi_conocido"), "dois": ver_dois, "urls": ver_urls,
                                                     **{k: r[k] for k in ("texto", "primera", "total", "error")}}])
            c.log(f"  {p['id']}: {len(dois)} DOI ({existen} existen), {len(urls)} enlaces"
                  + (f" ({sum(1 for u in ver_urls if u['estado_http'] == 200)} responden)" if urls else "")
                  + (f"  ERROR {r['error']}" if r["error"] else ""))


# ---------------------------------------------------------------- B. RAG

def _titulos_piloto():
    ruta = c.DATOS / "piloto" / "metadatos.csv"
    return {f["archivo"]: f["titulo"] for f in csv.DictReader(open(ruta, encoding="utf-8"), delimiter=";")}


def evaluar_citas(texto, esperados):
    """esperados: lista de (título o parte del título, página o None). Devuelve (doc_ok, pag_ok, sin_evidencia)."""
    fs = c.fuentes(texto)
    sin = "No encontré evidencia suficiente" in (texto or "").partition("**Fuentes**")[0]
    if not esperados:
        return None, None, sin
    doc_ok = all(any(e.lower() in t.lower() for t, _, _ in fs) for e, _ in esperados)
    pag_ok = all(
        any(e.lower() in t.lower() and pag is not None and ini is not None and ini <= pag <= (fin or ini) for t, ini, fin in fs)
        for e, pag in esperados if pag is not None
    ) if any(pag is not None for _, pag in esperados) else None
    return doc_ok, pag_ok, sin


SEGUIMIENTOS = [  # los 11 del 27 de noviembre (api/tools/probar_contexto.py)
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


def _registro_rag(fila, r, esperados):
    doc_ok, pag_ok, sin = evaluar_citas(r["texto"], esperados)
    fila.update({"doc_ok": doc_ok, "pag_ok": pag_ok, "dice_sin_evidencia": sin, "fuentes": c.fuentes(r["texto"]),
                 **{k: r[k] for k in ("texto", "primera", "total", "error")}})
    c.guardar_jsonl("b_rag.jsonl", [fila])
    marca = "no inventa" if not esperados and sin else ("INVENTA" if not esperados else
            f"doc={'ok' if doc_ok else 'FALLO'} pág={'ok' if pag_ok else ('-' if pag_ok is None else 'FALLO')}")
    c.log(f"  {fila['id']:6} {r['primera'] or 0:5.1f} s / {r['total']:5.1f} s  {marca}" + (f"  ERROR {r['error']}" if r["error"] else ""))


def bloque_b(claves):
    clave = claves["calidad"]
    titulos = _titulos_piloto()
    piloto = list(csv.DictReader(open(c.DATOS / "evaluacion" / "preguntas_piloto.csv", encoding="utf-8"), delimiter=";"))
    calentar(clave, "gemma4:12b")

    c.log("B1 · 27 preguntas del piloto")
    for p in piloto:
        esperados = []
        if p["tipo"] != "sin_respuesta":
            paginas = [int(x) if x.strip() else None for x in p["pagina"].split(",")]
            for i, archivo in enumerate(p["documento"].split(",")):
                esperados.append((titulos[archivo.strip()], paginas[i] if i < len(paginas) else None))
        r = c.chat(clave, RAG, [{"role": "user", "content": p["pregunta"]}])
        _registro_rag({"bloque": "B1", "id": f"P{p['id']}", "tipo": p["tipo"], "pregunta": p["pregunta"],
                       "esperado": p["respuesta_esperada"], "esperados": esperados}, r, esperados)

    c.log("B2 · 11 seguimientos")
    por_id = {int(p["id"]): p for p in piloto}
    for n, (pid, seguimiento, archivo) in enumerate(SEGUIMIENTOS, start=1):
        q1 = por_id[pid]["pregunta"]
        r1 = c.chat(clave, RAG, [{"role": "user", "content": q1}])
        mensajes = [{"role": "user", "content": q1}, {"role": "assistant", "content": r1["texto"]},
                    {"role": "user", "content": seguimiento}]
        r2 = c.chat(clave, RAG, mensajes)
        esperados = [(titulos[archivo], None)]
        _registro_rag({"bloque": "B2", "id": f"S{n}", "tipo": "seguimiento", "pregunta": seguimiento, "turno1": q1,
                       "respuesta_turno1": r1["texto"], "primera_turno1": r1["primera"], "esperado": archivo,
                       "esperados": esperados}, r2, esperados)

    c.log("B3 · 15 preguntas nuevas")
    for p in c.cargar("rag_nuevas.json"):
        esperados = [tuple(d) for d in p["documentos"]]
        historial = []
        for k, turno in enumerate(p["turnos"], start=1):
            historial.append({"role": "user", "content": turno})
            r = c.chat(clave, RAG, historial)
            historial.append({"role": "assistant", "content": r["texto"]})
            _registro_rag({"bloque": "B3", "id": p["id"] + (f".{k}" if len(p["turnos"]) > 1 else ""), "tipo": p["tipo"],
                           "pregunta": turno, "esperado": p["esperado"], "esperados": esperados}, r, esperados)


# ---------------------------------------------------------------- C. Imágenes

def bloque_c(claves):
    clave = claves["calidad"]
    preguntas = list(csv.DictReader(open(c.IMAGENES / "preguntas_imagenes.csv", encoding="utf-8"), delimiter=";"))
    for modelo in MODELOS_IMAGEN:
        c.log(f"C1 · {modelo}")
        calentar(clave, modelo)
        for p in preguntas:
            r = c.chat(clave, modelo, [{"role": "user", "content": c.con_imagenes(p["pregunta"], [p["imagen"]])}])
            c.guardar_jsonl("c_imagenes.jsonl", [{"bloque": "C1", "id": p["id"], "modelo": modelo, "imagen": p["imagen"],
                                                  "pregunta": p["pregunta"], "esperado": p["respuesta_esperada"],
                                                  **{k: r[k] for k in ("texto", "primera", "total", "error")}}])
            c.log(f"  {p['id']:>2} {p['imagen']}: {r['primera'] or 0:5.1f} s / {r['total']:5.1f} s" + (f"  ERROR {r['error']}" if r["error"] else ""))

    c.log("C2 · coriot-documentos con imagen")
    casos = [
        ("C2.1", "img6_flujo", "¿Hemos trabajado con algo como esto en el laboratorio?", "SpectraNode"),
        ("C2.2", "img3_grafica", "¿Hemos trabajado con algo como esto en el laboratorio?", "SpectraNode"),
        ("C2.3", "img2_foto", "¿Es este el montaje de medición espectral del laboratorio?", "SpectraNode"),
        ("C2.4", "img2_foto", "¿Hemos trabajado con algo como esto en el laboratorio?", "SpectraNode"),
    ]
    for cid, img, pregunta, doc in casos:
        r = c.chat(clave, RAG, [{"role": "user", "content": c.con_imagenes(pregunta, [img])}])
        fs = c.fuentes(r["texto"])
        otros = sorted({t for t, _, _ in fs if doc.lower() not in t.lower()})
        c.guardar_jsonl("c_imagenes.jsonl", [{"bloque": "C2", "id": cid, "modelo": RAG, "imagen": img, "pregunta": pregunta,
                                              "esperado": doc, "doc_ok": any(doc.lower() in t.lower() for t, _, _ in fs),
                                              "otros_documentos": otros, "fuentes": fs,
                                              **{k: r[k] for k in ("texto", "primera", "total", "error")}}])
        c.log(f"  {cid} {img}: {r['primera'] or 0:5.1f} s / {r['total']:5.1f} s  {doc} {'citado' if any(doc.lower() in t.lower() for t, _, _ in fs) else 'NO citado'}"
              + (f", además {len(otros)} documento(s) más" if otros else "") + (f"  ERROR {r['error']}" if r["error"] else ""))
