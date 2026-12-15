# Pruebas
- 2026-10-19 nvidia-smi en el host: OK (driver 595.99.02)
- 2026-10-20 docker run hello-world: OK
- 2026-10-20 docker run --rm --gpus all ubuntu nvidia-smi: OK, el contenedor ve la GPU

## 2026-10-20 - Ollama: arranque tras reinicio
- Resultado: OK. Servicio enabled y active a los 3 min del arranque, escucha solo en 127.0.0.1:11434, usuario coriot-ia en el grupo ollama.
- VRAM en reposo tras el reinicio: 469 MiB (driver 595.99.02).
- Pendiente: confirmar con un modelo que usa la GPU.

## 2026-10-20 - Ollama y LM Studio: arranque conjunto tras reinicio
- Resultado: OK. ollama y lmstudio enabled y active a los 2 min del arranque.
- Escucha: 127.0.0.1:11434 (Ollama), 127.0.0.1:1234 (LM Studio API), 127.0.0.1:41343 (puerto interno de llmster, repetido tras reinicio).
- Las dos APIs responden. LM Studio solo lista un modelo de embeddings; aún no hay modelos de chat en ninguno.
- VRAM en reposo: 463 MiB (driver 595.99.02).
- Pendiente: confirmar uso real de GPU en ambos motores con un modelo (soporte Blackwell sin verificar).

## 2026-10-26 - Ollama + gemma4:12b (prueba 1, contexto 4096)
- Modelo: gemma4:12b, 11.9B parámetros, Q4_K_M, ~8 GB en disco. Capacidades: visión, herramientas, thinking (activado por defecto).
- Ollama usa la GPU: ollama ps indica 100% GPU (confirma Blackwell + driver 595.99.02).
- VRAM: 492 MiB antes, 9205 MiB con el modelo cargado (contexto 4096). Libres con él cargado: ~7 GiB.
- Velocidad: primera vez en frío 38.9 tok/s y 54 s en total (carga 25.7 s); en caliente 62.9 tok/s, carga ~0.
- Descarga: tras ~5 min sin uso el modelo sale de la VRAM y vuelve a ~500 MiB.
- Dato NO fiable: prompt eval rate (21 de 26 tokens venían de caché). Falta medir con un prompt largo.
- Pendiente para gemma: contexto mayor (VRAM), RAM, prompt largo, español/inglés, código, imagen.

## 2026-10-26 - Ollama + gemma4:12b (mediciones completas)
- Contexto 16384: 100% GPU, VRAM 10143 MiB (vs 9206 MiB con 4096). Libres ~6 GiB.
- Documento largo (lmstudio-install.sh, 5812 tokens, contexto 16384): lectura 4.34 s (~1340 tok/s), generación 789 tokens en 12.86 s (~61 tok/s, incluye thinking), VRAM 10156 MiB. Resumen en español correcto (verificado contra el script).
- RAM: 6.2 GiB usados con el modelo cargado, 4.7 GiB sin él: ~1.5 GiB por el modelo.
- Observaciones: la primera petición en frío es más lenta (carga + calentamiento); thinking activado por defecto consume muchos tokens.
- Método a repetir con Qwen y Ministral: mismo documento, mismo contexto (16384), VRAM antes/durante, RAM cargado/descargado.
- Pendiente: contexto mayor de 16384, concurrencia (varios usuarios), evaluación de calidad con prompts reales.

## 2026-10-26 - Ollama + qwen3.5:9b (mismo método que gemma)
- Modelo: qwen3.5:9b, 9.0B, Q4_K_M, visión confirmada, tools, thinking (por defecto). Proyector de visión 456M.
- Contexto 16384, 100% GPU. VRAM: 640 MiB antes (algo alta), 7567 MiB cargado. Libres ~8.5 GiB.
- Documento largo (5417 tokens): lectura 2.6 s (~2080 tok/s), generación 1044 tokens en 23.32 s (~45 tok/s), total 25.9 s. Calentamiento: carga 5.98 s.
- RAM: 4.4 GiB antes, 5.3 GiB cargado: ~0.9 GiB por el modelo.
- Resumen en español correcto (verificado contra el script; menor imprecisión sobre el orden de validación de dependencias).
- Comparado con gemma4:12b: Qwen usa ~2.6 GiB menos de VRAM y lee más rápido; Gemma genera más rápido (61 vs 45 tok/s) y termina antes el mismo resumen (17.2 vs 25.9 s) por menos thinking. Una sola ejecución cada uno, no concluyente.
- gemma4:12b y qwen3.5:9b NO caben a la vez en VRAM: cambiar de uno a otro implica descargar y cargar. Tiempo de cambio sin medir.

## 2026-10-26 - Ollama: cambio de modelo (qwen3.5:9b -> gemma4:12b)
- Con qwen cargado, una petición a gemma tardó 5.6 s en total (incluye responder una palabra con thinking).
- Ollama descargó qwen automáticamente y dejó solo gemma (ollama ps), 100% GPU, VRAM 9867 MiB.
- Para cambiar de modelo en la API basta con indicar su nombre; no hay que descargar nada a mano.
- Límite: probablemente archivos en caché de Linux; con disco frío podría ser más lento.

## 2026-10-27 - API: pruebas de aceptación
- Sin clave y con clave falsa: 401 (en /v1/models y /v1/chat/completions).
- Con clave real: chat con gemma4:12b y qwen3.5:9b cambiando solo el campo model, en local y desde el portátil (192.168.14.45) por la red.
- Firewall: antes de la regla, timeout desde el portátil; después de la regla, responde.
- Reinicio completo: Ollama, LM Studio, Docker y el contenedor de la API vuelven solos; ufw activo con su regla; el portátil alcanza /health.
- Incidencia: PowerShell 5.1 enviaba el cuerpo en Latin-1 y la API respondía "error parsing the body"; solución: enviar bytes UTF-8 con charset. Las tildes de la respuesta se ven mal en esa consola (sin comprobar la causa).
- Pendiente: pruebas automáticas con pytest, prueba de carga con 7 usuarios, dónde alojar el repositorio, adaptador de LM Studio, evaluación de calidad con prompts reales, Ministral.

## 2026-10-27 - Sección 2: tabla de consumo y latencia (Q4_K_M, contexto 16384, 100% GPU)
| Motor | Modelo | VRAM total medida (base) | RAM del modelo | Lectura del doc (~5.4-5.8K tokens) | Generación |
|---|---|---|---|---|---|
| Ollama | gemma4:12b | 10143-10156 MiB (~490) | ~1.5 GiB | ~1340 tok/s | ~61 tok/s (con thinking) |
| Ollama | qwen3.5:9b | 7567 MiB (640) | ~0.9 GiB | ~2080 tok/s | ~45 tok/s (con thinking) |
| LM Studio | qwen/qwen3.5-9b | 7380 MiB (464) | ~0.4-0.6 GiB | n/d | ~41-45 tok/s (thinking no se apaga) |

- LM Studio funciona con la Blackwell: GPU al 100% y 70 W en inferencia. Carga 2.5 s (con caché de Linux).
- Coexistencia: qwen en Ollama + qwen en LM Studio = 14169 de 16311 MiB (quedan ~2.1 GiB). gemma4:12b no cabría en Ollama mientras LM Studio tenga qwen cargado (sin probar). LM Studio mantiene el modelo cargado; Ollama lo descarga a los 5 min.
- Simultaneidad (una ejecución): Ollama 45.5 -> 21.9 tok/s mientras LM Studio trabajaba; la GPU compartida es el cuello de botella, dos motores no suman capacidad.
- Cambio entre modelos en Ollama: ~5.6 s.
- LM Studio por esta ruta razona siempre: 201 de 206 tokens para decir "listo"; 3534 tokens para contar hasta 100 (riesgo de latencias altas).
- Pendiente de la sección 2: evaluación con prompts reales (ES, EN, cruzadas, código, imagen), elegir modelos definitivos, Ministral.

## 2026-10-27 - Evaluación con 7 preguntas de robótica y mecatrónica
- Archivos: docs/prompts_eval.txt, docs/eval_resultados.md, programa api/tools/evaluar.py. Una sola ejecución por modelo; puntuó Claude con rúbrica 0-2 x 4 criterios (máx. 56) y ejecutó el código.
- Total: gemma4:12b (Ollama) 50; qwen3.5:9b (Ollama) 48; qwen3.5:9b (LM Studio, con razonamiento) 47.5. Diferencias dentro del ruido.
- Tiempo total: gemma 56.7 s; qwen Ollama 81.5 s; qwen LM Studio 403.2 s.
- Gemma falló CRUZADA (anunció 15 pines para SPI y luego dijo 7). Qwen fue más verboso e impreciso en ES-1 y CODIGO-2 y su resumen en Ollama perdió las cifras.
- Promedio móvil: gemma devuelve ventanas completas; qwen devuelve ventanas parciales al inicio.
- El razonamiento de LM Studio no mejoró la calidad y costó ~5x el tiempo.
- Límites: preguntas generales, una ejecución, sin imágenes. Falta evaluar con documentos del laboratorio.

## 2026-10-27 - LM Studio: razonamiento controlable
- reasoning_effort: "none" apaga el razonamiento en LM Studio (llmster 0.0.25+1): "listo" pasa de 4.7 s y 207 tokens a 0.2 s y 3 tokens. enable_thinking=false por chat_template_kwargs se IGNORA (mismo fallo que un informe público de LM Studio con Qwen3.5).
- Evaluación de 7 preguntas con LM Studio sin razonamiento: 84.9 s en total (antes 403.2 s), 45.5/56 puntos.
- Fallos: CODIGO-1 (el código devuelve ventanas parciales y su salida declarada es falsa, verificado ejecutándolo); CRUZADA (inventa un pin de interrupción de I2C); RESUMEN sin cifras.
- Ranking (una ejecución, dentro del ruido): gemma4:12b Ollama 50; qwen3.5:9b Ollama 48; qwen LM Studio con razonamiento 47.5; qwen LM Studio sin razonamiento 45.5.
- Para la API: el adaptador de LM Studio debe enviar reasoning_effort "none" por defecto.

## 2026-10-27 - API con dos motores (v0.2.1)
- GET /v1/models lista los modelos de Ollama y LM Studio (sin embeddings). Chat a qwen/qwen3.5-9b (LM Studio, 0.16 s con el modelo ya cargado) y a qwen3.5:9b (Ollama, 1.9 s) por la misma API, HTTP 200 en ambos.
- Conflicto de VRAM: con qwen cargado en LM Studio, gemma4:12b responde por Ollama al 100% GPU (4.76 s), pero la VRAM llega a 15453/16311 MiB (margen ~858 MiB). La predicción inicial de que no cabría era incorrecta; ocupó menos que cuando estaba sola (sin explicar).
- Vigilante: la API descarga de LM Studio los modelos sin uso durante 300 s (LMSTUDIO_IDLE_S). Verificado: tras 6 min sin uso lms ps queda vacío.
- LM Studio sin razonamiento por defecto vía reasoning_effort none; carga con contexto 16384 por /api/v1/models/load (la carga automática de LM Studio usa 8192).

## 2026-10-29 - Pruebas automáticas de la API (pytest)
- 20 pruebas, 20 pasadas en 0.07 s (api/tests, ejecutadas con api/tools/correr_pruebas.sh en un contenedor con la imagen compose-api).
- Cubren: auth (sin clave y clave falsa), listado de modelos de ambos motores sin embeddings, chat por Ollama y por LM Studio, razonamiento apagado, carga y recarga del modelo de LM Studio con contexto 16384, y errores 400, 404, 422, 502, 503 y 504.
- Los motores están simulados: no prueban los motores reales (eso se verifica a mano con tools/preguntar.py).
- Aviso: Starlette marca como en desuso usar httpx con su TestClient; sin impacto con las versiones fijadas.

## 2026-10-29 — Comparación final de modelos (Ollama, Q4_K_M, contexto 16384, think false)
| Modelo | VRAM (MiB) | Lectura (tok/s) | Generación (tok/s) | 7 prompts (s) | Puntaje /56 | Estado |
|---|---|---|---|---|---|---|
| gemma4:12b | ~10150 | ~1340 | ~61 | 56,7 | 50 | Por defecto |
| qwen3.5:9b | 7567 | ~2080 | ~45 | 81,5 | 48 | Alternativa ligera |
| ministral-3:8b | 8628 | 2232 | 43,8 | 84,8 | 42 | Descartado y borrado |
| ministral-3:14b | 11728 con escritorio (~11250 netos), 100% GPU | no medida | no medida | 123,7 | 52 | Descartado y borrado |
Notas: una sola corrida por modelo y un solo evaluador, así que diferencias de 2 a 3 puntos son ruido. Para ministral-3:14b la RAM no se midió (el comando no encontró el proceso del modelo) y no se hizo la prueba de documento de ~6000 tokens. Detalle de respuestas en eval_resultados.md.

## 2026-11-03 - Enrutador automático con motores reales (v0.3.0)
| Petición (model auto) | Perfil | Modelo | Tiempo | Tokens prompt/gen |
|---|---|---|---|---|
| "hola" | rapido | gemma4:12b | 8,70 s (incluye cargar gemma en frío) | 14/11 |
| "¿Qué es un controlador PID? Responde en una frase." | general | gemma4:12b | 1,07 s | 26/46 |

## 2026-11-03 - Streaming con motor real (v0.4.0)
- auto, "Explica en 3 frases qué es un controlador PID.": perfil general, gemma4:12b, primer token 3,65 s, total 5,62 s, 25/103 tokens. El texto apareció de forma progresiva.
- El primer token probablemente incluye la carga de gemma (llevaba más de 5 min sin uso). Falta medirlo con gemma ya cargada y probar el streaming con LM Studio real.

## 2026-11-03 - Pruebas automáticas (pytest): 35
- 35 pasadas en 0,13 s. Nuevas: 10 del enrutador (perfiles, qwen si falta gemma, LM Studio si Ollama cae, analisis activa razonamiento, 400 y 503, modelo explícito sin enrutador) y 6 de streaming (Ollama, LM Studio, auto, 404 antes de empezar, corte a mitad con evento de error, cola liberada).
- Se sustituyó la prueba que esperaba 400 al pedir streaming. El simulador de motores ahora responde por trozos y puede cortar a mitad (motores.corte).

## 2026-11-04 - Open WebUI con la API (navegador en la workstation)
- Selector de modelos: auto, auto:rapido, auto:general, auto:analisis, gemma4:12b, qwen3.5:9b y qwen/qwen3.5-9b.
- Pregunta con auto (PID en 3 frases): perfil general, gemma4:12b, streaming visible; primer token 6,20 s (gemma en frío, cumple el criterio de menos de 15 s), total 8,46 s, 24/135 tokens.
- Segunda pregunta (una compañera pidió una gráfica en Python): primer token 0,23 s, total 12,32 s, 177/793 tokens (~64 tok/s). Respuesta correcta.
- Una sola línea de chat por pregunta en el registro de la API: las tareas en segundo plano de Open WebUI no generan peticiones extra.
- Las peticiones aparecen como usuario=openwebui; el reenvío del usuario de Open WebUI a la API aún no se ha comprobado.

## 2026-11-04 - Consumo de CPU, RAM y GPU (API + Open WebUI + Ollama con gemma4:12b)
| | Reposo | Generando (gemma4:12b, streaming) |
|---|---|---|
| CPU total (24 núcleos) | 0,3 % en uso | 10,6 % en uso (89 % libre) |
| Proceso llama-server (Ollama) | sin modelo | ~250 % (≈2,5 núcleos), ~2 GiB residentes (1,5 GiB compartidos) |
| RAM del sistema | 4,7 GiB de 62 | 5,5 GiB de 62 |
| Contenedor API | 75 MiB, 0,2 % CPU | 76 MiB, 0,9 % CPU |
| Contenedor Open WebUI | 666 MiB, 0,6 % CPU | 665 MiB, 0,3 % CPU |
| GPU | 517 MiB, 0 %, 9 W, 32 °C | 9823 MiB, 95 %, 70 W, 46 °C |
- Consulta corta en frío (carga de gemma): 3,87 s. Respuesta larga: primer token 0,10 s, 1021 tokens en 17,40 s (~59 tok/s).
- Conclusión: el límite es la GPU; la CPU no es nula (≈2,5 núcleos por la inferencia) pero sobra; la RAM queda por debajo de la estimación del documento (6–6,5 GiB).
- Salvedad: una sola muestra con Firefox abierto en la workstation. Se repetirá en la prueba de carga (sección 4).

## 2026-11-04 - Prueba general con tools/prueba_carga.py (datos completos en docs/pruebas_carga.csv)
Método: consultas en streaming por la API, máx. 400 tokens por respuesta, 7 preguntas variadas (saludo, explicación, código, inglés, tabla, explicación larga, técnica); calentamiento previo; tokens aproximados por trozos del stream; VRAM, GPU, CPU y RAM medidas cada 0,5 s. Mide velocidad y consumo, no calidad.

### Cada modelo por separado (1 usuario x 7 preguntas, GPU vaciada antes de cada uno)
| Modelo | Motor | tok/s | Primer token mediana | Respuesta mediana / máx. | VRAM máx. | CPU media | Carga en frío |
|---|---|---|---|---|---|---|---|
| gemma4:12b | Ollama | 60,0 | 0,14 s | 3,9 / 6,9 s | 9835 MiB | 10,9 % | 3,5 s |
| ministral-3:8b | Ollama | 47,8 | 0,04 s | 7,0 / 8,0 s | 8647 MiB | 10,8 % | 2,6 s |
| qwen/qwen3.5-9b | LM Studio | 43,7 | 0,13 s | 4,6 / 9,1 s | 7451 MiB | 4,7 % | 4,4 s |
| qwen3.5:9b | Ollama | 42,8 | 0,12 s | 4,3 / 8,8 s | 7439 MiB | 10,9 % | 4,5 s |
- ministral reinstalado el 4-nov para comparar; responde más largo (llega más al tope de 400 tokens). Primer streaming con LM Studio real: sin errores.

### Varios usuarios a la vez (gemma4:12b, 2 preguntas por usuario, MAX_CONCURRENTES=2)
| Usuarios | Primer token mediana / máx. | Respuesta mediana / máx. | tok/s totales | Errores |
|---|---|---|---|---|
| 1 | 0,14 / 0,17 s | 3,9 / 6,9 s | 60,0 | 0/7 |
| 2 | 1,4 / 5,8 s | 4,4 / 8,0 s | 65,0 | 0/4 |
| 4 | 9,3 / 15,5 s | 13,8 / 17,6 s | 62,4 | 0/8 |
| 7 | 26,9 / 33,2 s | 29,7 / 36,6 s | 58,7 | 0/14 |
- La velocidad total no sube con más usuarios: Ollama atiende prácticamente de una en una aunque la API deje pasar 2. Con 7 usuarios a la vez, el último espera ~33 s el primer token (sin RAG). RAM máx. 8,1 GiB.

### Dos modelos a la vez (2 usuarios por modelo, en paralelo)
| Combinación | ¿Caben? | VRAM máx. | tok/s totales | Primer token máx. |
|---|---|---|---|---|
| gemma4:12b (Ollama) + qwen/qwen3.5-9b (LM Studio) | Sí, justo | 15794 MiB | 23,7 + 36,4 = 60,1 | 10,4 s |
| ministral-3:8b (Ollama) + qwen/qwen3.5-9b (LM Studio) | Sí, justo | 15564 MiB | 23,3 + 23,2 = 46,5 | 6,6 s |
| gemma4:12b + qwen3.5:9b (ambos Ollama) | No: intercambio en la GPU | 9835 MiB | 17,1 + 18,3 = 35,4 | 21,5 s |
- Dos modelos a la vez no suman capacidad (como mucho igualan a uno solo); el intercambio de modelos casi la reduce a la mitad. Con dos modelos cargados no queda VRAM para embeddings. Sin errores en ninguna combinación.

## 2026-11-23 · RAG: conjunto de evaluación v1
- Archivo: ~/coriot_ia/data/evaluacion/preguntas_piloto.csv (separador ;, UTF-8).
- 27 preguntas sobre los 9 documentos piloto de ~/coriot_ia/data/piloto:
  - 14 de dato.
  - 4 cruzadas (en español sobre los artículos en inglés).
  - 4 de explicación.
  - 2 de comparación entre documentos.
  - 3 sin respuesta (para comprobar que el sistema no invente).
- Columnas: id, pregunta, tipo, documento, pagina (página del visor de PDF), respuesta_esperada.
- Uso: medir la búsqueda (fases 3-6: documento y página correctos) y las respuestas (fase 7).
- Borrador preparado por Claude a partir de los PDF; páginas y respuestas revisadas por el usuario el 2026-11-23 (coinciden).

## 2026-11-23 · RAG fase 2: puerta de validación (superada)
- Persistencia: fila de prueba conservada tras eliminar y recrear el contenedor rag-db (volumen compose_rag-pgdata). Fila borrada después.
- rag_app: se conecta por TCP a 127.0.0.1:5432 y lee; CREATE TABLE rechazado ("permission denied for schema public").
- Red: desde el portátil por VPN (10.10.10.10), 5432 → TcpTestSucceeded False; 8000 → True.

## 2026-11-23 · RAG fase 3: comparación de embeddings
- Script ingest/tools/comparar_embeddings.py; resultado en data/evaluacion/resultados_embeddings_20261123.txt.
- 297 fragmentos provisionales (~1200 caracteres por página, solape 200) de los 9 PDF; 24 preguntas con respuesta y 3 sin respuesta.
- doc@5 = 100 % y doc@1 = 96 % en los tres modelos (el piloto es fácil a nivel de documento). pag@5: qwen3-emb 0.6b 79 %, bge-m3 71 %, qwen3-emb 4b 67 % (cada pregunta ≈ 4 puntos).
- La similitud no separa preguntas con y sin respuesta (0.6b: 0,680 frente a 0,657): la suficiencia no puede basarse solo en ella (fase 7).
- VRAM: gemma4:12b (ctx 4096) + bge-m3 + qwen3-emb 4b cargados a la vez = 13,1 GB de 16,3.

## 2026-11-23 · RAG fase 4: comparación de extractores
- Script ingest/tools/comparar_extraccion.py; resultado en data/evaluacion/resultados_extraccion_20261123.txt; texto en data/evaluacion/extraccion/.
- Mismas 24 preguntas y qwen3-embedding:0.6b: PyMuPDF 2 ms/pág, doc@1 96 %, pag@5 79 % (igual que la fase 3); pymupdf4llm 914 ms/pág, doc@1 100 %, pag@5 71 %; Docling 986 ms/pág, doc@1 100 %, pag@5 83 %.
- Revisión visual del usuario (1 = mejor): Docling 1.º en las tres muestras; pymupdf4llm falló en una tabla de IA620.
- Fórmulas (ingest/tools/probar_formulas.py, IA613): sin enriquecimiento 0,9 s/pág y 2 fórmulas sin decodificar; con enriquecimiento 3,1 s/pág y 0 sin decodificar; ecuación (1) correcta en LaTeX.

## 2026-11-23 · RAG fase 5: ingesta piloto (puerta superada)
- 9 documentos × 2 perfiles = 18 ingestas ok, en unos 2 minutos (extracción ~3 s/pág; f1000 reutiliza el texto).
- f500: 171 fragmentos, media 409 tokens (máx. 572). f1000: 81 fragmentos, media 888 (máx. 1045).
- Duplicados: reejecutar la ingesta → 18 "ya ingerido".
- Cascada (en transacción con ROLLBACK): borrar IA620 → 8 documentos / 16 ingestas / 237 fragmentos; tras ROLLBACK, 9 / 18 / 252.
- Limpieza: tras ampliar la regla a c, n, s, z quedan 0 tildes sueltas salvo la x con tilde de una fórmula de SpectraNode (correcta).
- Reprocesado con --forzar: 18 ingestas activas nuevas y 18 inactivas conservadas.

## 2026-11-23 · RAG fase 6: búsqueda en PostgreSQL (puerta superada)
- Script ingest/tools/evaluar_busqueda.py (como rag_app); resultados en data/evaluacion/resultados_busqueda_20261123.txt.
- k=5: semántica f500 doc@1 100 % / pag@5 83 %; f1000 96 % / 92 %. Palabras: 62-79 % / 67-71 %, falla las 4 cruzadas. Híbrida RRF: 83 % / 67-75 %.
- Comparación justa (misma cantidad de texto): f500 k=10 → doc@1 100 %, pag@10 96 %; f1000 k=5 → 96 % / 92 %.
- Híbrida ponderada (palabras 0,3 o 0,5): doc@1 83 %; con f1000 sigue fallando las cruzadas.
- Tiempo en PostgreSQL: ~1 ms por consulta semántica.

## 2026-11-23 · RAG fase 7: evaluación de coriot-documentos (API v0.5.0)
- Herramienta api/tools/evaluar_rag.py (27 preguntas por la API real, en streaming); respuestas en data/evaluacion/respuestas_rag_20261123.md.
- 24/24 con respuesta citan el documento esperado (incluidas 4 cruzadas ES→EN y 2 de comparación).
- 3/3 sin respuesta no inventan. La 26 (dosificador) dice "no hay evidencia" y cita las páginas donde el artículo indica que los resultados están pendientes; el script la marcó mal por exigir 0 fuentes y se corrigió el criterio.
- Primera palabra: mediana 4,1 s, máx. 6,1 s (límite 15 s). Respuesta completa: mediana 5,8 s. ~5000 tokens de contexto por pregunta.
- Pruebas automáticas de la API: 45/45. Probado también en Open WebUI (streaming, citas y Fuentes correctos).
- Revisión del contenido (Claude contra el texto de los artículos, confirmada por el usuario): ninguna respuesta inventa datos; cifras correctas. Observaciones menores: 14 generaliza un detalle (reinicio cada 10 min); 20 añade una cita a otro documento (el artículo de carbono) aunque el contenido es correcto; 23 incluye un trabajo ajeno (RFID) mencionado en los antecedentes del dosificador como si fuera del laboratorio.

## 2026-11-23 · ingesta.py con proyecto_id
- obtener_proyecto: existente → 2, nuevo → 4, vacío → None (con rollback, sin cambios en la base). OK.
- ingesta.py con el CSV del piloto: 9/9 «ya ingerido, se omite». OK.
- Nota: ON CONFLICT gasta un número de la secuencia aunque no inserte; los ids de proyectos pueden tener huecos. Es normal y sin efecto.

## 2026-11-24 · Fase 8.3: propuesta de metadatos con gemma4:12b
- Herramienta: `ingest/tools/proponer_metadatos.py` (página 1 con PyMuPDF + limpiar(), structured output de Ollama, temperatura 0, lista de proyectos existentes en el prompt). Detalle: `data/evaluacion/metadatos_gemma_20261124.md`.
- Aciertos: titulo 9/9, autores 9/9, idioma 9/9, anio 2/9, tipo 0/9, proyecto 2/9. Unos 3 s por documento (6,4 s el primero, con la carga del modelo).
- Causa: en los 7 del congreso el PDF no menciona el congreso en ninguna parte ni el año en la página 1; gemma respondió 0 y vacío (no inventó). Tipo invertido: llama «articulo» a los del congreso y «ponencia» a los de Engineering Proceedings (actas de ECSA-13); la distinción es una convención del laboratorio. Con los de MDPI acertó el proyecto ECSA-13 a partir de la lista.

## 2026-11-24 · API v0.6.0, parte 1 de la subida
- pytest: 72 pasan (45 anteriores + 27 nuevas en tests/test_subidas.py; base de datos, Open WebUI y gemma simulados).
- Prueba real con `api/tools/probar_subida.py` contra la API y PostgreSQL: login 200 (admin); IA620.pdf → repetido (documento 6) y descartado; PDF de prueba → revision; propuesta de gemma en 6 s, correcta y sin inventar año ni proyecto; sugerencias con los 2 proyectos y 8 tipos; confirmar → en_cola; limpieza de la subida de prueba. 9/9 OK.

## 2026-11-24 · API v0.6.0, parte 2 (documentos)
- pytest: 84 pasan (72 + 12 nuevas en tests/test_documentos.py).
- Prueba real con `api/tools/probar_documentos.py` sobre un documento temporal de 2 versiones (sin archivos ni fragmentos): listar, corregir (tipo normalizado y nota guardada), retirar (0 vigentes), restaurar, nueva versión (copia el título y fija la familia) y descartarla, borrar la v1 (la v2 queda como raíz y vigente) y borrar todas. 11/11 OK, sin restos.
- Primer intento fallido sin cambios en la base: el script no daba `ruta_archivo`, que es obligatoria (NOT NULL); corregido con rutas falsas en /tmp.

## 2026-11-24 · API v0.6.0, parte 3 (página)
- pytest: 87 pasan (84 + 3 de la página: cabeceras de seguridad, sin recursos externos ni innerHTML, fuera de la documentación).
- Probada en navegador (Chromium sin interfaz, base simulada): entrar, subir 2 PDF, avisos, datos del lote, confirmar todos, Mis documentos/Todos, corregir, panel de borrado, búsqueda y vista móvil (390 px sin desbordes); sin errores de JavaScript.
- Revisada por Kevin en su navegador: correcta. Pidió mostrar «Rol:» y una búsqueda por título o proyecto; añadidos.

## 2026-11-24 · Fase 8.5: servicio de ingesta
- Prueba de punta a punta con un PDF nuevo subido desde la página: propuesta, confirmación, «Procesando · página X de 4» con barra y aviso de «Listo». Documento 14: 4 páginas, 12 fragmentos, 10,7 s (Docling 8,2 s, incluida una fórmula en 3,5 s). Vigente, con proyecto e ingesta activa.
- El chat (coriot-documentos) responde bien sobre el documento nuevo cuando la pregunta nombra el trabajo. La búsqueda es sobre toda la base y solo usa la última pregunta: para preguntar por un documento concreto hay que nombrarlo.

## 2026-11-27 · Búsqueda con contexto
- Búsqueda (ingest/tools/evaluar_contexto.py, 11 conversaciones): documento correcto / página entre 10 → hoy 8/11 · 9/11; A juntar 11/11 · 8/11; B 9/11 · 7/11; B2 10/11 · 8/11; B2 + última pregunta 10/11 · 9/11. Reformulación: mediana 0,8 s.
- Por la API v0.7.0 (api/tools/probar_contexto.py, respuestas reales): 10/11 seguimientos citan el documento esperado (falla el 9, energía de la torre aeropónica). Primera palabra: turno 1 mediana 4,1 s; seguimiento 4,8 s (máx. 5,8 s). 91 pruebas pytest.

## 2026-11-27 · Título delante del fragmento (mejora 1)
- Búsqueda (ingest/tools/medir_busqueda.py), antes → después: preguntas sueltas documento 24/24 → 24/24, página 23/24 → 24/24; seguimientos documento 10/11 → 11/11, página 9/11 → 8/11.
- Respuestas: evaluar_rag 24/24 citan el documento y 3/3 no inventan (igual que antes), primera palabra mediana 4,0 s; probar_contexto 11/11 seguimientos citan el documento (antes 10/11; se arregla el de la energía de la torre aeropónica). Decisión: se mantiene.

## 27-nov-2026 — Limpieza de ingestas
- Antes: f1000 9 activas + 9 inactivas (81 + 81 fragmentos); f500 19 inactivas (354) + 10 activas (183).
- DELETE 37. La comprobación de que todos los documentos conservan su ingesta activa f500 pasó y se hizo COMMIT.
- Después: solo f500 activa, 10 ingestas, 183 fragmentos; el total de la tabla fragmentos también es 183.
- El servicio de ingesta arrancó sin errores.

## 2026-11-30 — Soporte de imágenes (API v0.7.1)
- pytest tras los cambios: 91 passed (sin pruebas específicas de imágenes todavía).
- Prueba real en Open WebUI con `auto` y una foto de un sensor (SparkFun AS7265x Spectral Triad): respuesta correcta.
- `coriot-documentos` con imagen: devuelve el mensaje de error 400 previsto.

## 2026-12-01 — API v0.7.2
- pytest: 100 passed (6 nuevas de imágenes, 2 del mensaje de sistema y 1 de fuentes sin duplicar; una prueba del RAG ajustada para ejecutarse sin mensaje de sistema).
- Real en Open WebUI: pedir una imagen con auto → explica que no puede y da alternativas; coriot-documentos con preguntas de seguimiento → una sola sección Fuentes; títulos automáticos en español.

## 2026-12-09 — Evaluación con imágenes (12 preguntas, 6 imágenes, una ejecución)
Rúbrica por respuesta: exactitud, completitud y sin invenciones, de 0 a 2 cada una (máximo 6 por pregunta, 72 por modelo); puntuó Claude y lo aprobó el usuario.
| Modelo | Puntaje | Tiempo total | Primera palabra |
|---|---|---|---|
| gemma4:12b | 60/72 (83 %) | 71,5 s | 0,5-3,4 s |
| qwen3.5:9b | 47/72 (65 %) | 128,8 s | 0,7-3,2 s |
Ambos leen muy bien tablas, cifras y diagramas de bloques (preguntas 9, 10 y 12 perfectas, incluido el cálculo de la reducción del 71 % del RMSE). Punto débil común: leer código en capturas de pantalla (los dos confundieron los modos RAW, WRAW y WCALIBRATED e inventaron funciones). En la foto real los dos especulan sobre qué es cada equipo; qwen mucho más (LiDAR, PLC, puertos inexistentes) y añade saludos y ofrecimientos innecesarios. La primera palabra llega en menos de 3,5 s con imágenes, dentro del criterio de 15 s. La pregunta 4 se redactó de forma ambigua y se corrigió en el CSV después de esta ejecución.

## 2026-12-09 — coriot-documentos con imágenes (Open WebUI, pregunta «¿Hemos trabajado con algo como esto en el laboratorio?»)
| Prueba | Versión | Resultado |
|---|---|---|
| Diagrama de flujo | manual y v0.8.0 | SpectraNode, pp. 5-7; afirmativo y correcto; primera palabra unos 6 s |
| Gráfica de espectros | manual y v0.8.0 | SpectraNode, pp. 8-9 (Figura 3, verificado por el usuario); la descripción salió cortada en la v0.8.0 |
| Foto del montaje | manual | SpectraNode, pp. 3-4, pero afirmó que la caja dorada (OHSP-350C) era el AS7265x |
| Foto del montaje | v0.8.0 | condicional y sin identificar la caja; citó además trabajos de carbono orgánico y paneles solares como relleno |
| Foto del montaje | v0.8.1 | solo SpectraNode; escribió «[Descripción de la imagen]» como cita |
| Foto del montaje | v0.8.2 | sin cita falsa, pero el relleno de paneles solares volvió: la misma foto da respuestas distintas en cada intento |
| Foto del montaje con pista («¿es este el montaje de medición espectral?») | v0.8.2 | solo SpectraNode, en condicional, prudente con la Figura 1 |
Conclusión: muy fiable con imágenes que tienen nombres o cifras; con fotos sin texto encuentra el documento correcto, pero puede añadir trabajos parecidos salvo que la pregunta dé una pista.

## 2026-12-10 — Archivos descargables (API v0.9.0)
- pytest: 148 pasan (115 anteriores y 33 nuevas en tests/test_archivos.py: limpieza de nombres, extensiones, tamaño, bloques ```, a qué modelos se ofrece la herramienta, creación y descarga con y sin streaming, máximo 3 archivos, descargas inválidas y caducidad).
- Desplegada primero con el interruptor apagado: /health ok, versión 0.9.0 y una pregunta normal con auto en Open WebUI respondió como siempre.
- Con el interruptor encendido, en Open WebUI con gemma4:12b: un .ino para parpadear el LED del pin 13 salió con «Archivo listo», se descargó con un clic y su contenido estaba completo y sin ```. Al pedir una página .html, gemma no usó la herramienta y ofreció formatos permitidos.
- Evaluación de cuándo usa la herramienta (6 peticiones, una ejecución): creó archivo en las 3 que lo pedían (.md, .csv, .py) y en ninguna de las otras 3 (explicación, pregunta y código de Arduino sin pedir archivo). 6/6.
- Observación: Chrome bloquea la descarga por llegar por HTTP y hay que confirmarla a mano; se resolverá con HTTPS.

## 2026-12-11/14 — Evaluación integral (detalle en EVALUACION_INTEGRAL_20261211.md)
| Bloque | Resultado |
|---|---|
| D Enrutador | 12/12 |
| F Robustez | 21/21 (una entrada de ~20k tokens se recorta en silencio a 8195) |
| H Caídas | 20/21 (H2: carga con error 500 justo después de reiniciar LM Studio) |
| E Archivos | 16/18 (A7 solo crea led.h) |
| B RAG | B1 27/27 en contenido, 21/24 con la página exacta; B2 10/11 (falla S8); B3 correcto salvo el 3.er turno de N15 |
| C Imágenes | gemma 63/72, qwen 48/72 (13,9 tok/s, en parte en CPU); RAG con imagen 4/4 |
| A Texto | gemma 124/132, qwen Ollama 94, qwen LM Studio 82 |
| R Referencias | Solo un DOI correcto (YOLO); el resto, inventados o de otro tema |
| G Carga | 810 peticiones, 0 errores. Mediana de la primera palabra: 0,78 s (1 usuario), 1,83 s (3), 17,7 s (7), 35,7 s (12); techo de ~13-14 peticiones/min |

## 2026-12-14 — Prueba real de la v0.9.1 (evaluacion/prueba_v091.py): 16/16
- Unos 15 000 tokens pasan; unos 20 000 dan 400 (estimado 17 782, límite 16 304).
- 6 consultas a la vez en streaming: todas 200, 4 vieron el aviso de cola; el seguimiento no menciona la cola.
- Responden en inglés: auto, qwen3.5:9b y coriot-documentos (N7 ahora correcta y en inglés).
- gemma y qwen: 0 DOI, remiten a buscadores. auto con imagen → gemma. gemma expira a los 30 min.
- LM Studio con gemma en GPU: 503 en 5,1 s. Con la GPU libre: carga y responde en 2,5 s; el vigilante lo descarga a los 80 s.

## 2026-12-14 — Respaldo con Ollama parado (probar_respaldo.py)
- Directo a LM Studio: carga de google/gemma-4-12b con contexto 16384 en 2,6 s; texto bien en 2,3 s; imagen → 400 "terminated".
- Con Ollama parado, auto responde con google/gemma-4-12b: pregunta general (primera palabra 2,9 s con la carga, total 4,9 s), saludo (0,2 s) y pregunta en inglés respondida en inglés (0,2 s). Ollama vuelve a ok al terminar.

## 2026-12-14 — Paralelismo de Ollama (carga_paralelo.py, mismas preguntas que el bloque G del 11-12)
| Prueba | Peticiones | Primera palabra mediana / p90 | Más de 15 s | Errores |
|---|---|---|---|---|
| 7 usuarios, 1 a la vez (G3 11-12) | 148 | 17,7 / 31,1 s | 88 (59 %) | 0 |
| 7 usuarios, 2 a la vez | 219 | 5,6 / 11,9 s | 8 (4 %) | 0 |
| 7 usuarios, 3 a la vez | 219 | 3,2 / 10,0 s | 4 (2 %) | 0 |
| 12 usuarios, 1 a la vez (G4 11-12) | 166 | 35,7 / 57,1 s | 162 (98 %) | 0 |
| 12 usuarios, 3 a la vez | 282 | 12,4 / 21,0 s | 98 (35 %) | 0 |
- Capacidad: de ~13-14 a ~22 consultas por minuto. Con 7 usuarios el sistema ya atiende al ritmo de los usuarios (219 en las dos pruebas). Límite cómodo estimado: 8-10 usuarios activos a la vez.

## 2026-12-15 — Diagnóstico de los seguimientos S8 y N15.3 y experimento K=10 / K=15
- evaluacion/diagnostico_seguimientos.py (con las conversaciones reales del 11-12): la reformulación de gemma es correcta y estable (3/3 idénticas, añade el documento). Falla la búsqueda: el fragmento con el dato queda fuera de los 10. N15.3 ("96 bytes", última frase de un resumen de 1800 caracteres): puesto 13 con la reformulada, 11 con la pregunta escrita a mano. S8 ("≈6 kB", artículo en inglés; EnviroSpectra ocupa los primeros puestos): puesto 20 con la reformulada, 21-23 escrita a mano en español o en inglés.
- evaluacion/experimento_k.py (49 casos con documento esperado, búsqueda igual que la API): K=10 → documento 49/49, página 36/36, mediana 4055 tokens de fragmentos, 0 fragmentos ajenos. K=15 → igual en documento y página, solo gana N15.3; 5990 tokens (+48 %), mediana 1 fragmento ajeno (hasta 10 de 15). S8 no se resuelve con ninguno.
- Las páginas contiguas citadas en la evaluación (P7, P10, P22) no son de la búsqueda: la página correcta estaba entre los 10 fragmentos; fue gemma quien citó la de al lado.

## 2026-12-15 — Varios archivos por respuesta
- Experimento directo con gemma (5 pedidos × 3): herramienta de un archivo 6/15 (4 respuestas dicen haber creado archivos que no creó); con una frase extra en el sistema 8/15 (5 falsas); con lista de archivos 15/15 (0 falsas, 0 archivos sin pedirlos).
- Prueba real v0.9.2 a través de la API (evaluacion/prueba_v092.py, 5 pedidos × 3, uno de cada tres en streaming, con descarga): 15/15 (2, 3 y 2 archivos, un .ino suelto y ninguno cuando no se pide).
- Nota: el código generado puede traer errores (en la evaluación, «#include <stdint_h>»); hay que revisarlo antes de usarlo.

## 2026-12-15 — Visión de gemma en LM Studio y avisos de la v0.9.3
- evaluacion/probar_vision_lmstudio.py: google/gemma-4-12b tiene el proyector de visión (mmproj BF16, 175 MB; LM Studio marca vision: true). Responde bien con imagen de 64×64 y con la foto reducida a 645×701 JPEG ("4 luminarias"), pero con la foto original de 1290×1401 PNG (1,6 MB) su motor se cae ("terminated" y luego "fetch failed"). qwen/qwen3.5-9b en LM Studio procesa las tres. Sin reasoning_effort: none, ambos devuelven la respuesta vacía con pocos tokens (la API ya lo envía siempre).
- Prueba real v0.9.3 con Ollama parado: imagen con auto → 503 con el aviso nuevo; coriot-documentos → 503 con el aviso nuevo; texto con auto → 200 con google/gemma-4-12b. Ollama vuelve a ok.
