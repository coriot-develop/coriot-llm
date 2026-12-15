# Decisiones
- 2026-10-20 Docker Engine desde el repositorio oficial de Docker (no docker.io de Ubuntu)
- 2026-10-20 Usuario NO agregado al grupo docker por ahora (equivale a root); se usa sudo
- 2026-10-20 Estructura de carpetas: ~/coriot_ia/{docs,compose,api,ingest,data,backups,secrets}; secretos fuera de git
- 2026-10-20 Acceso a la API: compañeros desde cualquier equipo de la red del laboratorio, con API key por usuario; motores solo internos

## 2026-10-20 - Motores de inferencia
- Motores: Ollama y LM Studio (requisito). vLLM queda fuera; se podría evaluar más adelante como mejora, con mediciones.
- El balanceador distribuye consultas entre instancias de ambos motores y puede combinarlos.

## 2026-10-20 - LM Studio como servicio
- LM Studio se ejecuta sin interfaz (llmster) bajo systemd (lmstudio.service, usuario coriot-ia), siguiendo la guía oficial.
- El servicio no carga ningún modelo al arrancar; la carga de modelos se decide al elegirlos.

## 2026-10-26 - Cómo FastAPI alcanza a los motores
- Decisión: FastAPI en Docker con network_mode: host. Los motores no se modifican y siguen solo en 127.0.0.1.
- Prueba: un contenedor con red normal NO conecta con 127.0.0.1:11434; con --network host SÍ (responde "Ollama is running").
- Consecuencia: el contenedor ve todo lo que escucha en 127.0.0.1 del equipo; mantenerlo mínimo. Su puerto de entrada se controla con ufw (con Docker normal, los puertos publicados se saltan ufw).
- Plan alternativo: FastAPI directamente en el equipo, sin Docker.
- Descartadas: A (Ollama en IP del puente: más frágil) y B (0.0.0.0: contradice la decisión de no exponer los motores).

## 2026-10-27 - Modelos (propuesta, pendiente de confirmar por el responsable)
- Por defecto: gemma4:12b en Ollama. Alternativa ligera: qwen3.5:9b. LM Studio en reserva hasta limitar su razonamiento.
- gemma4:12b y qwen en LM Studio no caben a la vez en 16 GB; el balanceo entre motores con modelos distintos no es viable con esta GPU.

## 2026-10-29 — Modelos elegidos (Sección 2) — CONFIRMADA por el usuario
- Modelo por defecto: gemma4:12b (Ollama, Q4_K_M, contexto 16384). Motivo: 50/56 en la evaluación, el más rápido (56,7 s los 7 prompts, ~61 tok/s) y ~10150 MiB de VRAM.
- Alternativa ligera: qwen3.5:9b (Ollama y LM Studio, contexto 16384). 48/56, 7567 MiB de VRAM, el que menos ocupa. En LM Studio se usa sin razonamiento por defecto (reasoning_effort "none").
- Descartados y borrados: ministral-3:8b (42/56, más lento que gemma y errores en el resumen y en la salida esperada del código) y ministral-3:14b (52/56, 123,7 s y ~11250 MiB; la ventaja sobre gemma está dentro del ruido y ocupa más VRAM, lo que limita que convivan varios modelos).
- Plan alternativo si LM Studio no fuera viable: NO necesario; LM Studio (llmster) funciona como servicio estable y su API responde.
- Limitación: una sola corrida por modelo, un solo evaluador, prompts de robótica y mecatrónica. Pendiente repetir con documentos reales del laboratorio y con imágenes.

## 2026-11-03 - Matriz de modelos y enrutador por perfil
- La matriz vive en api/config/modelos.yaml, versionada en git. Cambiar modelos = editar el archivo y reconstruir la imagen, sin tocar código.
- Perfiles: rapido, general, vision y analisis, cada uno con una lista de modelos en orden de preferencia. Si el primero falta o su motor no responde, se usa el siguiente.
- Clasificación por reglas simples: cortesía corta sin pregunta → rapido; think true o auto:analisis → analisis; resto → general. Un clasificador con modelo queda como mejora solo si las reglas fallan.
- rapido = gemma4:12b (provisional): cambiar de modelo cuesta ~5,6 s, más de lo que tarda gemma en contestar un saludo. Se cambiará por un modelo pequeño (1–4B) solo si cabe junto a gemma.
- Descartado usar ministral-3:8b para tareas básicas: añade ~8,1 GB de VRAM (no cabe junto a gemma), genera más lento (43,8 frente a ~61 tok/s) y puntuó menos (42/56).

## 2026-11-03 - Streaming
- Formato de eventos de OpenAI (text/event-stream), para que funcione con Open WebUI.
- El stream mantiene ocupado su cupo de la cola (MAX_CONCURRENTES) hasta terminar, fallar o cancelarse.

## 2026-11-03 - Interfaz de chat: Open WebUI — CONFIRMADA por el usuario
- Motivo: interfaz tipo ChatGPT lista sin desarrollo (historial, selector de modelo, streaming, cuentas); se conecta a la API como servidor OpenAI.
- Condiciones: revisar la licencia antes de instalar; desactivar su RAG y su búsqueda web propios; verificar el reenvío del usuario a la API (necesario para los permisos del RAG).

## 2026-11-03 - Ampliación de RAM pospuesta (propuesta del documento de arquitectura)
- Estimación de la arquitectura completa: ~10–13 GiB de RAM de 62 y ~12–13 GB de VRAM de 16. El límite es la VRAM. Decidir con los datos de la prueba de carga.

## 2026-11-03 - Carga de gemma4:12b bajo demanda (sin fijarla en la GPU) — CONFIRMADA por el usuario
- Se mantiene el comportamiento por defecto de Ollama: el modelo se descarga de la VRAM tras ~5 min sin uso y la primera consulta después de una pausa espera la carga.
- Motivo: no ocupar ~10 GB de VRAM cuando nadie usa el sistema; los usuarios saben que la primera respuesta tarda unos segundos y no se busca una respuesta inmediata.
- Criterio de aceptación: primera respuesta en menos de 15 s. Medido el 3-nov: 8,70 s (consulta completa en frío) y 3,65 s de primer token en streaming.
- Descartadas: fijar gemma con keep_alive -1 desde la API (v0.4.1 preparada, no aplicada) y OLLAMA_KEEP_ALIVE=-1 global (fijaría también los modelos de respaldo).
- Revisar si la carga tras reiniciar el equipo supera los 15 s o si los usuarios lo piden.

## 2026-11-04 - Interfaz de chat: Open WebUI solo como ventana; interfaz propia a futuro — CONFIRMADA por el usuario
- Usuarios esperados: menos de 30 al mes, solo del laboratorio. La cláusula de marca de Open WebUI solo aplica por encima de 50 usuarios en 30 días.
- Alternativas revisadas: LibreChat (MIT, necesita MongoDB), Chat UI de Hugging Face (Apache 2.0, necesita MongoDB), LobeChat (licencia con restricciones, descartada) y página propia (control total).
- Regla: todo lo importante (enrutador, cola, RAG, permisos, herramientas, instrucciones de sistema) vive en la API; Open WebUI es solo la ventana y se conecta solo a la API.
- Se apagan en Open WebUI: base de conocimiento y subida de documentos para RAG, búsqueda web, memorias, herramientas, funciones y ejecución de código, conexión directa a Ollama, conexiones propias de usuarios, compartir en su comunidad y registro libre.
- Se apagan también las tareas en segundo plano que consultan al modelo (títulos, etiquetas, preguntas de seguimiento, autocompletado) para no competir con las preguntas reales en la cola de la GPU.
- Alcance inicial: solo la cuenta de administrador del usuario, para la demo. Las cuentas de los compañeros se crearán después; el registro libre va cerrado y el reenvío del usuario a la API activado desde el primer arranque.
- El historial de chats de Open WebUI NO se conserva como dato del proyecto: no es prioritario en las copias de seguridad y no se migrará.
- Ruta de migración a interfaz propia: (1) cuentas e inicio de sesión en la API con tabla de usuarios en PostgreSQL, importando las cuentas de Open WebUI (conservar contraseñas si su hash es bcrypt, por verificar); (2) web propia con la mascota y la paleta del laboratorio; (3) convivencia de ambas interfaces unas semanas; (4) apagar Open WebUI y guardar una copia de su volumen.

## 2026-11-05 - Acceso por VPN WireGuard — definido por el administrador
- El acceso remoto a la workstation es por la VPN WireGuard del laboratorio (10.10.10.0/24). La regla de ufw que la permite la puso el administrador y se mantiene.
- La IP fija (manual o reserva de DHCP) la gestionará el administrador.

## RAG · decisiones iniciales (2026-11-18 / 2026-11-23)
- Base de conocimiento permanente, alimentada por todos los miembros del laboratorio.
- Acceso: sin restricciones por ahora; todo el laboratorio ve todo.
  - Confirmado en la fase 1: columna nivel_acceso con valor por defecto "coriot" (ver esquema).
- Idiomas: documentos en ES y EN; los usuarios preguntan en español. El modelo de embeddings multilingüe es obligatorio.
- Los archivos originales se guardan en disco (carpeta del servidor); la base guarda su ruta, no el archivo.
- Orden del plan: evaluación antes de indexar; embeddings elegidos antes de la ingesta (cambiarlos obliga a revectorizar todo).
- Piloto: 9 documentos (7 ES de congreso, 2 EN de MDPI).

## RAG · esquema de la base aprobado (fase 1, 2026-11-23)
Tres tablas en PostgreSQL + pgvector. Los índices concretos (HNSW, GIN) se crean en la fase 2 y se ajustan en la 6.

documentos (una fila por archivo):
- id, titulo, autores, anio, tipo (articulo, ponencia, tesis, informe, manual...), proyecto (opcional: proyecto o evento).
- coleccion (por defecto "documentos"), idioma (es/en), ruta_archivo, hash_sha256 UNIQUE, paginas.
- subido_por, fecha_subida.
- version, vigente, documento_padre_id (FK a la PRIMERA versión del mismo archivo).
- nivel_acceso (por defecto "coriot").

ingestas (una fila por cada procesamiento de un documento):
- id, documento_id (FK), inicio, fin, estado (en_curso/ok/error), error.
- extractor, modelo_embedding, perfil (f500/f1000), num_fragmentos, activa.
- La búsqueda solo usa fragmentos de ingestas activas (evita duplicados al reprocesar).

fragmentos (varias filas por documento):
- id, documento_id (FK, ON DELETE CASCADE), ingesta_id (FK), orden.
- pagina_inicio, pagina_fin, seccion, texto, num_tokens.
- embedding vector(N): N pendiente hasta la fase 3.
- texto_busqueda tsvector generado con la configuración 'simple' (mezcla ES/EN; siglas tal cual).

Restricciones e índices acordados:
- Índices B-tree en fragmentos(documento_id) y fragmentos(ingesta_id).
- UNIQUE (ingesta_id, orden).
- Una sola versión vigente por familia de documento (índice único parcial).
- CHECK pagina_inicio <= pagina_fin, idioma IN ('es','en'), estado IN ('en_curso','ok','error').
- HNSW en embedding y GIN en texto_busqueda.
- Borrado en cascada (añadido el 2026-11-23): ingestas.documento_id, fragmentos.documento_id y fragmentos.ingesta_id con ON DELETE CASCADE. Borrar un documento elimina sus ingestas y fragmentos; borrar una ingesta elimina sus fragmentos.
- documento_padre_id sin cascada.

## RAG · imagen de la base (fase 2, 2026-11-23)
- Imagen: pgvector/pgvector:0.8.7-pg18-trixie (PostgreSQL 18, soporte hasta nov-2030; pgvector 0.8.7 del 01-oct-2026). Versión fijada, sin "latest" ni "pg18" a secas.
- Descartado PostgreSQL 19: salió el 19-nov-2026 y aún no hay imagen pgvector para pg19.
- HNSW indexa como máximo 2000 dimensiones con vector (4000 con halfvec); revisar en la fase 3.
- Al filtrar (activa, perfil, vigente) usar hnsw.iterative_scan (pgvector 0.8+); revisar en la fase 6.
- Tipos (2026-11-23): ids bigint GENERATED ALWAYS AS IDENTITY; FK que los referencian en bigint; fechas en timestamptz.
- Diagrama del esquema (draw.io): docs/esquema_rag.drawio.xml (abrir en draw.io con Extras > Editar diagrama).

## RAG · modelo de embeddings (fase 3, 2026-11-23)
- Elegido: qwen3-embedding:0.6b en Ollama, 1024 dimensiones → fragmentos.embedding vector(1024) NOT NULL, índice HNSW vector_cosine_ops (script ingest/sql/002_embeddings.sql).
- Motivos: mejor página en el top 5 (79 %) y 100 % en cruzadas ES→EN; el más rápido (23 ms/fragmento); el más ligero (~640 MB de VRAM).
- Las preguntas de qwen3-embedding llevan delante una instrucción (Instruct: ... Query: ...); los documentos no.
- Descartado qwen3-embedding:4b: sin mejora, 4 veces más lento, 3,4 GB de VRAM y 2560 dimensiones (necesitaría halfvec). Borrado de Ollama.
- bge-m3 (también 1024 dimensiones) se conserva como alternativa: reevaluar ambos con unos 50 documentos; cambiar solo exige revectorizar, no cambia el esquema.

## RAG · extracción de texto (fase 4, 2026-11-23)
- Elegido Docling 2.152.0 en CPU (CUDA_VISIBLE_DEVICES vacío, no usa VRAM), sin OCR, con estructura de tablas y enriquecimiento de fórmulas (LaTeX).
- Motivos: mejor pag@5 (83 % frente a 79 % de PyMuPDF y 71 % de pymupdf4llm) y mejor valorado por el usuario en las 3 muestras (dos columnas con tablas, tablas MDPI, ecuación).
- Coste: ~3,1 s/página con fórmulas (0,9 s sin ellas); aceptable para una ingesta en segundo plano.
- Descartado pymupdf4llm: activa OCR sobre las figuras y añade ruido.
- PyMuPDF queda como respaldo si Docling falla con un documento (licencia AGPL-3.0: sin problema para uso interno). Docling es MIT.
- OCR para documentos escaneados: pendiente, opcional.
- La limpieza (fase 5) debe normalizar las tildes separadas de los PDF hechos con LaTeX ("p´ıxel" → "píxel").

## RAG · ingesta (fase 5, 2026-11-23)
- Programa ingest/ingesta.py (en el host, entorno ingest/.venv con psycopg). Se conecta como rag_app.
- Originales copiados a data/documentos/<sha256>.pdf (sin choques de nombre); el hash evita duplicados.
- Metadatos desde un CSV (archivo;titulo;autores;anio;tipo;idioma;proyecto); piloto: data/piloto/metadatos.csv.
- Extracción una vez por documento con Docling; limpieza: une tildes separadas (vocales y c, n, s, z para apellidos), quita marcadores de imagen.
- Fragmentación por párrafos: f500 (~500 tokens) y f1000 (~1000), solapamiento 15 %, tokens estimados como caracteres/4; guarda página inicial y final y sección.
- Todo en una transacción por ingesta; si falla, la ingesta queda en "error" con el motivo y sin fragmentos a medias.
- --forzar reprocesa: crea ingestas nuevas activas y desactiva las anteriores sin borrarlas.

## RAG · búsqueda (fase 6, 2026-11-23)
- Búsqueda semántica sola, perfil f500, 10 fragmentos al modelo (~4100 tokens).
- Sesión: SET hnsw.iterative_scan = relaxed_order; SET hnsw.ef_search = 100. Consulta en CTE MATERIALIZED reordenada por distancia.
- Filtros: ingesta activa y del perfil, documento vigente, nivel_acceso = 'coriot'.
- Híbrida (RRF) descartada por ahora: empeora doc@1 (83 %) porque, en un corpus de temas cercanos, la búsqueda por palabras arrastra documentos equivocados y no sirve para preguntas ES→EN. Índice GIN conservado para un uso opcional futuro con siglas o códigos.
- La ingesta genera solo f500 por defecto; los datos f1000 se conservan para comparaciones.
- Línea base: doc@1 100 %, pag@10 96 %. Umbral mínimo acordado: pag@10 ≥ 90 % (un cambio que baje de ahí se descarta).

## RAG · integración con la API (fase 7, 2026-11-23)
- El RAG es el modelo "coriot-documentos" de la API (v0.5.0), elegible en Open WebUI; usa gemma4:12b (perfil general) con la cola y el streaming de siempre.
- Las reglas obligan a citar [n], responder solo con los fragmentos, en el idioma de la pregunta, y decir "No encontré evidencia suficiente..." si no está. La sección Fuentes la genera el código solo con lo citado (no se pueden inventar referencias).
- Si la base no responde: error 503 sin llamar al modelo.
- Limitación conocida: la búsqueda usa solo el último mensaje (las preguntas de seguimiento pueden fallar).
- No se cambian las reglas por ahora (decidido con el usuario): los fallos observados son leves y visibles en Fuentes, mientras que reglas más estrictas podrían producir "no encontrado" en preguntas que sí tienen respuesta, que es más grave. Con 24 preguntas no se podría medir la diferencia. Se probará cuando el conjunto de evaluación sea más grande.

## 2026-11-23 · Fase 8: esquema de 5 tablas (v3)
- Nueva tabla `proyectos` (id, nombre único, creado_en). `documentos.proyecto` (texto) pasa a `proyecto_id` (FK, opcional). Motivo: en la página se pueden crear proyectos nuevos; con un catálogo, las sugerencias evitan que el mismo proyecto quede escrito de varias formas.
- Nueva tabla `subidas`: sala de espera y cola de la página de subida, sin Redis. Estados: revision, en_cola, procesando, listo, repetido y error. Los metadatos propuestos por gemma y los confirmados se guardan en jsonb. El hash no es único: un archivo se puede subir dos veces y la copia se marca como repetido.
- Reglas en la base: los metadatos confirmados y `confirmado_en` van siempre juntos; nada entra en la cola sin confirmar. Las subidas sin confirmar se borran a los 7 días (lo hará el servicio de ingesta).
- `autores` se queda como texto: normalizarlo no compensa por ahora.
- Solo el servicio de ingesta escribe en documentos, ingestas, fragmentos y proyectos.

## 2026-11-24 · Fase 8.3: origen de cada metadato en la página de subida
- Gemma4:12b propone, a partir de la primera página, el título, los autores y el idioma: la persona solo los revisa.
- Año, proyecto y tipo: gemma los propone solo si aparecen en el texto. Si no los detecta, el campo queda vacío y marcado con una advertencia; nunca se rellena con un valor supuesto.
- Al subir uno por uno, la persona completa lo que falte en cada documento. Al subir varios a la vez, la página avisa cuántos documentos tienen campos sin detectar y ofrece los campos del lote (proyecto, tipo y año) con «Aplicar a todos»; «Confirmar todos» no pasa por alto las advertencias.
- No se usa la fecha de creación del PDF como año (no es fiable: un documento antiguo exportado hoy tendría la fecha de hoy).
- Lista de tipos provisional: articulo, ponencia, tesis, informe, libro, otro (pendiente de confirmar antes de hacer la página).
- 2026-11-24 · Tipo de documento: texto libre con sugerencias, como el proyecto (no se sabe aún qué tipos llegarán). Lista inicial: articulo, ponencia, tesis, informe, libro, datasheet, manual, otro, más los tipos que ya existan en la base. Aviso de «tipo nuevo». Se guarda en minúscula y sin tilde. Gemma propone uno de la lista, o uno nuevo y corto si ninguno encaja, y su propuesta se marca como sugerencia para revisar. Sin cambios en la base (documentos.tipo ya es texto).

## 2026-11-24 · Fase 8.4: diseño de la página de subida (aprobado sobre la maqueta)
- Página `/subir` servida por la API (v0.6.0), con la paleta de Coriot (Azul ITM #102D69, Magenta #C14894, Azul digital #56ACDE solo en bordes y realces, Gris pizarra #2F2F2F) y un espacio reservado para la mascota (robot volador, original pendiente).
- Entrada con la cuenta de Open WebUI (roles user y admin), sesión de 8 h con cookie; la contraseña no se guarda.
- Endpoints: página, login, logout, archivos (uno por petición), subidas (incluye usuario y sugerencias), confirmar (uno o varios) y descartar, más los de documentos (corregir, nueva versión, retirar/restaurar, borrar).
- Metadatos obligatorios: título, idioma, tipo, año y proyecto; año y proyecto admiten «no aplica». 50 MB por archivo y 20 por lote.
- «Aplicar a todos» solo rellena los campos vacíos, con una advertencia visible de que afecta a todo el lote.
- La propuesta de gemma respeta el límite de concurrencia del chat (el chat nunca se ralentiza por una subida).
- Corregir, nueva versión, retirar y borrar: quien subió el documento y el admin (el admin ve todo). La nueva versión copia los datos de la anterior y lleva una «Nota de cambios» opcional. Retirar se puede deshacer. Al borrar se elige una versión o todas; si se borra la vigente, la anterior vuelve a estar vigente.
- `subido_por` guarda el correo de Open WebUI.
- Opcionales aceptados: aviso de «listo» y progreso del procesamiento (la forma exacta, al hacer el servicio de ingesta).
- 2026-11-27 · Búsqueda con contexto: elegida «B2 + última pregunta». Comparadas con 11 conversaciones del piloto (documento correcto / página entre 10): como hoy 8/9, juntar preguntas 11/8, reformular libre 9/7, B2 10/8, B2 + última pregunta 10/9. La reformulación libre empeoraba porque gemma metía datos de la respuesta anterior; B2 lo prohíbe y conserva las palabras del usuario.
- 2026-11-27 · Vectores con el título del documento delante del fragmento: se mantienen porque siempre encuentran el documento correcto y las respuestas quedan iguales o mejores. Nota: corregir el título desde la página no recalcula los vectores (efecto pequeño; reprocesar si el cambio es grande).

## 27-nov-2026 — Limpieza de ingestas (mejora 4)
- Se borran los procesamientos que el chat no usa: los f1000 (decidido en la fase 6: solo f500) y las ingestas inactivas.
- Regla automática: una ingesta inactiva se borra 30 días después de que se procesó la ingesta activa que la reemplazó. Se cuenta así porque las ingestas no guardan la fecha en que se desactivaron. Las fallidas se borran 30 días después del fallo. Las activas nunca se tocan.
- Los 30 días dan margen para volver a la versión anterior de los fragmentos si un reprocesamiento sale mal.

## 2026-11-30 — Marca visual de Open WebUI (Coriot IA) y temas por época
Se cambia la marca de Open WebUI por la de Coriot: nombre "Coriot IA" sin el sufijo "(Open WebUI)", la mascota como logo, ícono y avatar, colores de la paleta de Coriot y sin sugerencias de inicio. La licencia de Open WebUI permite quitar la marca porque el laboratorio no supera 50 usuarios en 30 días (menos de 30). Para que lo visual sea fácil de cambiar por épocas (Navidad, Halloween, etc.) se separa en dos partes: una imagen derivada (compose/openwebui/Dockerfile, coriot/openwebui:v0.11.4-coriot1) que solo quita el sufijo del nombre y no se vuelve a tocar, y carpetas de temas (compose/openwebui/temas/<tema>/, 12 archivos: íconos y custom.css) montadas como volúmenes; el tema activo se elige con TEMA en compose/.env. Los íconos de pestaña, barra lateral y avatar llevan solo la mascota sin fondo; los de instalar como aplicación llevan fondo Azul ITM porque un ícono transparente se rellena de negro en el celular. Los colores se agrupan en el bloque PALETA de custom.css. Los temas de temporada se crean cuando se acerque cada fecha y no todos de antemano, porque una actualización de Open WebUI o la migración a la interfaz propia podrían invalidarlos.

## 2026-11-30 (tarde) — Ajustes del tema y temas de temporada
Se adoptan las tipografías del libro de marca de CORIOTLAB (2025): Inter para el texto, Museo Moderno para los títulos de las respuestas y Space Mono para el código; se sirven desde el propio servidor (compose/openwebui/fuentes, licencia OFL) para no depender de internet. Los bloques de código pasan de negro a azul muy oscuro (#0A1430) para que se vean parte del chat. Se mantienen el delineado azul-magenta del cuadro de texto (sin brillo), el resaltado azul claro de "Nuevo Chat", los textos más claros y la mascota del centro más grande; se descartaron las ondas de fondo. Entre temas de temporada solo cambia la mascota: los temas navidad y halloween tienen sus 7 íconos propios y enlazan los otros 5 archivos (incluido custom.css) a estandar, para que un cambio de colores se haga en un solo sitio. Quedan solo tres temas (estandar, navidad, halloween); la copia de seguridad estandar-v1 se borró porque estandar ya es la versión definitiva.

## 2026-11-30 — Imágenes en el chat
- La API solo acepta imágenes adjuntas (data URL `data:image/...`), no enlaces a internet, para que el servidor no descargue nada de fuera.
- Con `auto`, si algún mensaje de la conversación trae imagen se usa el perfil `vision` (gemma4:12b y como alternativa qwen3.5:9b). Se revisa toda la conversación porque Open WebUI reenvía el historial con la imagen.
- `coriot-documentos` no admite imágenes por ahora: responde 400 con un mensaje que indica usar `auto`. La base del RAG solo contiene texto extraído de los PDF.
- Las imágenes no se guardan en la API, en los motores ni en la base del RAG; solo Open WebUI conserva el archivo adjunto en su volumen de datos y su historial.

## 2026-12-01 — Mensaje de sistema y títulos
- Ningún modelo instalado genera imágenes (solo texto; los de chat ven imágenes). La API añade un mensaje de sistema que lo dice, guardado en config/sistema.txt para cambiarlo fácilmente si en el futuro se generan imágenes; vacío = sin mensaje.
- Generar imágenes queda como idea a futuro solo si hay una necesidad concreta: requeriría un motor de difusión aparte (p. ej. ComfyUI con FLUX.1 schnell o SDXL), un endpoint /v1/images/generations en la API y compartir la GPU con gemma (no caben a la vez).
- Open WebUI genera solo el título de los chats nuevos (una consulta extra de ~1-2 s, estimado), siempre con gemma4:12b y no con auto ni coriot-documentos, con instrucción en español y sin emojis.

## 2026-12-01 — Página de subida con su propia mascota, modo oscuro y tema por época
La página de subida (/subir) usa una mascota distinta a la del chat (el robot con un libro rojo) para no confundir las dos herramientas, en versión estándar, Navidad y Halloween. El tema de época sigue eligiéndose en un solo sitio, la línea TEMA de compose/.env, que ahora leen Open WebUI (carpeta de íconos) y la API (variable TEMA, mascota de app/mascotas/); se aplica con `sudo docker compose up -d openwebui api`. La página tiene modo claro y oscuro: por defecto el del equipo, con un botón para cambiarlo que el navegador recuerda; el oscuro usa los tonos del chat. Se adoptan en ella las tipografías del laboratorio (Inter, Museo Moderno, Space Mono) incrustadas en el HTML; para permitirlo se añadió `font-src 'self' data:` a su política de seguridad (solo fuentes que vienen dentro de la propia página; lo demás sigue igual de restringido). Textos: título «Coriot · Documentos», «Entra con tu cuenta de Coriot IA», «¿No tienes cuenta? Pídela al administrador» y el rol del usuario en una etiqueta magenta. En Open WebUI, la pantalla de inicio de sesión se adapta solo con CSS (limitado a #auth-page): fondo azul, tarjeta como la de la página de subida con la mascota del tema dentro, campos visibles y botón azul.

## 2026-12-03 — Repositorio en GitHub
- Un solo repositorio git en ~/coriot_ia (antes había dos, api e ingest), alojado de forma privada en GitHub: coriot-develop/coriot-llm, rama main. Se conserva el historial de ambos, ahora en las subcarpetas api/ e ingest/, para que se vea el recorrido del proyecto.
- Entran api, ingest, compose (temas, fuentes, .env.example) y docs. Quedan fuera, por el .gitignore de la raíz: secrets, data, backups, .env, .venv, copias .bak y .antes-*, y los .tar.gz.
- Los commits mantienen el autor coriot-ia <coriot-ia@localhost>; los push se hacen con la cuenta de GitHub del usuario mediante una llave SSH con passphrase que solo está en la workstation.
- Flujo de trabajo: cada commit se sube también a GitHub con git push.

## 2026-12-09 — Modelo para imágenes
gemma4:12b es el modelo para consultas con imágenes (60/72 frente a 47/72 de qwen3.5:9b, y casi la mitad del tiempo). Para preguntar por código se recomienda a los usuarios pegar el texto en lugar de una captura de pantalla.

## 2026-12-09 — coriot-documentos con imágenes
Se eligió describir la imagen con gemma y buscar con la descripción (sin modelos ni servicios nuevos), y se descartó por ahora la búsqueda por imagen con embeddings multimodales (reprocesar todos los documentos y otro modelo en VRAM). Hasta 3 imágenes por mensaje y se muestra al usuario la descripción usada para buscar. Se acepta la v0.8.2 sin más reglas: con fotos sin texto se recomienda dar una pista en la pregunta. Bajar la temperatura de las respuestas de coriot-documentos queda como mejora futura aparte, porque afecta a todo el RAG y exige repetir la evaluación de las 27 preguntas.

## 2026-12-10 — Archivos de texto descargables (API v0.9.0)
- Se implementa solo el nivel más sencillo: la herramienta crear_archivo, con la que gemma4:12b (directo o vía auto) entrega archivos de texto que el usuario descarga desde un enlace. La API guarda el texto tal cual y no ejecuta nada. Quedan descartados por ahora los archivos de Office: generarlos ejecutando código del modelo exige un contenedor aislado y tiene un riesgo medio-alto; la opción intermedia (gemma entrega contenido estructurado y código fijo de la API arma el .docx o .xlsx) queda como idea si se pide.
- Solo con gemma4:12b, que es la que se evaluó; no en qwen, LM Studio ni coriot-documentos.
- Enlace en Markdown al final de la respuesta, sin segunda consulta al modelo. La tarjeta con botón de descarga queda para la interfaz propia (la API podrá devolver los archivos en un campo aparte).
- Caducidad de 48 horas (elegida por el usuario), 200 KB por archivo, 3 por respuesta y solo extensiones de texto; .html excluido porque un archivo abierto en el navegador podría ejecutar código.
- Descarga sin clave de API, protegida por un código aleatorio en el enlace y servida siempre como texto plano; solo se alcanza por la red del laboratorio y la VPN.
- Interruptor ARCHIVOS_ACTIVO y dirección ARCHIVOS_URL_BASE en compose/.env, fuera de git; apagado, la API se comporta como la v0.8.2.
- Punto de restauración antes del cambio: etiqueta git v0.8.2 (también en GitHub) e imagen compose-api:v0.8.2.

## 2026-12-14 — No reiniciar la workstation hasta tener acceso físico
* Desajuste detectado: el módulo NVIDIA cargado es 595.99.02 (kernel 6.17.0-1033-oem) y las librerías son 595.112.07 (unattended-upgrade del 04-12). `nvidia-smi`/NVML falla, pero CUDA funciona: Ollama sigue al 100 % en GPU, también después de reiniciar el servicio.
* Unattended-upgrades instaló el kernel 7.0.0-44-generic (HWE; linux-oem-24.04d ahora apunta ahí), con el módulo NVIDIA 595.112.07, que coincide con las librerías. Es la primera entrada de GRUB.
* Decisión: no reiniciar mientras nadie pueda acceder físicamente. Reiniciar servicios (ollama, lmstudio, docker) sí es seguro. El reinicio automático tras actualizar está desactivado.

## 2026-12-14 — LM Studio queda solo como respaldo automático
- Diagnóstico: con gemma4:12b en la GPU (~10 GB), LM Studio no puede cargar qwen/qwen3.5-9b (~7,4 GB): cudaMalloc out of memory y llama-server aborta. Con la GPU libre carga en 2,5 s.
- Corrección de la evaluación: el fallo H2 no fue un problema de "recién reiniciado" sino de falta de VRAM; H3 funcionó porque paró Ollama y liberó la GPU.
- Decisión: los modelos de LM Studio no se muestran a los usuarios y solo los usa el enrutador cuando Ollama no responde (y entonces la VRAM está libre). Se descarta el reintento de carga.

## 2026-12-14 — El respaldo de texto es gemma en LM Studio
- Si Ollama cae, rapido y general usan google/gemma-4-12b (mismo modelo que el principal, 94 % en la evaluación) en lugar de qwen/qwen3.5-9b (62 %). qwen de LM Studio queda solo para analisis y como último recurso.

## 2026-12-14 — 3 consultas en paralelo (Ollama y API)
- Se queda en 3: mejora clara frente a 1 y algo frente a 2. No se prueba 4 porque la ganancia ya se reduce y, sin nvidia-smi (desajuste del driver), no se puede medir la VRAM libre.

## 2026-12-15 — El RAG se queda con K=10
- K=15 solo arregla 1 de 49 casos a cambio de un 48 % más de texto para gemma (más espera con 3 en paralelo) y más fragmentos de otros documentos. Límite aceptado: un dato que aparece una sola vez dentro de un fragmento que habla de otra cosa puede no encontrarse en un seguimiento; el sistema responde "No encontré evidencia" (no inventa). Si molesta en el uso real, la vía es un reranker, no subir K.

## 2026-12-15 — Herramienta de archivos con lista (crear_archivos)
- Se elige la lista en una sola llamada (15/15) frente a la herramienta de un archivo con instrucciones reforzadas (8/15). No se conserva la herramienta antigua: el modelo solo puede usar las que la API le ofrece.

## 2026-12-15 — Sin respaldo de visión en LM Studio (límite conocido)
- No se envían imágenes a gemma en LM Studio: con imágenes grandes tumba su motor, lo que también dejaría sin respaldo de texto. Con Ollama caído, las consultas con imagen y las de documentos reciben un aviso claro. Se puede retomar reduciendo las imágenes en la API si en el uso real Ollama da problemas.

## 2026-12-15 — Se retira ministral-3:8b
- No se añade al enrutador ni se deja a los usuarios: frente a gemma4:12b es más lento (47,8 frente a 60 tok/s; respuesta mediana 7,0 frente a 3,9 s), ocupa casi lo mismo (8,6 frente a 9,8 GB de VRAM) y tuvo la peor calidad (42/56 frente a 50/56, 29-oct). Con gemma retenida en memoria y 3 consultas en paralelo no cabe a su lado: cada uso obligaría a cambiar el modelo de la GPU. Borrado de Ollama (ollama rm); se puede volver a descargar para comparaciones.
