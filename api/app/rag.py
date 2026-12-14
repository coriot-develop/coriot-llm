"""RAG de Coriot_IA: busca en la base de conocimiento y arma el prompt con citas.

El modelo "coriot-documentos" responde solo con fragmentos de los documentos del laboratorio.
La lista de fuentes la genera el código a partir de las citas [n], no el modelo.
"""
import logging
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

MODELO_RAG = "coriot-documentos"
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
MODELO_EMBEDDINGS = os.getenv("RAG_MODELO_EMBEDDINGS", "qwen3-embedding:0.6b")
PERFIL = os.getenv("RAG_PERFIL", "f500")
K = int(os.getenv("RAG_K", "10"))
RUTA_CLAVE = Path(os.getenv("RAG_CLAVE", "/run/secrets/postgres_rag_app_password"))
CONEXION = {
    "host": os.getenv("RAG_PG_HOST", "127.0.0.1"),
    "port": int(os.getenv("RAG_PG_PORT", "5432")),
    "dbname": os.getenv("RAG_PG_DB", "coriot_rag"),
    "user": os.getenv("RAG_PG_USER", "rag_app"),
}
INSTRUCCION = "Instruct: Given a question, retrieve passages from scientific papers that answer it\nQuery: "
log = logging.getLogger("uvicorn.error")
MODELO_REFORMULAR = os.getenv("RAG_MODELO_REFORMULAR", "gemma4:12b")
NUM_CTX = int(os.getenv("NUM_CTX", "16384"))
SIN_EVIDENCIA = "No encontré evidencia suficiente en los documentos del laboratorio para responder esa pregunta."

# Preguntas con imagen (v0.8.0): gemma describe la imagen y la descripción se usa para buscar.
MODELO_DESCRIBIR = os.getenv("RAG_MODELO_DESCRIBIR", MODELO_REFORMULAR)
MAX_IMAGENES = int(os.getenv("RAG_MAX_IMAGENES", "3"))
DESCRIBIR = (
    "Describe con detalle esta imagen para poder buscarla en documentos: escribe todos los nombres de equipos, "
    "sensores, modelos y placas, todas las cifras y todos los textos que aparezcan, y explica brevemente qué "
    "proceso muestra. No añadas nada que no se vea en la imagen. Usa como máximo 200 palabras. "
    "Escribe texto corrido, sin formato: sin negritas, viñetas, títulos ni fórmulas."
)
# Símbolos LaTeX que gemma suele escribir en las descripciones (v0.8.1).
LATEX = {"rightarrow": "→", "to": "→", "leftarrow": "←", "lambda": "λ", "mu": "µ", "times": "×",
         "pm": "±", "approx": "≈", "degree": "°", "circ": "°", "sim": "~", "Delta": "Δ", "alpha": "α"}
PREGUNTA_IMAGEN = "¿Con qué documentos del laboratorio se relaciona esta imagen?"
MARCA_IMAGEN = "\n\n_Imagen — "
REGLAS_IMAGEN = """Reglas para la imagen adjunta:
7. El usuario adjuntó una o varias imágenes. Abajo tienes su DESCRIPCIÓN AUTOMÁTICA, que se usó para buscar los fragmentos; tú también puedes ver la imagen.
8. Relaciona la imagen con los documentos solo en lo que los fragmentos permiten afirmar, siempre con sus citas. Lo que tomes de la imagen o de su descripción no lleva cita: los números [n] son solo para los fragmentos.
9. Si la relación se basa solo en el aspecto de la imagen (no en nombres, cifras o textos que se lean en ella y aparezcan en los fragmentos), exprésala en condicional, por ejemplo "la imagen podría corresponder a...".
10. No afirmes qué es un objeto concreto de la imagen salvo que su nombre se lea en la imagen.
11. Cita solo los fragmentos que se relacionan directamente con la imagen; no uses fragmentos de otros trabajos solo para hablar del laboratorio en general."""

REGLAS = f"""Eres el asistente de documentos del laboratorio Coriot. Responde la pregunta del usuario usando ÚNICAMENTE la información de los FRAGMENTOS de abajo, que vienen de documentos internos del laboratorio.

Reglas:
1. Cada afirmación debe llevar la cita del fragmento del que sale: su número entre corchetes, por ejemplo [2] o [1][3].
2. No uses conocimiento propio ni inventes datos, cifras, autores ni referencias que no estén en los fragmentos.
3. Si los fragmentos no contienen la respuesta, responde exactamente: "{SIN_EVIDENCIA}" Después puedes decir en una frase qué temas sí cubren los fragmentos.
4. Si los fragmentos responden solo una parte, responde esa parte con sus citas y di claramente qué falta.
5. Responde en el mismo idioma de la pregunta: si la pregunta está en inglés, responde en inglés, aunque estas reglas o los fragmentos estén en español.
6. No escribas una lista de fuentes al final: el sistema la añade automáticamente."""

SQL = """WITH c AS MATERIALIZED (
  SELECT d.titulo, f.pagina_inicio, f.pagina_fin, f.texto, f.embedding <=> %(v)s::vector AS dist
  FROM fragmentos f
  JOIN ingestas i ON i.id = f.ingesta_id AND i.activa AND i.perfil = %(perfil)s
  JOIN documentos d ON d.id = f.documento_id AND d.vigente AND d.nivel_acceso = 'coriot'
  ORDER BY f.embedding <=> %(v)s::vector
  LIMIT %(k)s)
SELECT titulo, pagina_inicio, pagina_fin, texto, 1 - dist FROM c ORDER BY dist"""


@dataclass
class Fragmento:
    titulo: str
    pagina_inicio: int | None
    pagina_fin: int | None
    texto: str
    similitud: float


_pool = None


async def _configurar(con):
    # Con filtros (activa, perfil, vigente), el índice HNSW necesita seguir buscando hasta llenar el LIMIT.
    await con.execute("SET hnsw.iterative_scan = relaxed_order")
    await con.execute("SET hnsw.ef_search = 100")


async def _obtener_pool():
    global _pool
    if _pool is None:
        from psycopg_pool import AsyncConnectionPool
        datos = {**CONEXION, "password": RUTA_CLAVE.read_text().strip(), "autocommit": True}
        _pool = AsyncConnectionPool(kwargs=datos, min_size=1, max_size=4, configure=_configurar, open=False)
        await _pool.open(wait=True, timeout=10)
    return _pool


async def cerrar():
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


async def vectorizar(client, pregunta):
    r = await client.post(
        f"{OLLAMA_URL}/api/embed",
        json={"model": MODELO_EMBEDDINGS, "input": [INSTRUCCION + pregunta], "keep_alive": "10m"},
    )
    r.raise_for_status()
    v = r.json()["embeddings"][0]
    return "[" + ",".join(f"{x:.7f}" for x in v) + "]"


async def recuperar(client, pregunta):
    """Devuelve los K fragmentos más cercanos a la pregunta (lista de Fragmento)."""
    vector = await vectorizar(client, pregunta)
    pool = await _obtener_pool()
    async with pool.connection() as con:
        cur = await con.execute(SQL, {"v": vector, "perfil": PERFIL, "k": K})
        filas = await cur.fetchall()
    return [Fragmento(*f) for f in filas]


REFORMULAR = """Reescribe la ÚLTIMA pregunta del usuario para que se entienda sola, sin leer la conversación.
- Conserva las palabras de la pregunta del usuario.
- Si se refiere a algo de la conversación, añade SOLO el nombre del trabajo o documento del que se habla (por ejemplo, el título que aparece en Fuentes).
- No añadas datos de las respuestas (cifras, componentes, sensores, modelos) y no la respondas.
- Si la pregunta ya se entiende sola o cambia de tema, devuélvela igual.
- Escribe en el mismo idioma de la última pregunta.
Devuelve solo la pregunta reescrita, sin comillas ni explicaciones."""


def _sin_imagen(texto):
    """Quita la línea de la imagen que el código añade al final de las respuestas."""
    return texto.partition(MARCA_IMAGEN)[0]


def _transcripcion(mensajes):
    """Conversación previa compacta (últimos 6 mensajes): respuestas recortadas, conservando la sección Fuentes."""
    previos = [m for m in mensajes[:-1] if m.role in ("user", "assistant")][-6:]
    lineas = []
    for m in previos:
        if m.role == "user":
            lineas.append(f"Usuario: {m.content}")
        else:
            cuerpo, _, fuentes = _sin_imagen(m.content).partition("**Fuentes**")
            texto = cuerpo.strip()[:500]
            if fuentes:
                texto += "\nFuentes: " + " ".join(fuentes.split())
            lineas.append(f"Asistente: {texto}")
    return "\n".join(lineas) + f"\n\nÚLTIMA pregunta del usuario: {ultima_pregunta(mensajes)}"


async def reformular(client, mensajes):
    """Pregunta de seguimiento reescrita como pregunta completa (solo se usa para buscar)."""
    r = await client.post(f"{OLLAMA_URL}/api/chat", json={
        "model": MODELO_REFORMULAR, "stream": False, "think": False,
        "options": {"temperature": 0, "num_ctx": NUM_CTX, "num_predict": 120},
        "messages": [{"role": "system", "content": REFORMULAR},
                     {"role": "user", "content": _transcripcion(mensajes)}]})
    r.raise_for_status()
    return " ".join(r.json()["message"]["content"].strip().strip('"«»').split())[:500]


def _unir(*listas):
    """Une búsquedas: cada fragmento una vez, con su mayor similitud; se quedan los K más parecidos."""
    mejor = {}
    for lista in listas:
        for f in lista:
            clave = (f.titulo, f.pagina_inicio, f.pagina_fin, f.texto)
            if clave not in mejor or f.similitud > mejor[clave].similitud:
                mejor[clave] = f
    return sorted(mejor.values(), key=lambda f: f.similitud, reverse=True)[:K]


def imagenes_ultima(mensajes):
    """Imágenes (data URL) del último mensaje del usuario; las de mensajes anteriores no se usan."""
    ultimo = next((m for m in reversed(mensajes) if m.role == "user"), None)
    return list(getattr(ultimo, "imagenes", None) or [])


async def describir(client, url):
    """Descripción en texto de una imagen (data URL), hecha por gemma."""
    r = await client.post(f"{OLLAMA_URL}/api/chat", json={
        "model": MODELO_DESCRIBIR, "stream": False, "think": False,
        "options": {"temperature": 0, "num_ctx": NUM_CTX, "num_predict": 500},
        "messages": [{"role": "user", "content": DESCRIBIR, "images": [url.split(",", 1)[1]]}]})
    r.raise_for_status()
    return limpiar_descripcion(r.json()["message"]["content"])[:2000]


def limpiar_descripcion(texto):
    """Texto plano en una línea: sin negritas, viñetas, títulos ni LaTeX ($\\lambda$ -> λ)."""
    texto = re.sub(r"\\([A-Za-z]+)", lambda m: LATEX.get(m.group(1), m.group(1)), texto)
    texto = texto.replace("$", "").replace("**", "").replace("__", "")
    texto = re.sub(r"(?m)^\s*(?:#+|[*•])\s+", "", texto)               # títulos y viñetas al inicio de línea
    texto = re.sub(r"(?<=\s)[*•](?=\s)", "", texto)                    # viñetas que quedaron en medio
    return " ".join(texto.split())


async def describir_imagenes(client, urls):
    """Descripción de todas las imágenes, o None si alguna falla (se busca entonces solo con el texto)."""
    t0 = time.perf_counter()
    try:
        textos = [await describir(client, u) for u in urls]
    except Exception as e:
        log.warning("rag descripcion error=%s", type(e).__name__)
        return None
    log.info("rag descripcion imagenes=%s tiempo=%.2fs", len(urls), time.perf_counter() - t0)
    if len(textos) == 1:
        return textos[0]
    return " ".join(f"Imagen {i}: {t}" for i, t in enumerate(textos, start=1))


def texto_busqueda(pregunta, descripcion):
    """Lo que se vectoriza: la pregunta y, si hay imagen descrita, su descripción."""
    if not descripcion:
        return pregunta
    return f"{pregunta}\n\nDescripción de la imagen: {descripcion}".strip()


async def recuperar_conversacion(client, mensajes, descripcion=None):
    """Busca con la última pregunta (más la descripción de la imagen, si la hay) y, si hay conversación
    previa, también con la pregunta reformulada (une los resultados). Si la reformulación falla, queda
    la búsqueda normal."""
    pregunta = ultima_pregunta(mensajes)
    directos = await recuperar(client, texto_busqueda(pregunta, descripcion))
    if sum(1 for m in mensajes if m.role == "user") < 2:
        return directos
    t0 = time.perf_counter()
    try:
        nueva = await reformular(client, mensajes)
    except Exception as e:
        log.warning("rag reformulacion error=%s", type(e).__name__)
        return directos
    log.info("rag reformulacion tiempo=%.2fs", time.perf_counter() - t0)
    if not nueva or nueva == pregunta:
        return directos
    return _unir(await recuperar(client, nueva), directos)


def ultima_pregunta(mensajes):
    return next((m.content for m in reversed(mensajes) if m.role == "user"), "")


def _paginas(f):
    if f.pagina_inicio is None:
        return ""
    if f.pagina_fin in (None, f.pagina_inicio):
        return f"p. {f.pagina_inicio}"
    return f"pp. {f.pagina_inicio}-{f.pagina_fin}"


def _sin_fuentes(m):
    """Mensaje para el modelo; a las respuestas anteriores se les quita la sección Fuentes
    para que el modelo no la imite (la añade el código al final)."""
    d = m.model_dump()
    if m.role == "assistant":
        d["content"] = _sin_imagen(d["content"]).partition("**Fuentes**")[0].rstrip()
    return d


def armar_mensajes(mensajes, fragmentos, descripcion=None, con_imagen=False):
    """Antepone las reglas y los fragmentos numerados; conserva el resto de la conversación.
    Con imagen, añade sus reglas y su descripción. Las imágenes no viajan aquí (model_dump las
    excluye): main.py se las pone de nuevo al último mensaje del usuario."""
    if fragmentos:
        contexto = "\n\n".join(
            f"[{i}] {f.titulo} ({_paginas(f)})\n{f.texto}" for i, f in enumerate(fragmentos, start=1)
        )
    else:
        contexto = "(No se encontró ningún fragmento.)"
    imagen = ""
    if con_imagen:
        texto = descripcion or "(No se pudo describir la imagen; los fragmentos se buscaron solo con el texto de la pregunta.)"
        imagen = f"\n\n{REGLAS_IMAGEN}\n\nDESCRIPCIÓN AUTOMÁTICA DE LA IMAGEN:\n{texto}"
    sistema = {"role": "system", "content": f"{REGLAS}{imagen}\n\nFRAGMENTOS:\n\n{contexto}"}
    salida = [sistema] + [_sin_fuentes(m) for m in mensajes]
    if con_imagen:
        ultimo = max(i for i, d in enumerate(salida) if d["role"] == "user")
        if not salida[ultimo]["content"].strip():
            salida[ultimo]["content"] = PREGUNTA_IMAGEN
    return salida


def seccion_imagen(descripcion):
    """Línea final que muestra al usuario con qué descripción se buscó (o que no se pudo describir)."""
    if descripcion:
        return f"{MARCA_IMAGEN}descripción usada para buscar:_ {descripcion}"
    return f"{MARCA_IMAGEN}no se pudo describir la imagen; la búsqueda se hizo solo con el texto de la pregunta._"


def citados(texto, n):
    """Números de fragmento citados como [2], [1][3] o [1, 3], dentro de 1..n, sin repetir y en orden."""
    numeros = []
    for grupo in re.findall(r"\[(\d+(?:\s*[,;]\s*\d+)*)\]", texto):
        for x in re.split(r"\s*[,;]\s*", grupo):
            i = int(x)
            if 1 <= i <= n and i not in numeros:
                numeros.append(i)
    return sorted(numeros)


def seccion_fuentes(texto, fragmentos):
    """Lista de fuentes realmente citadas en la respuesta; cadena vacía si no citó ninguna."""
    usados = citados(texto, len(fragmentos))
    if not usados:
        return ""
    lineas = []
    for i in usados:
        f = fragmentos[i - 1]
        pag = _paginas(f)
        lineas.append(f"- [{i}] {f.titulo}" + (f", {pag}" if pag else ""))
    return "\n\n**Fuentes**\n" + "\n".join(lineas)
