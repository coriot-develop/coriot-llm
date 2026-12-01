"""Página de subida de documentos (fase 8.4, parte 1): sesiones, subida, propuesta de metadatos y cola.

Las personas entran con su cuenta de Open WebUI. Cada archivo queda en la tabla `subidas`
(estado revision) mientras se revisan los metadatos que propone gemma; al confirmar pasa a
en_cola y el servicio de ingesta (fase 8.5) lo procesa. La contraseña nunca se guarda.
"""
import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import re
import time
import unicodedata
import uuid
import zipfile
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from app import rag

log = logging.getLogger("uvicorn.error")

OPENWEBUI_URL = os.getenv("OPENWEBUI_URL", "http://127.0.0.1:3000")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
MODELO_PROPUESTA = os.getenv("SUBIDAS_MODELO", "gemma4:12b")
NUM_CTX = int(os.getenv("NUM_CTX", "16384"))
RUTA_CLAVE_SESIONES = Path(os.getenv("SESIONES_CLAVE", "/run/secrets/sesiones_clave"))
DIR_SUBIDAS = Path(os.getenv("DIR_SUBIDAS", "/home/coriot-ia/coriot_ia/data/subidas"))
DIR_DOCUMENTOS = Path(os.getenv("DIR_DOCUMENTOS", "/home/coriot-ia/coriot_ia/data/documentos"))
MAX_BYTES = int(os.getenv("SUBIDAS_MAX_MB", "50")) * 1024 * 1024
MAX_EN_REVISION = int(os.getenv("SUBIDAS_MAX_LOTE", "20"))
SESION_S = 8 * 3600
COOKIE = "coriot_sesion"
COOKIE_SEGURA = os.getenv("SESION_COOKIE_SEGURA", "0") == "1"  # "1" cuando haya HTTPS
ROLES = {"user", "admin"}
TIPOS_BASE = ["articulo", "ponencia", "tesis", "informe", "libro", "datasheet", "manual", "otro"]
MAX_CHARS = 6000

router = APIRouter(prefix="/subir")


class ErrorSubida(Exception):
    def __init__(self, codigo, mensaje):
        super().__init__(mensaje)
        self.codigo, self.mensaje = codigo, mensaje


# ---------------------------------------------------------------- sesiones

def _clave():
    return RUTA_CLAVE_SESIONES.read_text().strip().encode()


def _b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _de_b64(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def crear_token(correo, nombre, rol, ahora=None):
    """Sesión firmada con HMAC-SHA256: datos.firma (los datos no son secretos, la firma impide falsificarlos)."""
    exp = int((ahora if ahora is not None else time.time()) + SESION_S)
    datos = _b64(json.dumps({"c": correo, "n": nombre, "r": rol, "exp": exp}).encode())
    firma = hmac.new(_clave(), datos.encode(), hashlib.sha256).hexdigest()
    return f"{datos}.{firma}"


def leer_token(token):
    """Datos de la sesión, o None si falta, está alterada o venció."""
    try:
        datos, firma = token.rsplit(".", 1)
        esperada = hmac.new(_clave(), datos.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(firma, esperada):
            return None
        s = json.loads(_de_b64(datos))
        if s["exp"] < time.time() or s["r"] not in ROLES:
            return None
        return s
    except (ValueError, KeyError, TypeError, OSError):
        return None


class Sesion(BaseModel):
    correo: str
    nombre: str
    admin: bool


def sesion_actual(request: Request) -> Sesion:
    s = leer_token(request.cookies.get(COOKIE, ""))
    if not s:
        raise HTTPException(401, "Sesión no iniciada o vencida")
    return Sesion(correo=s["c"], nombre=s["n"], admin=s["r"] == "admin")


class Login(BaseModel):
    correo: str = Field(min_length=3, max_length=200)
    contrasena: str = Field(min_length=1, max_length=200)


@router.post("/api/login")
async def login(datos: Login, response: Response):
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.post(f"{OPENWEBUI_URL}/api/v1/auths/signin",
                                  json={"email": datos.correo.strip(), "password": datos.contrasena})
    except httpx.HTTPError:
        raise HTTPException(503, "No se pudo comprobar la cuenta: Open WebUI no responde")
    if r.status_code != 200:
        log.info("subir login rechazado estado=%s", r.status_code)
        raise HTTPException(401, "Correo o contraseña incorrectos")
    u = r.json()
    rol = u.get("role")
    if rol not in ROLES:
        raise HTTPException(403, "Tu cuenta aún está pendiente de aprobación")
    correo = (u.get("email") or datos.correo).strip().lower()
    nombre = u.get("name") or correo
    response.set_cookie(COOKIE, crear_token(correo, nombre, rol), max_age=SESION_S, httponly=True,
                        samesite="strict", secure=COOKIE_SEGURA, path="/subir")
    log.info("subir login usuario=%s rol=%s", correo, rol)
    return {"correo": correo, "nombre": nombre, "admin": rol == "admin"}


@router.post("/api/logout")
async def logout(response: Response):
    response.delete_cookie(COOKIE, path="/subir")
    return {"ok": True}


# ---------------------------------------------------------------- archivos y texto

MARCAS = {"´": "́", "`": "̀", "¨": "̈", "˜": "̃"}


def limpiar(txt):
    """Igual que ingest/ingesta.py: une las tildes separadas de los PDF hechos con LaTeX y quita ruido."""
    txt = txt.replace("ı", "i")
    txt = re.sub(r"[´`¨][aeiouAEIOUcnszCNSZ]|˜[nNaoAO]",
                 lambda m: unicodedata.normalize("NFC", m.group(0)[1] + MARCAS[m.group(0)[0]]), txt)
    txt = re.sub(r"[ \t]+", " ", txt)
    return re.sub(r"\n{3,}", "\n\n", txt).strip()


def detectar_formato(cabecera, ruta):
    """'pdf' o 'docx' según el contenido (no la extensión); None si no es ninguno."""
    if cabecera.startswith(b"%PDF-"):
        return "pdf"
    if cabecera.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(ruta) as z:
                if "word/document.xml" in z.namelist():
                    return "docx"
        except zipfile.BadZipFile:
            pass
    return None


def primera_pagina(ruta, formato):
    """Texto de la primera página (PDF) o del comienzo del documento (Word), limpio y recortado."""
    if formato == "pdf":
        import pymupdf
        with pymupdf.open(ruta) as d:
            texto = d[0].get_text() if d.page_count else ""
    else:
        import docx
        partes, total = [], 0
        for p in docx.Document(str(ruta)).paragraphs:
            if p.text.strip():
                partes.append(p.text)
                total += len(p.text)
                if total > MAX_CHARS:
                    break
        texto = "\n".join(partes)
    return limpiar(texto)[:MAX_CHARS]


def _nombre_seguro(nombre):
    nombre = Path(nombre or "").name
    nombre = "".join(c for c in nombre if c.isprintable()).strip()
    return nombre[:200] or "archivo"


def norm_tipo(t):
    t = unicodedata.normalize("NFKD", str(t or "").strip().lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return " ".join(t.split())[:40]


def _espacios(t):
    return " ".join(str(t or "").split())


# ---------------------------------------------------------------- propuesta de metadatos (gemma)

ESQUEMA = {
    "type": "object",
    "properties": {
        "titulo": {"type": "string"},
        "autores": {"type": "array", "items": {"type": "string"}},
        "anio": {"type": "integer"},
        "tipo": {"type": "string"},
        "idioma": {"type": "string", "enum": ["es", "en"]},
        "proyecto": {"type": "string"},
    },
    "required": ["titulo", "autores", "anio", "tipo", "idioma", "proyecto"],
}

INSTRUCCIONES = """Extrae los metadatos bibliográficos de un documento a partir del texto de su primera página. Devuelve solo el JSON pedido.
- titulo: el título completo tal como aparece, en una sola línea.
- autores: el nombre completo de cada autor tal como aparece, sin números de afiliación, asteriscos, símbolos ni correos.
- anio: año de publicación o del evento; 0 si no aparece en el texto.
- tipo: uno de estos si encaja: {tipos}. Si ninguno encaja, una o dos palabras en minúscula.
- idioma: es o en, según el idioma principal del texto.
- proyecto: el evento, congreso o proyecto al que pertenece el documento, solo si aparece en el texto. Si corresponde a uno de los PROYECTOS EXISTENTES, escribe exactamente ese nombre. Si no se puede saber, cadena vacía.

PROYECTOS EXISTENTES:
{proyectos}"""


async def pedir_propuesta(texto, proyectos, tipos):
    lista = "\n".join(f"- {p}" for p in proyectos) or "(ninguno)"
    cuerpo = {
        "model": MODELO_PROPUESTA, "stream": False, "think": False, "format": ESQUEMA, "keep_alive": "5m",
        "options": {"temperature": 0, "num_ctx": NUM_CTX},
        "messages": [
            {"role": "system", "content": INSTRUCCIONES.format(tipos=", ".join(tipos), proyectos=lista)},
            {"role": "user", "content": "TEXTO DE LA PRIMERA PÁGINA:\n\n" + texto},
        ],
    }
    async with httpx.AsyncClient(timeout=180) as client:
        r = await client.post(f"{OLLAMA_URL}/api/chat", json=cuerpo)
        r.raise_for_status()
    p = json.loads(r.json()["message"]["content"])
    anio = p.get("anio")
    proyecto = _espacios(p.get("proyecto")) or None
    if proyecto:  # mismo nombre que uno existente aunque cambien mayúsculas
        proyecto = next((x for x in proyectos if x.lower() == proyecto.lower()), proyecto)
    return {
        "titulo": _espacios(p.get("titulo")),
        "autores": ", ".join(_espacios(a) for a in p.get("autores") or [] if _espacios(a)),
        "idioma": p.get("idioma") if p.get("idioma") in ("es", "en") else None,
        "tipo": norm_tipo(p.get("tipo")) or None,
        "anio": anio if isinstance(anio, int) and 1900 <= anio <= 2100 else None,
        "proyecto": proyecto,
    }


_en_curso = set()
_tareas = set()
_turno = None


def _obtener_turno():
    global _turno
    if _turno is None:
        _turno = asyncio.Lock()
    return _turno


def lanzar_propuesta(subida_id):
    """Pide la propuesta en segundo plano (de una en una); no hace nada si ya está en curso."""
    if subida_id in _en_curso:
        return
    _en_curso.add(subida_id)
    tarea = asyncio.get_running_loop().create_task(_proponer(subida_id))
    _tareas.add(tarea)
    tarea.add_done_callback(_tareas.discard)


async def _proponer(subida_id):
    from app.main import limite  # el mismo límite que el chat: una subida nunca lo ralentiza
    try:
        async with _obtener_turno():
            s = await base.obtener_subida(subida_id)
            if not s or s["estado"] != "revision" or s["metadatos_propuestos"] is not None:
                return
            ruta = Path(s["ruta_temporal"])
            try:
                texto = await asyncio.to_thread(primera_pagina, ruta, "pdf" if ruta.suffix == ".pdf" else "docx")
                proyectos, tipos = await base.sugerencias()
                async with limite:
                    propuesta = await pedir_propuesta(texto, proyectos, tipos)
            except Exception as e:
                log.warning("subir propuesta id=%s error=%s", subida_id, type(e).__name__)
                propuesta = {"error": "No se pudieron proponer los datos; complétalos a mano."}
            await base.guardar_propuesta(subida_id, propuesta)
            log.info("subir propuesta id=%s lista", subida_id)
    except Exception as e:
        log.warning("subir propuesta id=%s fallo=%s", subida_id, type(e).__name__)
    finally:
        _en_curso.discard(subida_id)


# ---------------------------------------------------------------- base de datos

class Base:
    """Acceso a PostgreSQL como rag_app (mismo pool que el RAG). Las pruebas lo sustituyen por uno en memoria."""

    async def _con(self):
        return (await rag._obtener_pool()).connection()

    async def _uno(self, sql, params=()):
        from psycopg.rows import dict_row
        async with await self._con() as con:
            cur = await con.cursor(row_factory=dict_row).execute(sql, params)
            return await cur.fetchone()

    async def _todos(self, sql, params=()):
        from psycopg.rows import dict_row
        async with await self._con() as con:
            cur = await con.cursor(row_factory=dict_row).execute(sql, params)
            return await cur.fetchall()

    async def documento_por_hash(self, h):
        return await self._uno("SELECT id, titulo FROM documentos WHERE hash_sha256 = %s", (h,))

    async def subida_activa_por_hash(self, h):
        return await self._uno("SELECT id FROM subidas WHERE hash_sha256 = %s"
                               " AND estado IN ('revision','en_cola','procesando') LIMIT 1", (h,))

    async def contar_en_revision(self, usuario):
        fila = await self._uno("SELECT count(*) AS n FROM subidas WHERE subido_por = %s AND estado = 'revision'",
                               (usuario,))
        return fila["n"]

    async def crear_subida(self, nombre, ruta, h, usuario, estado, documento_id, propuesta=None):
        from psycopg.types.json import Jsonb
        return await self._uno(
            "INSERT INTO subidas (archivo_original, ruta_temporal, hash_sha256, subido_por, estado, documento_id,"
            " metadatos_propuestos) VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id, archivo_original, subido_por,"
            " fecha_subida, estado, metadatos_propuestos, metadatos, documento_id, error",
            (nombre, ruta, h, usuario, estado, documento_id, Jsonb(propuesta) if propuesta is not None else None))

    async def listar_subidas(self, usuario):
        return await self._todos(
            "SELECT s.id, s.archivo_original, s.subido_por, s.fecha_subida, s.estado, s.metadatos_propuestos,"
            " s.metadatos, s.documento_id, s.error, s.progreso, d.titulo AS titulo_documento"
            " FROM subidas s LEFT JOIN documentos d ON d.id = s.documento_id"
            " WHERE (%(u)s::text IS NULL OR s.subido_por = %(u)s)"
            " AND (s.estado <> 'listo' OR s.actualizado > now() - interval '7 days')"
            " ORDER BY s.fecha_subida DESC, s.id DESC LIMIT 200", {"u": usuario})

    async def obtener_subida(self, subida_id):
        return await self._uno("SELECT id, estado, ruta_temporal, metadatos_propuestos FROM subidas WHERE id = %s",
                               (subida_id,))

    async def guardar_propuesta(self, subida_id, propuesta):
        from psycopg.types.json import Jsonb
        async with await self._con() as con:
            await con.execute("UPDATE subidas SET metadatos_propuestos = %s, actualizado = now()"
                              " WHERE id = %s AND estado = 'revision'", (Jsonb(propuesta), subida_id))

    async def sugerencias(self):
        proyectos = [f["nombre"] for f in await self._todos("SELECT nombre FROM proyectos ORDER BY nombre")]
        usados = [f["tipo"] for f in await self._todos(
            "SELECT DISTINCT tipo FROM documentos WHERE tipo IS NOT NULL ORDER BY tipo")]
        return proyectos, TIPOS_BASE + [t for t in usados if t not in TIPOS_BASE]

    async def _bloquear(self, con, ids, usuario, admin, estados):
        """Bloquea las filas (FOR UPDATE) y comprueba que existan, sean de la persona (o admin) y su estado."""
        from psycopg.rows import dict_row
        cur = await con.cursor(row_factory=dict_row).execute(
            "SELECT id, subido_por, estado, ruta_temporal, metadatos_propuestos FROM subidas"
            " WHERE id = ANY(%s) FOR UPDATE", (list(ids),))
        filas = {f["id"]: f for f in await cur.fetchall()}
        for i in ids:
            f = filas.get(i)
            if f is None:
                raise ErrorSubida(404, f"La subida {i} no existe")
            if f["subido_por"] != usuario and not admin:
                raise ErrorSubida(403, f"La subida {i} es de otra persona")
            if f["estado"] not in estados:
                raise ErrorSubida(409, f"La subida {i} está en estado «{f['estado']}»")
        return filas

    async def confirmar(self, items, usuario, admin):
        from psycopg.types.json import Jsonb
        async with await self._con() as con:
            async with con.transaction():
                filas = await self._bloquear(con, [i for i, _ in items], usuario, admin, {"revision"})
                for i, m in items:
                    m = _con_version(m, filas[i].get("metadatos_propuestos"))
                    await con.execute("UPDATE subidas SET estado = 'en_cola', metadatos = %s, confirmado_en = now(),"
                                      " actualizado = now() WHERE id = %s", (Jsonb(m), i))
        return len(items)

    async def descartar(self, subida_id, usuario, admin):
        async with await self._con() as con:
            async with con.transaction():
                filas = await self._bloquear(con, [subida_id], usuario, admin, {"revision", "repetido", "error"})
                await con.execute("DELETE FROM subidas WHERE id = %s", (subida_id,))
        return filas[subida_id]["ruta_temporal"]

    # ------------------------------------------------------------ documentos ya ingeridos (parte 2)

    async def listar_documentos(self, usuario):
        return await self._todos(
            "SELECT d.id, COALESCE(d.documento_padre_id, d.id) AS familia, d.titulo, d.autores, d.anio, d.tipo,"
            " d.idioma, p.nombre AS proyecto, d.version, d.vigente, d.subido_por, d.fecha_subida, d.nota_cambios,"
            " d.paginas FROM documentos d LEFT JOIN proyectos p ON p.id = d.proyecto_id"
            " WHERE %(u)s::text IS NULL OR COALESCE(d.documento_padre_id, d.id) IN"
            " (SELECT COALESCE(documento_padre_id, id) FROM documentos WHERE subido_por = %(u)s)"
            " ORDER BY familia, d.version", {"u": usuario})

    async def _familia(self, con, doc_id, usuario, admin):
        """Bloquea todas las versiones de la familia de doc_id (de menor a mayor) y comprueba el permiso:
        quien subió alguna de sus versiones, o el admin."""
        from psycopg.rows import dict_row
        cur = await con.cursor(row_factory=dict_row).execute(
            "SELECT id, documento_padre_id, version, vigente, subido_por, ruta_archivo, nota_cambios FROM documentos"
            " WHERE COALESCE(documento_padre_id, id) = (SELECT COALESCE(documento_padre_id, id) FROM documentos"
            " WHERE id = %s) ORDER BY version FOR UPDATE", (doc_id,))
        filas = await cur.fetchall()
        if not filas:
            raise ErrorSubida(404, f"El documento {doc_id} no existe")
        if not admin and all(f["subido_por"] != usuario for f in filas):
            raise ErrorSubida(403, "Solo quien subió el documento o el administrador pueden cambiarlo")
        return filas

    async def datos_para_version(self, doc_id, usuario, admin):
        """Metadatos de la versión actual, para copiarlos en la nueva versión."""
        async with await self._con() as con:
            async with con.transaction():
                filas = await self._familia(con, doc_id, usuario, admin)
        actual = next((f for f in filas if f["vigente"]), filas[-1])
        d = await self._uno("SELECT d.titulo, d.autores, d.anio, d.tipo, d.idioma, p.nombre AS proyecto"
                            " FROM documentos d LEFT JOIN proyectos p ON p.id = d.proyecto_id WHERE d.id = %s",
                            (actual["id"],))
        return {**d, "version_de": filas[0]["id"], "version_anterior": actual["version"]}

    async def corregir(self, doc_id, m, usuario, admin):
        async with await self._con() as con:
            async with con.transaction():
                filas = await self._familia(con, doc_id, usuario, admin)
                proyecto_id = None
                if m["proyecto"]:
                    await con.execute("INSERT INTO proyectos (nombre) VALUES (%s) ON CONFLICT (nombre) DO NOTHING",
                                      (m["proyecto"],))
                    cur = await con.execute("SELECT id FROM proyectos WHERE nombre = %s", (m["proyecto"],))
                    proyecto_id = (await cur.fetchone())[0]
                notas = next(f for f in filas if f["id"] == doc_id)["nota_cambios"]
                if m["nota_cambios"]:
                    linea = f"{date.today()} {usuario}: {m['nota_cambios']}"
                    notas = f"{notas}\n{linea}" if notas else linea
                await con.execute(
                    "UPDATE documentos SET titulo = %s, autores = %s, anio = %s, tipo = %s, idioma = %s,"
                    " proyecto_id = %s, nota_cambios = %s WHERE id = %s",
                    (m["titulo"], m["autores"], m["anio"], m["tipo"], m["idioma"], proyecto_id, notas, doc_id))

    async def retirar(self, doc_id, usuario, admin):
        async with await self._con() as con:
            async with con.transaction():
                filas = await self._familia(con, doc_id, usuario, admin)
                if not any(f["vigente"] for f in filas):
                    raise ErrorSubida(409, "El documento ya está retirado")
                await con.execute("UPDATE documentos SET vigente = false WHERE id = ANY(%s)", ([f["id"] for f in filas],))

    async def restaurar(self, doc_id, usuario, admin):
        async with await self._con() as con:
            async with con.transaction():
                filas = await self._familia(con, doc_id, usuario, admin)
                if any(f["vigente"] for f in filas):
                    raise ErrorSubida(409, "El documento ya está en el chat")
                await con.execute("UPDATE documentos SET vigente = true WHERE id = %s", (filas[-1]["id"],))

    async def borrar(self, doc_id, alcance, usuario, admin):
        """Borra una versión o toda la familia (con sus ingestas y fragmentos, en cascada). Devuelve las rutas
        de los archivos a borrar. Si se borra la vigente, vuelve la anterior; si se borra la raíz, la siguiente
        versión pasa a ser la raíz."""
        async with await self._con() as con:
            async with con.transaction():
                filas = await self._familia(con, doc_id, usuario, admin)
                if alcance == "todas" or len(filas) == 1:
                    ids = [f["id"] for f in filas]
                    await con.execute("DELETE FROM documentos WHERE id = ANY(%s) AND documento_padre_id IS NOT NULL",
                                      (ids,))
                    await con.execute("DELETE FROM documentos WHERE id = %s", (filas[0]["id"],))
                    borradas = filas
                else:
                    objetivo = next(f for f in filas if f["id"] == doc_id)
                    resto = [f for f in filas if f["id"] != doc_id]
                    if objetivo["documento_padre_id"] is None:
                        await con.execute("UPDATE documentos SET documento_padre_id = NULL WHERE id = %s",
                                          (resto[0]["id"],))
                        await con.execute("UPDATE documentos SET documento_padre_id = %s WHERE id = ANY(%s)",
                                          (resto[0]["id"], [f["id"] for f in resto[1:]]))
                    await con.execute("DELETE FROM documentos WHERE id = %s", (doc_id,))
                    if objetivo["vigente"]:
                        await con.execute("UPDATE documentos SET vigente = true WHERE id = %s", (resto[-1]["id"],))
                    borradas = [objetivo]
        return [f["ruta_archivo"] for f in borradas if f["ruta_archivo"]]


base = Base()


def _con_version(m, propuesta):
    """La familia de una nueva versión la fija el servidor al subir el archivo, nunca la página."""
    version_de = (propuesta or {}).get("version_de")
    return {**m, "version_de": version_de} if version_de else m


def _publica(f):
    """Lo que ve la página de una subida (sin rutas internas ni hash)."""
    return {
        "id": f["id"], "archivo": f["archivo_original"], "subido_por": f["subido_por"],
        "fecha_subida": f["fecha_subida"].isoformat() if f.get("fecha_subida") else None,
        "estado": f["estado"], "propuesta": f.get("metadatos_propuestos"), "metadatos": f.get("metadatos"),
        "documento_id": f.get("documento_id"), "titulo_documento": f.get("titulo_documento"), "error": f.get("error"),
        "progreso": f.get("progreso"),
    }


# ---------------------------------------------------------------- endpoints

@router.post("/api/archivos")
async def subir_archivo(archivo: UploadFile = File(...), version_de: int | None = Form(None),
                        sesion: Sesion = Depends(sesion_actual)):
    """Sube un archivo. Con `version_de` (id de un documento) es una nueva versión: copia sus metadatos
    en vez de pedírselos a gemma."""
    if await base.contar_en_revision(sesion.correo) >= MAX_EN_REVISION:
        raise HTTPException(409, f"Tienes {MAX_EN_REVISION} documentos en revisión: confírmalos o descártalos "
                                 "antes de subir más")
    copia = None
    if version_de is not None:
        try:
            copia = await base.datos_para_version(version_de, sesion.correo, sesion.admin)
        except ErrorSubida as e:
            raise HTTPException(e.codigo, e.mensaje)
    DIR_SUBIDAS.mkdir(parents=True, exist_ok=True)
    tmp = DIR_SUBIDAS / f"tmp-{uuid.uuid4().hex}"
    destino = None
    h, total, cabecera = hashlib.sha256(), 0, b""
    try:
        with open(tmp, "wb") as f:
            while bloque := await archivo.read(1 << 20):
                total += len(bloque)
                if total > MAX_BYTES:
                    raise HTTPException(413, f"El archivo supera {MAX_BYTES // (1024 * 1024)} MB")
                if len(cabecera) < 8:
                    cabecera += bloque[:8]
                h.update(bloque)
                f.write(bloque)
        formato = detectar_formato(cabecera, tmp) if total else None
        if formato is None:
            raise HTTPException(415, "Solo se aceptan PDF y Word (.docx)")
        huella = h.hexdigest()
        nombre = _nombre_seguro(archivo.filename)
        existente = await base.documento_por_hash(huella)
        pendiente = None if existente else await base.subida_activa_por_hash(huella)
        if existente or pendiente:
            tmp.unlink(missing_ok=True)
            fila = await base.crear_subida(nombre, str(tmp), huella, sesion.correo, "repetido",
                                           existente["id"] if existente else None)
            fila["titulo_documento"] = existente["titulo"] if existente else None
        else:
            destino = DIR_SUBIDAS / f"{uuid.uuid4().hex}.{formato}"
            tmp.rename(destino)
            fila = await base.crear_subida(nombre, str(destino), huella, sesion.correo, "revision", None, copia)
            if copia is None:
                lanzar_propuesta(fila["id"])
    except BaseException:
        tmp.unlink(missing_ok=True)
        if destino is not None:
            destino.unlink(missing_ok=True)
        raise
    log.info("subir archivo usuario=%s id=%s estado=%s bytes=%s", sesion.correo, fila["id"], fila["estado"], total)
    return _publica(fila)


@router.get("/api/subidas")
async def listar_subidas(todas: bool = False, sesion: Sesion = Depends(sesion_actual)):
    filas = await base.listar_subidas(None if (todas and sesion.admin) else sesion.correo)
    for f in filas:  # reanuda propuestas pendientes (p. ej. tras reiniciar la API)
        if f["estado"] == "revision" and f.get("metadatos_propuestos") is None:
            lanzar_propuesta(f["id"])
    proyectos, tipos = await base.sugerencias()
    return {"usuario": sesion.model_dump(), "sugerencias": {"proyectos": proyectos, "tipos": tipos},
            "limites": {"max_mb": MAX_BYTES // (1024 * 1024), "max_lote": MAX_EN_REVISION},
            "subidas": [_publica(f) for f in filas]}


Texto = Annotated[str, Field(min_length=1, max_length=500)]


class Metadatos(BaseModel):
    titulo: Texto
    autores: str = Field(default="", max_length=2000)
    idioma: Literal["es", "en"]
    tipo: Annotated[str, Field(min_length=1, max_length=40)]
    anio: Literal["no_aplica"] | Annotated[int, Field(ge=1900, le=2100)]
    proyecto: Literal["no_aplica"] | Annotated[str, Field(min_length=1, max_length=200)]
    nota_cambios: str | None = Field(default=None, max_length=500)


class Item(BaseModel):
    id: int
    metadatos: Metadatos


class Confirmacion(BaseModel):
    items: list[Item] = Field(min_length=1, max_length=MAX_EN_REVISION)


def _metadatos_finales(m):
    tipo = norm_tipo(m.tipo)
    titulo = _espacios(m.titulo)
    proyecto = None if m.proyecto == "no_aplica" else _espacios(m.proyecto)
    if not tipo or not titulo or (m.proyecto != "no_aplica" and not proyecto):
        raise HTTPException(422, "Título, tipo y proyecto no pueden quedar vacíos (usa «no aplica» si corresponde)")
    return {"titulo": titulo, "autores": _espacios(m.autores) or None, "idioma": m.idioma, "tipo": tipo,
            "anio": None if m.anio == "no_aplica" else m.anio, "proyecto": proyecto,
            "nota_cambios": _espacios(m.nota_cambios) or None}


@router.post("/api/confirmar")
async def confirmar(datos: Confirmacion, sesion: Sesion = Depends(sesion_actual)):
    items = [(i.id, _metadatos_finales(i.metadatos)) for i in datos.items]
    if len({i for i, _ in items}) != len(items):
        raise HTTPException(400, "Hay subidas repetidas en la confirmación")
    try:
        n = await base.confirmar(items, sesion.correo, sesion.admin)
    except ErrorSubida as e:
        raise HTTPException(e.codigo, e.mensaje)
    log.info("subir confirmar usuario=%s n=%s", sesion.correo, n)
    return {"confirmados": n}


@router.delete("/api/subidas/{subida_id}")
async def descartar(subida_id: int, sesion: Sesion = Depends(sesion_actual)):
    try:
        ruta = Path(await base.descartar(subida_id, sesion.correo, sesion.admin))
    except ErrorSubida as e:
        raise HTTPException(e.codigo, e.mensaje)
    if ruta.parent == DIR_SUBIDAS:  # nunca borra fuera de la carpeta de subidas
        ruta.unlink(missing_ok=True)
    log.info("subir descartar usuario=%s id=%s", sesion.correo, subida_id)
    return {"descartada": subida_id}


# ---------------------------------------------------------------- documentos ya ingeridos (parte 2)

def _iso(v):
    return v.isoformat() if v else None


def _familias(filas):
    """Agrupa las versiones por familia; cada documento se muestra con su versión vigente (o la última)."""
    grupos = {}
    for f in filas:
        grupos.setdefault(f["familia"], []).append(f)
    salida = []
    for vs in grupos.values():
        actual = next((v for v in vs if v["vigente"]), vs[-1])
        salida.append({
            "id": actual["id"], "titulo": actual["titulo"], "autores": actual["autores"], "anio": actual["anio"],
            "tipo": actual["tipo"], "idioma": actual["idioma"], "proyecto": actual["proyecto"],
            "version": actual["version"], "paginas": actual.get("paginas"),
            "estado": "en_chat" if actual["vigente"] else "retirado",
            "versiones": [{"id": v["id"], "version": v["version"], "vigente": v["vigente"],
                           "subido_por": v["subido_por"], "fecha_subida": _iso(v.get("fecha_subida")),
                           "nota_cambios": v["nota_cambios"]} for v in vs],
        })
    return sorted(salida, key=lambda d: d["titulo"].lower())


async def _accion(funcion, *args):
    try:
        return await funcion(*args)
    except ErrorSubida as e:
        raise HTTPException(e.codigo, e.mensaje)


@router.get("/api/documentos")
async def listar_documentos(todos: bool = False, sesion: Sesion = Depends(sesion_actual)):
    filas = await base.listar_documentos(None if (todos and sesion.admin) else sesion.correo)
    return {"documentos": _familias(filas)}


@router.patch("/api/documentos/{doc_id}")
async def corregir_documento(doc_id: int, datos: Metadatos, sesion: Sesion = Depends(sesion_actual)):
    """Corrige los metadatos (sin reprocesar: el chat lee el título en cada consulta). La nota se añade al historial."""
    await _accion(base.corregir, doc_id, _metadatos_finales(datos), sesion.correo, sesion.admin)
    log.info("subir corregir usuario=%s documento=%s", sesion.correo, doc_id)
    return {"corregido": doc_id}


@router.post("/api/documentos/{doc_id}/retirar")
async def retirar_documento(doc_id: int, sesion: Sesion = Depends(sesion_actual)):
    await _accion(base.retirar, doc_id, sesion.correo, sesion.admin)
    log.info("subir retirar usuario=%s documento=%s", sesion.correo, doc_id)
    return {"retirado": doc_id}


@router.post("/api/documentos/{doc_id}/restaurar")
async def restaurar_documento(doc_id: int, sesion: Sesion = Depends(sesion_actual)):
    await _accion(base.restaurar, doc_id, sesion.correo, sesion.admin)
    log.info("subir restaurar usuario=%s documento=%s", sesion.correo, doc_id)
    return {"restaurado": doc_id}


@router.delete("/api/documentos/{doc_id}")
async def borrar_documento(doc_id: int, alcance: Literal["version", "todas"],
                           sesion: Sesion = Depends(sesion_actual)):
    """Borra definitivamente una versión o todas (con sus fragmentos y archivos). No se puede deshacer."""
    rutas = await _accion(base.borrar, doc_id, alcance, sesion.correo, sesion.admin)
    for r in map(Path, rutas):
        if r.parent == DIR_DOCUMENTOS:  # nunca borra fuera del almacén de originales
            r.unlink(missing_ok=True)
    log.info("subir borrar usuario=%s documento=%s alcance=%s archivos=%s", sesion.correo, doc_id, alcance, len(rutas))
    return {"borrado": doc_id, "alcance": alcance, "archivos": len(rutas)}


# ---------------------------------------------------------------- la página (parte 3)

PAGINA = Path(__file__).with_name("pagina_subir.html")
CABECERAS_PAGINA = {
    # Todo (HTML, estilos y código) va en el mismo archivo y solo habla con esta misma API.
    "Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; font-src 'self' data:;"
                               " img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none';"
                               " form-action 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    "Cache-Control": "no-cache",
}


@router.get("", include_in_schema=False)
@router.get("/", include_in_schema=False)
async def pagina():
    return HTMLResponse(PAGINA.read_text(encoding="utf-8"), headers=CABECERAS_PAGINA)


MASCOTAS = Path(__file__).with_name("mascotas")


def ruta_mascota() -> Path:
    """Mascota del tema activo (variable TEMA, la misma que elige el tema de Open WebUI).
    Si el tema no existe o el nombre no es válido, se usa la estándar."""
    tema = os.environ.get("TEMA", "estandar").strip()
    if tema and all(c.isalnum() or c in "-_" for c in tema):
        ruta = MASCOTAS / f"{tema}.png"
        if ruta.is_file():
            return ruta
    return MASCOTAS / "estandar.png"


@router.get("/mascota.png", include_in_schema=False)
async def mascota():
    # no-cache: el navegador revalida (respuesta 304 si no cambió), así un cambio de tema se ve al recargar
    return FileResponse(ruta_mascota(), media_type="image/png", headers={"Cache-Control": "no-cache"})
