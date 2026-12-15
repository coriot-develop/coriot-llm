"""Diagnóstico de los seguimientos S8 y N15 del RAG (solo lectura).

Se ejecuta dentro del contenedor de la API, que ya tiene el módulo rag, la clave de rag_app y acceso a Ollama:
    sudo docker compose -f ~/coriot_ia/compose/docker-compose.yml exec -T api python - < diagnostico_seguimientos.py
Repite la búsqueda de cada seguimiento con las conversaciones reales del 11-12-2026 y muestra:
la pregunta reformulada por gemma, los fragmentos recuperados y en qué puesto queda el fragmento con el dato.
"""
import asyncio
import json
from types import SimpleNamespace

import httpx

from app import rag

CONVERSACIONES = json.loads(r'''{"S8": {"turnos": [["user", "¿Cuánto bajó el error del sensor multiespectral al meterle las temperaturas internas al modelo?"], ["assistant", "Al incluir las tres mediciones de temperatura interna en el modelo (Modelo B), el error (RMSE) bajó de **0.061 a 0.052** [1][4][6].\n\nEsto representa una mejora adicional del **14.8%** respecto al Modelo A, que utilizaba únicamente los 14 canales espectrales [4]. En conjunto, la aplicación del modelo con temperatura logró una reducción del error del **71.7%** en comparación con las mediciones del sensor AS7265x sin corregir (que tenían un RMSE de 0.184) [4][6].\n\n**Fuentes**\n- [1] SpectraNode: An Embedded TinyML Platform for Autonomous Nonlinear Spectral Correction in Controlled-Environment Agriculture, p. 10\n- [4] SpectraNode: An Embedded TinyML Platform for Autonomous Nonlinear Spectral Correction in Controlled-Environment Agriculture, p. 8\n- [6] SpectraNode: An Embedded TinyML Platform for Autonomous Nonlinear Spectral Correction in Controlled-Environment Agriculture, p. 1"], ["user", "¿Cuánta memoria ocupa ese modelo en el Arduino?"]], "busca": ["≈6 kB", "approximately 6 kB", "≈7 kB", "7 kB of"], "control": ["¿Cuánta memoria ocupa el modelo de SpectraNode en el Arduino Nano 33 BLE Sense?", "How much memory does the SpectraNode model use on the Arduino Nano 33 BLE Sense?"]}, "N15": {"turnos": [["user", "¿Qué sensores usa el algoritmo de sincronización multisensor?"], ["assistant", "El algoritmo de sincronización y reducción de datos multisensor utiliza los siguientes tres sensores:\n\n*   **SCD40** (que mide CO₂, temperatura y humedad) [9].\n*   **BME688** (que mide temperatura, humedad, presión y resistencia de gas) [9].\n*   **AS7341** (que mide el espectro de luz visible y el canal Clear) [9].\n\n**Fuentes**\n- [9] Algoritmo de sincronización y reducción de datos multisensor para sistemas IoT basados en microcontroladores, p. 3"], ["user", "¿Cada cuánto toma muestras el más lento?"], ["assistant", "El sensor más lento es el **SCD40**, el cual tiene un intervalo medio de **4.78 s** [6].\n\n**Fuentes**\n- [6] Algoritmo de sincronización y reducción de datos multisensor para sistemas IoT basados en microcontroladores, p. 3"], ["user", "¿Y cuánta memoria ocupa el estado del algoritmo?"]], "busca": ["96 bytes"], "control": ["¿Cuánta memoria ocupa el estado del algoritmo de sincronización y reducción de datos multisensor?"]}}''')

SQL_DATO = """SELECT d.titulo, f.pagina_inicio, f.pagina_fin, f.texto, 1 - (f.embedding <=> %(v)s::vector) AS sim
FROM fragmentos f
JOIN ingestas i ON i.id = f.ingesta_id AND i.activa AND i.perfil = %(perfil)s
JOIN documentos d ON d.id = f.documento_id AND d.vigente AND d.nivel_acceso = 'coriot'
WHERE f.texto ILIKE ANY(%(patrones)s)"""
SQL_PUESTO = """SELECT count(*) + 1 FROM fragmentos f
JOIN ingestas i ON i.id = f.ingesta_id AND i.activa AND i.perfil = %(perfil)s
JOIN documentos d ON d.id = f.documento_id AND d.vigente AND d.nivel_acceso = 'coriot'
WHERE 1 - (f.embedding <=> %(v)s::vector) > %(sim)s"""


def corto(t, n=60):
    return t if len(t) <= n else t[: n - 1] + "…"


def paginas(f):
    return f"p. {f.pagina_inicio}" if f.pagina_inicio == f.pagina_fin else f"pp. {f.pagina_inicio}-{f.pagina_fin}"


def tiene_dato(texto, busca):
    return any(b.lower() in texto.lower() for b in busca)


async def buscar(client, con, consulta, busca):
    """Top K como la API, más el puesto exacto (sobre toda la base) de cada fragmento con el dato."""
    v = await rag.vectorizar(client, consulta)
    filas = await (await con.execute(rag.SQL, {"v": v, "perfil": rag.PERFIL, "k": rag.K})).fetchall()
    top = [rag.Fragmento(*f) for f in filas]
    patrones = [f"%{b}%" for b in busca]
    datos = await (await con.execute(SQL_DATO, {"v": v, "perfil": rag.PERFIL, "patrones": patrones})).fetchall()
    puestos = []
    for titulo, pi, pf, texto, sim in datos:
        puesto = (await (await con.execute(SQL_PUESTO, {"v": v, "perfil": rag.PERFIL, "sim": sim})).fetchone())[0]
        puestos.append((puesto, sim, titulo, pi, pf))
    return top, sorted(puestos)


def mostrar(nombre, consulta, top, puestos, busca):
    print(f"\n  [{nombre}] {consulta}")
    for n, f in enumerate(top, 1):
        marca = "  <-- DATO" if tiene_dato(f.texto, busca) else ""
        print(f"    {n:2d}. {f.similitud:.3f}  {corto(f.titulo)} ({paginas(f)}){marca}")
    for puesto, sim, titulo, pi, pf in puestos:
        dentro = "DENTRO de los 10" if puesto <= rag.K else "FUERA de los 10"
        print(f"    → fragmento con el dato ({corto(titulo, 40)}, p. {pi}): puesto {puesto}, similitud {sim:.3f} — {dentro}")


async def main():
    pool = await rag._obtener_pool()
    async with httpx.AsyncClient(timeout=120) as client, pool.connection() as con:
        for nombre, c in CONVERSACIONES.items():
            busca = c["busca"]
            print("=" * 100)
            print(f"{nombre}: busca un fragmento que contenga {busca}")
            datos = await (await con.execute(SQL_DATO, {"v": "[" + ",".join(["0"] * 1024) + "]", "perfil": rag.PERFIL,
                                                         "patrones": [f"%{b}%" for b in busca]})).fetchall()
            for titulo, pi, pf, texto, _ in datos:
                i = min((texto.lower().find(b.lower()) for b in busca if b.lower() in texto.lower()), default=0)
                print(f"  Fragmento con el dato: {corto(titulo, 70)} (p. {pi}-{pf}), {len(texto)} caracteres; "
                      f"el dato está en el carácter {i}: «…{texto[max(0, i - 120):i + 60]}…»")
            mensajes = [SimpleNamespace(role=r, content=t) for r, t in c["turnos"]]
            pregunta = rag.ultima_pregunta(mensajes)
            reformuladas = [await rag.reformular(client, mensajes) for _ in range(3)]
            print("\n  Reformulaciones de gemma (3 intentos):")
            for r in reformuladas:
                print(f"    - {r}")
            top_p, puestos_p = await buscar(client, con, pregunta, busca)
            mostrar("pregunta tal cual", pregunta, top_p, puestos_p, busca)
            top_r, puestos_r = await buscar(client, con, reformuladas[0], busca)
            mostrar("reformulada", reformuladas[0], top_r, puestos_r, busca)
            final = rag._unir(top_r, top_p)
            entra = any(tiene_dato(f.texto, busca) for f in final)
            print(f"\n  UNIÓN (lo que recibe gemma para responder): el dato {'SÍ' if entra else 'NO'} está entre los {rag.K} fragmentos")
            for consulta in c.get("control", []):
                top_c, puestos_c = await buscar(client, con, consulta, busca)
                mostrar("control, pregunta escrita completa a mano", consulta, top_c, puestos_c, busca)
    await rag.cerrar()


asyncio.run(main())
