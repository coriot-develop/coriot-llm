"""RAG de Coriot_IA: busca en la base de conocimiento y arma el prompt con citas.

El modelo "coriot-documentos" responde solo con fragmentos de los documentos del laboratorio.
La lista de fuentes la genera el código a partir de las citas [n], no el modelo.
"""
import os
import re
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
SIN_EVIDENCIA = "No encontré evidencia suficiente en los documentos del laboratorio para responder esa pregunta."

REGLAS = f"""Eres el asistente de documentos del laboratorio Coriot. Responde la pregunta del usuario usando ÚNICAMENTE la información de los FRAGMENTOS de abajo, que vienen de documentos internos del laboratorio.

Reglas:
1. Cada afirmación debe llevar la cita del fragmento del que sale: su número entre corchetes, por ejemplo [2] o [1][3].
2. No uses conocimiento propio ni inventes datos, cifras, autores ni referencias que no estén en los fragmentos.
3. Si los fragmentos no contienen la respuesta, responde exactamente: "{SIN_EVIDENCIA}" Después puedes decir en una frase qué temas sí cubren los fragmentos.
4. Si los fragmentos responden solo una parte, responde esa parte con sus citas y di claramente qué falta.
5. Responde en el mismo idioma de la pregunta, aunque los fragmentos estén en otro idioma.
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


def ultima_pregunta(mensajes):
    return next((m.content for m in reversed(mensajes) if m.role == "user"), "")


def _paginas(f):
    if f.pagina_inicio is None:
        return ""
    if f.pagina_fin in (None, f.pagina_inicio):
        return f"p. {f.pagina_inicio}"
    return f"pp. {f.pagina_inicio}-{f.pagina_fin}"


def armar_mensajes(mensajes, fragmentos):
    """Antepone las reglas y los fragmentos numerados; conserva el resto de la conversación."""
    if fragmentos:
        contexto = "\n\n".join(
            f"[{i}] {f.titulo} ({_paginas(f)})\n{f.texto}" for i, f in enumerate(fragmentos, start=1)
        )
    else:
        contexto = "(No se encontró ningún fragmento.)"
    sistema = {"role": "system", "content": f"{REGLAS}\n\nFRAGMENTOS:\n\n{contexto}"}
    return [sistema] + [m.model_dump() for m in mensajes]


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
