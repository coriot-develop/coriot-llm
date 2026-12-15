# Registro del proyecto Coriot_IA

## Equipo (verificado 2026-10-19/20)
- Equipo: HP Z2 Tower G1i, Intel Core Ultra 9 285, 62 GiB RAM utilizables, NVMe 1,9 TB (1,8 TB libres)
- SO: Ubuntu 24.04.5 LTS (Desktop, GNOME/Xorg), kernel 6.17.0-1033-oem
- Secure Boot: desactivado. nouveau: no cargado
- GPU: NVIDIA RTX PRO 2000 Blackwell, 16311 MiB, compute capability 12.0
- Driver: nvidia-driver-595-open 595.99.02, CUDA 13.2 (según nvidia-smi)
- Docker Engine 29.9.1, Docker Compose v5.6.0 (repositorio oficial de Docker)
- NVIDIA Container Toolkit 1.20.1, runtime nvidia en /etc/docker/daemon.json
- Ollama y LM Studio: aún no instalados

## Línea base en reposo (2026-10-19)
- GPU 33-35 °C, ventilador 30 %, ~9 W, VRAM en uso por el escritorio 438-491 MiB
- CPU 40 °C (paquete), SSD 33 °C

## 2026-10-20 - Ollama instalado
- Versión 0.40.6, instalado con el script oficial (sha256 25f64b810b947145095956533e1bdf56eacea2673c55a7e586be4515fc882c9f), guardado en docs/instaladores/.
- Binario en /usr/local/bin/ollama, servicio systemd "ollama" habilitado y activo, usuario de sistema "ollama".
- Escucha solo en 127.0.0.1:11434. Sin OLLAMA_HOST.
- Driver NVIDIA sin cambios (595.99.02).
- Pendiente: probar arranque tras reinicio y confirmar uso de GPU con un modelo.

## 2026-10-20 - LM Studio (llmster) instalado
- Versión llmster 0.0.25+1, instalado con el script oficial (sha256 bfa37ffc1d9ee88c58355e01bc5b19381ab36e7368a4ab2fdcc0338b04c3d71d), guardado en docs/instaladores/.
- Instalado en ~/.lmstudio (usuario coriot-ia), sin sudo. Añadió una línea de PATH en ~/.bashrc y ~/.profile.
- Daemon y servidor de API arrancados a mano (aún SIN servicio systemd).
- API en 127.0.0.1:1234, solo local. El daemon tiene además un puerto interno aleatorio en 127.0.0.1.
- La API lista un modelo de embeddings (nomic-embed-text-v1.5) que no se descargó a propósito.
- Pendiente: servicio systemd con arranque automático y confirmar uso de GPU con un modelo.

## 2026-10-27 - API FastAPI desplegada (primera entrega)
- Repositorio local: ~/coriot_ia/api (git, sin remoto). Último commit de documentación: 02d7f20 (README.md y openapi.json).
- Docker Compose: ~/coriot_ia/compose/docker-compose.yml (servicio api, network_mode host, usuario sin privilegios, restart unless-stopped). Versiones fijadas en requirements.lock.
- Endpoints: GET /health (sin clave), GET /v1/models, POST /v1/chat/completions (formato OpenAI, sin streaming ni imágenes).
- Claves de API: una por usuario, solo se guarda el hash en ~/coriot_ia/secrets/api_keys.json (permisos 600, fuera de git). Herramienta: tools/crear_clave.py. Usuario de pruebas: admin.
- Ollama modelos: gemma4:12b y qwen3.5:9b. Contexto de la API fijado en 16384, thinking apagado por defecto, máx. 2 peticiones simultáneas (provisional).
- Firewall ufw ACTIVO: entrada denegada por defecto. Única regla: 8000/tcp por enp128s31f6 solo desde 192.168.14.45 (portátil de pruebas).
- La API escucha en 0.0.0.0:8000; los motores solo en 127.0.0.1.

## 2026-11-03 - Arquitectura, enrutador automático (v0.3.0) y streaming (v0.4.0)
- Documento de arquitectura y plan técnico en Claude Docs ("Coriot_IA — Arquitectura y documento técnico de implementación"): 12 servicios, perfiles de modelo, RAG, function calling, stack, estimación de consumo y plan de la semana. Motivo: visita de Botero esta semana.
- API v0.3.0 (commits c2a59d0 y eb24822): matriz de modelos en api/config/modelos.yaml, módulo app/enrutador.py, model "auto" y "auto:<perfil>" (rapido, general, vision, analisis), campo coriot con perfil y motor en la respuesta, perfil en el registro. El Dockerfile copia config/; PyYAML==6.0.3 declarado en requirements.txt.
- API v0.4.0 (commit 86cacd4): streaming en formato de eventos de OpenAI para Ollama y LM Studio; el stream ocupa su cupo de la cola mientras dura; un fallo a mitad se envía como evento de error; el registro anota primer_token.
- README actualizado (elección automática y streaming); openapi.json guardado con formato legible.
- Pruebas automáticas: de 20 a 35.

## 2026-11-04 - Open WebUI instalado (interfaz de chat)
- Imagen ghcr.io/open-webui/open-webui:v0.11.4 (6,5 GB, digest sha256:9591b13f13843c7721c2b8eaf7382846c81b3ffe126526d1888d1fed50c6a33f).
- Servicio openwebui en compose/docker-compose.yml (copia previa: docker-compose.yml.bak-20261104): network_mode host, puerto 3000, restart unless-stopped, volumen compose_openwebui-data.
- Configuración solo por variables de entorno (ENABLE_PERSISTENT_CONFIG=False): conectado solo a la API (http://127.0.0.1:8000/v1), Ollama directo apagado, registro libre cerrado, reenvío del usuario activado, sin búsqueda web, imágenes, ejecución de código, memorias ni comunidad, tareas en segundo plano apagadas, OFFLINE_MODE y sin telemetría.
- Secretos en secrets/openwebui.env (600, fuera de git): clave de API del usuario "openwebui" (su hash añadido a api_keys.json; copia previa api_keys.json.bak-20261104), WEBUI_SECRET_KEY y correo del administrador. La contraseña del administrador se usó solo para crear la cuenta y se borró del archivo.
- Cuenta de administrador creada al arrancar (correo del usuario).

## 2026-11-04 - Prueba general de rendimiento
- Nuevo script api/tools/prueba_carga.py: N usuarios simultáneos por la API en streaming, con --modelos, --usuarios, --rondas, --max-tokens y --etiqueta; mide primer token, tiempo, tokens aproximados, errores, VRAM, GPU, CPU y RAM; resultados en docs/pruebas_carga.csv (prueba inicial en pruebas_carga_humo_old.csv).
- ministral-3:8b reinstalado en Ollama (6,0 GB) para la comparación.

## 2026-11-18 · Inicio de la etapa RAG
- Se repasaron los conceptos: RAG, embeddings, base vectorial, ciclo de ingesta y de consulta.
- Se definió el plan del RAG en 10 fases.

## 2026-11-23 · Fase 0: documentos piloto
- Disponibles 9 documentos no confidenciales: 7 en español (congreso de microcontroladores: IoT, comunicaciones, IA) y 2 artículos científicos en inglés (MDPI).
- Se aceptan como conjunto piloto.

## 2026-11-23 · Fase 0 cerrada
- Documentos piloto copiados en ~/coriot_ia/data/piloto (9 PDF, unos 13 MB).
- Conjunto de evaluación v1 creado (ver PRUEBAS).

## 2026-11-23 · Fase 1 cerrada
- Esquema de la base aprobado: documentos, ingestas y fragmentos (ver DECISIONES).

## 2026-11-23 · Fase 2, paso 1: estado previo
- Sin PostgreSQL en el host; puerto 5432 libre; solo corren api y openwebui; único volumen compose_openwebui-data; 1,7 TB libres.

## 2026-11-23 · Fase 2, paso 3a: contraseñas de la base
- Creadas en secrets/: postgres_admin_password.txt (usuario postgres) y postgres_rag_app_password.txt (usuario rag_app, para la API y la ingesta). Generadas al azar, 32 caracteres, permisos 600.

## 2026-11-23 · Fase 2, pasos 3-4: base desplegada
- Servicio rag-db añadido a compose/docker-compose.yml (copia previa: docker-compose.yml.bak-20261123). api y openwebui no se reiniciaron.
- Imagen pgvector/pgvector:0.8.7-pg18-trixie; PostgreSQL 18.7; extensión vector 0.8.7 creada en la base coriot_rag.
- Volumen compose_rag-pgdata montado en /var/lib/postgresql. Red compose_default creada por Compose.
- Healthcheck con pg_isready: healthy.
- secrets/postgres_admin_password.txt pasa a 644 para que el usuario postgres del contenedor pueda leerlo; protegido por secrets/ en 700.

## 2026-11-23 · Fase 2 cerrada: base desplegada y validada
- Script ingest/sql/001_esquema.sql ejecutado: tablas documentos, ingestas y fragmentos; 11 índices; usuario rag_app (SELECT, INSERT, UPDATE, DELETE; sin TRUNCATE ni CREATE).
- Pendiente para 002 (fase 3): columna embedding vector(N) e índice HNSW.

## 2026-11-23 · Fase 3 cerrada: embeddings
- Descargados bge-m3, qwen3-embedding:0.6b y qwen3-embedding:4b; comparados; elegido qwen3-embedding:0.6b; borrado el 4b.
- Entorno Python de ingesta: ingest/.venv (pymupdf, numpy); paquete python3-venv instalado en el sistema.
- Script 002 ejecutado: columna embedding vector(1024) e índice HNSW.

## 2026-11-23 · Fase 4 cerrada: extracción
- Instalados en ingest/.venv: pymupdf 2.1, pymupdf4llm 2.1, docling 2.152.0, torch 2.15.0 (entorno de 6,4 GB). Modelos de Docling descargados de Hugging Face.
- Elegido Docling con fórmulas (ver DECISIONES).

## 2026-11-23 · Fase 5 cerrada: ingesta piloto
- 9 documentos ingeridos con f500 y f1000; proyecto: "Sexto Congreso Virtual de Microcontroladores y sus Aplicaciones" (7) y "ECSA-13" (2).
- Limpieza ampliada y reingesta con --forzar.

## 2026-11-23 · Fase 6 cerrada: búsqueda
- Elegida la búsqueda semántica con f500 y 10 fragmentos; ingesta.py pasa a generar solo f500 por defecto.

## 2026-11-23 · Fase 7: RAG integrado en la API (v0.5.0)
- Nuevo modelo coriot-documentos en /v1/models (visible en Open WebUI). app/rag.py: busca en PostgreSQL como rag_app (f500, 10 fragmentos), reglas de citas y "sin evidencia", sección Fuentes generada por el código solo con lo citado.
- docker-compose: montada secrets/postgres_rag_app_password.txt en el servicio api (copia previa: docker-compose.yml.bak-20261123-v050).
- Incidencia: rag.py llegó con permisos 600 y la API no arrancaba (PermissionError); corregido con chmod 644 y reconstrucción. La API estuvo caída unos minutos.
- Commits 721c594 (v0.5.0) y herramienta evaluar_rag.py.

## 2026-11-23 · Fase 8.2: migración 003
- Copia previa: `backups/coriot_rag_antes_003_20261123.dump` (pg_dump -Fc, 2,4 MB; contiene las 3 tablas con sus datos).
- Ejecutado `ingest/sql/003_proyectos_subidas.sql` en una sola transacción: crea `proyectos` (2 filas); los 9 documentos pasan a `proyecto_id` (7 «Sexto Congreso Virtual de Microcontroladores y sus Aplicaciones» y 2 «ECSA-13»); elimina la columna `proyecto`; crea `subidas` con el índice de cola. Permisos de rag_app verificados.
- `ingesta.py` aún inserta `proyecto`: no ejecutarlo hasta adaptarlo a `proyecto_id`. El chat con coriot-documentos no se ve afectado.
- ingesta.py adaptado a proyecto_id (copia: ingest/ingesta.py.bak-20261123): nueva función obtener_proyecto() que crea el proyecto si no existe (INSERT … ON CONFLICT DO NOTHING) y devuelve su id; va en la misma transacción que el documento.

## 2026-11-24 · Fase 8.4: migración 004
- Ejecutado `ingest/sql/004_versiones_nota.sql`: se reemplaza `documentos_check` por `documentos_familia_check` (documento_padre_id IS NULL OR version > 1), para poder borrar la versión 1 de una familia y que la siguiente pase a ser la raíz. Nueva columna `documentos.nota_cambios` (text, opcional). Verificado.
- Dependencias de la API para la subida: python-multipart 0.0.34, python-docx 1.2.0 (con lxml 6.1.3) en requirements.lock; pymupdf 2.1 instalado aparte con --no-deps en el Dockerfile. Con sus dependencias completas (pymupdf4llm, pymupdf_layout, onnxruntime, numpy…) el site-packages pesaba 381 MB; sin ellas, 145 MB, y lee bien la página 1 (probado con IA620.pdf). Imagen reconstruida (nueva base python:3.12-slim descargada): 45 pruebas pasan. La API en marcha no se reinició.
- Nuevo secreto `secrets/sesiones_clave.txt` (64 hex, 600) para firmar las cookies de sesión de la página. Compose (copia en docker-compose.yml.bak-20261124): el servicio api monta la clave y las carpetas `data/subidas` y `data/documentos` (lectura y escritura) en la misma ruta que en el equipo, para que `ruta_archivo` sirva igual dentro y fuera del contenedor. `data/subidas` con permisos 700.
- API v0.6.0 desplegada (parte 1 de la página de subida): nuevo `app/subidas.py` (sesión con la cuenta de Open WebUI y cookie firmada de 8 h; subida de PDF/Word validados por contenido, máx. 50 MB y 20 en revisión; repetidos por hash; propuesta de gemma en segundo plano, de una en una y dentro del límite de concurrencia del chat; listar, confirmar en lote todo o nada y descartar). `main.py` solo registra el módulo y sube la versión. Rutas /subir/api/{login, logout, archivos, subidas, confirmar, subidas/{id}}.
- API v0.6.0, parte 2 desplegada (gestión de documentos): listar mis documentos o todos (admin), agrupados por versiones; corregir metadatos sin reprocesar (nota acumulada con fecha y autor); retirar y restaurar; borrar una versión o todas (si se borra la vigente vuelve la anterior; si se borra la v1, la siguiente pasa a ser la raíz; solo se borran archivos dentro de data/documentos); nueva versión por la misma subida con `version_de` (copia los datos de la versión actual, sin gemma; la familia la fija la API). Cambio de diseño: la API también modifica documentos y proyectos (corregir, retirar, borrar); solo la ingesta crea documentos y fragmentos.
- API v0.6.0, parte 3 desplegada: página `http://<IP>:8000/subir` (app/pagina_subir.html, un solo archivo sin recursos externos, con cabeceras de seguridad CSP y nosniff). Entrar con la cuenta de Open WebUI; Subir (tarjetas con propuesta de gemma, avisos, datos del lote, confirmar uno o todos, repetidos, subidas recientes y aviso de «listo»); Mis documentos / Todos (admin) con búsqueda por título o proyecto (sin distinguir tildes ni mayúsculas), corregir, nueva versión, retirar/restaurar y borrar. Junto a «Salir» se muestra «nombre · Rol: admin/usuario». «Aplicar a todos» rellena los campos vacíos y reemplaza el tipo sugerido por gemma mientras nadie lo haya editado. Mascota pendiente (espacios reservados). README actualizado a la v0.6.0 y openapi.json regenerado.

## 2026-11-24 · Fase 8.5: servicio de ingesta (en Docker, decisión de Kevin para mantener la estructura)
- Comprobado: Docling convierte Word (.docx) sin páginas (los fragmentos irán sin número de página) y `convert()` admite `page_range` y `progress_callback`, que avisa al terminar cada página (PageCompletedProgress): permite mostrar el progreso por páginas.
- Imagen `coriot-ingesta` (`ingest/Dockerfile.servicio`, `ingest/requirements-servicio.txt`, `.dockerignore`): python:3.12-slim, torch 2.15.0 + torchvision 0.29.2 solo CPU, docling 2.152.0 (con docling-core 2.108.0, docling-ibm-models 4.0.4, docling-parse 7.27.1), transformers 5.24.0, huggingface_hub 1.33.0, numpy 2.5.5, psycopg 3.3.9; 3,02 GB. Modelos: `~/.cache/huggingface` (1,1 GB) montada en solo lectura con HF_HUB_OFFLINE=1. Los .py se copian con --chmod=644 (ingesta.py tiene 600 en el equipo). Prueba: IA620.pdf, 3 páginas en 5,5 s dentro del contenedor.
- Migración `ingest/sql/005_progreso.sql`: columna `subidas.progreso` (jsonb).
- Servicio `ingesta` en Docker funcionando (compose; copia docker-compose.yml.bak-20261124-ingesta): `ingest/servicio.py` procesa la cola de una en una con Docling en CPU y vectores en Ollama; crea documento o nueva versión, ingesta y fragmentos en una sola transacción; progreso por páginas en `subidas.progreso`; errores visibles en la página; si Ollama no responde, la subida vuelve a la cola; al arrancar recupera lo que quedó «procesando»; limpieza diaria de subidas sin confirmar de más de 7 días. Imagen con stop_grace_period de 2 min, modelos montados en solo lectura.
- API: el listado de subidas incluye el progreso y la página lo muestra con una barra («Procesando · página X de N»); las subidas con error tienen «Quitar».
- Mascota de Coriot (robot volador) añadida a la página de subida: recortada sin fondo ni sombra (256×256, `api/app/mascota.png`), servida en `/subir/mascota.png`; aparece en la entrada, en la barra superior y como icono de la pestaña. 88 pruebas pasan. RAG en pausa por decisión de Kevin: pendientes la fase 9 (copias) y la validación con un compañero (8.6).

## 2026-11-27 · RAG: búsqueda con contexto (API v0.7.0)
- En las preguntas de seguimiento de coriot-documentos, gemma reformula la pregunta añadiendo solo el trabajo del que se habla (instrucción «B2») y se unen dos búsquedas: la de la pregunta tal cual y la de la reformulada (10 fragmentos más parecidos). La primera pregunta del chat no cambia. Si la reformulación falla, se usa la búsqueda normal. Se hace dentro del límite de 2 peticiones simultáneas; el registro guarda el tiempo, no el texto.
- 2026-11-27 · Mejora 1 del RAG: los vectores se calculan con el título del documento delante del fragmento (el texto guardado no cambia). Aplicada a los 10 documentos con `ingest/tools/revectorizar_titulo.py` (sin volver a pasar Docling; menos de 1 s por documento; ingestas anteriores inactivas como respaldo, `--deshacer` disponible; copia previa `backups/coriot_rag_antes_titulo_20261127.dump`). ingesta.py y servicio.py ya vectorizan así los documentos nuevos (marca `qwen3-embedding:0.6b+titulo` en ingestas); servicio reconstruido. Commit ingest 1528fea.

## 27-nov-2026 — Mejora 4: limpieza de ingestas
- Limpieza única en una transacción, comprobando antes de confirmar que cada documento conserva su ingesta activa f500.
- Borradas 37 ingestas (9 f1000 activas, 9 f1000 inactivas y 19 f500 inactivas); sus fragmentos se borraron en cascada.
- Quedan 10 ingestas f500 activas y 183 fragmentos.
- Limpieza automática diaria añadida a servicio.py (DIAS_INGESTAS_INACTIVAS=30). Imagen de ingesta reconstruida. Commit ingest 5092539.

## 2026-11-30 — Marca y tema estándar en Open WebUI
- Creada compose/openwebui/ con Dockerfile (parte de ghcr.io/open-webui/open-webui:v0.11.4 y cambia la línea `WEBUI_NAME += ' (Open WebUI)'` de env.py por `pass`; falla si no encuentra la línea), temas/estandar/ y la guía TEMAS.md.
- docker-compose.yml: el servicio openwebui pasa de `image:` a `build: ./openwebui` con la imagen coriot/openwebui:v0.11.4-coriot1; añadidas WEBUI_NAME="Coriot IA" y DEFAULT_PROMPT_SUGGESTIONS="[]"; añadidos los montajes de solo lectura del tema en /app/build y /app/build/static (Open WebUI los copia al static del backend al arrancar). Copia previa en compose/docker-compose.yml.antes-tema.
- Creado compose/.env con TEMA=estandar.
- Verificado en el navegador: nombre, mascota en pestaña, barra lateral y avatar, colores y sin sugerencias. Lecciones: el navegador guarda los íconos en caché (Ctrl+F5 y, para la pestaña, cerrarla y abrirla de nuevo); al reemplazar archivos de un tema en uso hay que usar `sudo docker compose up -d --force-recreate openwebui`.

## 2026-11-30 (tarde) — Tipografías, código y temas de temporada
- custom.css de estandar: textos claros en el tema oscuro, delineado azul-magenta del cuadro de texto (#message-input-container), "Nuevo Chat" resaltado (#sidebar-new-chat-button), mascota del centro a 72 px (img con @sm:size-10 y src de /models/model/profile/image), bloques de código en #0A1430 (CodeMirror .cm-editor y su barra) y tipografías con @font-face.
- Creada compose/openwebui/fuentes/ (Inter, Museo Moderno 700, Space Mono 400 y 700, con licencias) y añadida al Compose la línea `./openwebui/fuentes:/app/backend/open_webui/static/fuentes:ro`.
- Creados los temas navidad y halloween (7 íconos de la mascota propios y 5 enlaces a estandar); TEMAS.md actualizada. Probados los tres temas en el navegador.
- Borrada la copia temas/estandar-v1. Tema activo al cierre: ver compose/.env.
- Documento técnico Coriot_IA_v3.docx: sección 7 con marca, temas y cómo cambiar de tema; fecha del documento al 30-nov-2026.

## 2026-11-30 — Micrófono e imágenes en Open WebUI (API v0.7.1)
- Micrófono: el dictado y el modo de voz de Open WebUI daban "permiso denegado". Causa: la página se abre por HTTP desde otro equipo y los navegadores solo permiten el micrófono en páginas seguras (HTTPS o localhost). Confirmado con la opción de Chrome que trata el origen como seguro (chrome://flags/#unsafely-treat-insecure-origin-as-secure), solo como prueba en el portátil del usuario. Se resolverá con HTTPS.
- Imágenes: adjuntar una imagen en Open WebUI daba error 422 porque la API solo aceptaba `content` como texto y Open WebUI envía una lista de partes (texto + imagen en base64).
- Cambios en la API: `main.py`, el mensaje acepta texto o lista de partes, separa las imágenes en el campo interno `imagenes` (solo `data:image/...`) y quita el bloque `<attached_files>` de Open WebUI. Nuevas funciones `_para_ollama` (imágenes en `images`, base64 sin prefijo) y `_para_lmstudio` (formato OpenAI con `image_url`), usadas en el chat normal y en streaming. `enrutador.py`: si algún mensaje de la conversación trae imagen, `auto` elige el perfil `vision`. `coriot-documentos` responde 400 si recibe imágenes.
- Copias previas: main.py.bak-imagenes, main.py.bak-imagenes2, main.py.bak-imagenes3 y enrutador.py.bak-imagenes en ~/coriot_ia/api/app.
- Contenedor de la API reconstruido y probado desde Open WebUI.

## 2026-12-01 — API v0.7.2 y títulos en Open WebUI
- Pruebas de imágenes: nuevo tests/test_imagenes.py (6 pruebas: formato de Ollama y de LM Studio, texto sin cambios, 422 con enlaces, auto → vision, 400 en coriot-documentos).
- Mensaje de sistema: al pedir una imagen, gemma devolvía una llamada inventada a "dalle.text2im" (imita otras plataformas porque no sabía qué podía hacer). La API antepone ahora el texto de config/sistema.txt a los modelos de chat (no a coriot-documentos), unido al del cliente si existe. Probado: ahora explica que no genera imágenes y ofrece alternativas.
- Fuentes duplicadas en coriot-documentos: en preguntas de seguimiento el modelo imitaba la sección "Fuentes" de sus respuestas anteriores (con páginas inventadas) y salía doble. rag.armar_mensajes quita esa sección de las respuestas anteriores; _transcripcion (reformulación) no cambia. Probado con preguntas de seguimiento: una sola sección.
- Versión 0.7.2 en main.py, README (secciones de imágenes y mensaje de sistema), openapi.json regenerado (estaba en 0.6.0) y comentario de visión en config/modelos.yaml. Commit 872dab4.
- Open WebUI (compose/docker-compose.yml): ENABLE_TITLE_GENERATION "True", TASK_MODEL_EXTERNAL "gemma4:12b" y TITLE_GENERATION_PROMPT_TEMPLATE en español (3 a 5 palabras, sin emojis). Las demás tareas en segundo plano siguen apagadas. Probado: "Proyecto ESP32 MQTT DHT22".
- Copias .bak de la API y de docker-compose.yml borradas.

## 2026-12-01 — Página de subida: mascota por tema, modo oscuro y tipografías
- api: app/mascotas/{estandar,navidad,halloween}.png (256×256, sin fondo ni sombra); /subir/mascota.png entrega la del tema (TEMA; si no existe o el nombre no es válido, la estándar) con Cache-Control no-cache; borrada app/mascota.png. pagina_subir.html con modo claro/oscuro, fuentes incrustadas y textos nuevos. CSP con font-src 'self' data:. 3 pruebas nuevas (103 pasan). Commit 702840e. Versión de la API sin cambios.
- compose: TEMA: ${TEMA:-estandar} en el environment de la API (copia previa docker-compose.yml.antes-mascota); comentario de .env y openwebui/TEMAS.md actualizados con el comando `sudo docker compose up -d openwebui api` y la sección de la mascota de /subir.
- Open WebUI: custom.css de estandar con la pantalla de inicio de sesión en tarjeta (fondo #111E3C, tarjeta #182646 con línea magenta, mascota del tema en ::before, campos con borde, botón #2A5BB0); aplicado con --force-recreate.
- Verificado en el navegador: los tres temas en el chat y en /subir, modo claro y oscuro, fuentes cargadas, huella de la mascota servida igual a la del tema activo.
- Documento técnico: el usuario actualiza a mano el párrafo «Temas por época» de la sección 7 con el comando para ambos servicios.

## 2026-12-03 — Repositorio unido y subido a GitHub
- Copia previa de los historiales en backups/git-antes-unir (api_git.tar.gz e ingest_git.tar.gz, más las carpetas .git originales como api.git e ingest.git).
- Instalado git-filter-repo 2.38.0 (apt) para mover cada historial a su subcarpeta; api tenía 25 commits (rama main) e ingest 4 (rama master); unidos con el commit 8f2a9ae.
- .gitignore en la raíz y compose/.env.example (TEMA=estandar); commit 3b521a6 con compose y docs (31 commits en total).
- Identidad global de git del usuario coriot-ia: coriot-ia <coriot-ia@localhost>.
- Llave ~/.ssh/id_ed25519_github (ed25519, con passphrase) registrada en la cuenta de GitHub del usuario como "Workstation Coriot IA"; ~/.ssh/config usa esa llave para github.com. Remoto origin git@github.com:coriot-develop/coriot-llm.git; primer push correcto y main enlazada con origin/main.
- Revisión antes de subir: ningún valor secreto en los archivos nuevos; los enlaces simbólicos de los temas son relativos.
- Pendiente opcional: README en la raíz del repositorio.

## 2026-12-09 — Evaluación de modelos con imágenes
Verificado que la v0.7.1 (imágenes) y la v0.7.2 (mensaje de sistema) ya estaban en git y en GitHub, con tests/test_imagenes.py; 103 pruebas pytest pasan. Nueva herramienta api/tools/evaluar_imagenes.py (solo biblioteca estándar; streaming para medir la primera palabra; calentamiento previo por modelo). Conjunto de evaluación en data/evaluacion/imagenes/: 6 imágenes del artículo del nodo espectral (diagrama de conexiones, foto del montaje, gráfica de espectros, captura de código Arduino, tabla de resultados, diagrama de flujo) y preguntas_imagenes.csv con 12 preguntas. Ejecutada con gemma4:12b y qwen3.5:9b: 24/24 sin errores; resultados en data/evaluacion/resultados_imagenes_20261209_1010.md y .csv.

## 2026-12-09 — coriot-documentos con imágenes (API v0.8.0 a v0.8.2)
Antes de programar se simuló el flujo a mano en Open WebUI (descripción con auto y pregunta a coriot-documentos con esa descripción): con el diagrama de flujo, la gráfica de espectros y la foto del montaje del artículo SpectraNode, la búsqueda encontró el documento correcto las 3 veces (la gráfica incluso en sus páginas, 8-9). Con la foto afirmó que la caja dorada era el AS7265x, cuando es el OHSP-350C. Implementado en app/rag.py y app/main.py: v0.8.0 (descripción con gemma, búsqueda con pregunta más descripción, la imagen vuelve al último mensaje porque model_dump la excluía, reglas 7 a 10, perfil vision, máximo 3 imágenes, línea final con la descripción usada); v0.8.1 (descripción en texto plano y limpieza de formato y LaTeX, tope de 350 a 500 tokens porque la de la gráfica salía cortada, regla 11 contra el relleno); v0.8.2 (lo que sale de la imagen no lleva cita: gemma escribía «[Descripción de la imagen]»). 115 pruebas pytest. Desplegado y probado en Open WebUI.

## 2026-12-10 — API v0.9.0: archivos de texto descargables
- Punto de restauración previo: etiqueta git v0.8.2 (subida a GitHub) e imagen compose-api:v0.8.2.
- Nuevo app/archivos.py (herramienta crear_archivo, descarga en /archivos/<código>/<nombre> y limpieza de caducados) y config/sistema_archivos.txt (mensaje de sistema cuando gemma tiene la herramienta). main.py: ofrece la herramienta a gemma4:12b en Ollama, recoge sus llamadas con y sin streaming, añade los enlaces al final de la respuesta y lanza la limpieza cada hora; versión 0.9.0. tests/conftest.py simula llamadas a herramientas y hay tests/test_archivos.py.
- compose: el servicio api monta data/archivos (creada con permisos 750) y lee ARCHIVOS_ACTIVO y ARCHIVOS_URL_BASE de compose/.env (ARCHIVOS_ACTIVO=1 y la dirección http://192.168.88.248:8000); compose/.env.example con los valores de ejemplo.
- Commit 404c4e1 (código) subido a GitHub. openapi.json salió con otra sangría en ese commit y se devolvió al formato original en el de documentación.

## 2026-12-14 — Evaluación integral de la v0.9.0
- Paquete `~/coriot_ia/evaluacion/` (bloques A, R, B, C, D, E, F, G y H) ejecutado el 11-12 desde las 15:13 (114,7 min); el bloque H (caídas) se corrió el 14-12.
- Resultados en `data/evaluacion/integral_20261211_1513/`; informe y juicio en `docs/EVALUACION_INTEGRAL_20261211.md`.
- La limpieza borró 13 claves `eval_*` y 102 carpetas de archivos; /health ok al terminar.
- Detectado: `nvidia-smi` falla con "Driver/library version mismatch" (el driver se actualizó y no se reinició el equipo).
- Corregida la expresión regular de DOI en `evaluacion/bloques_calidad.py` (arrastraba la comilla invertida final).

## 2026-12-14 — API v0.9.1 (mejoras de la evaluación integral)
- Entrada demasiado larga: la API estima el tamaño (4,5 caracteres por token, 1500 por imagen; reserva max_tokens o 1024) y responde 400 con un mensaje claro en lugar de dejar que Ollama recorte en silencio. Con código o tablas la estimación se queda corta.
- Aviso de cola: en streaming, si no hay turno libre, el usuario ve "⏳ _Tu consulta está en cola…_" y luego la respuesta; el aviso se quita del historial que vuelve al modelo.
- gemma4:12b se pide con keep_alive de 30 min (MANTENER_MODELO, MANTENER_TIEMPO).
- Perfil vision solo con gemma4:12b (qwen con imagen iba en parte en CPU: 13,9 tok/s).
- Vigilante de LM Studio: descarga a los 60 s sin uso (antes 300).
- LM Studio solo como respaldo: /v1/models ya no lista sus modelos (MOSTRAR_LMSTUDIO=1 los muestra); sin reintento de carga.
- Mensajes de sistema: responder en el idioma del usuario y no inventar DOI, URL ni títulos (remitir a Google Scholar, Scopus o IEEE Xplore). Regla de idioma reforzada en el RAG.
- Paquete de evaluación: el aviso de cola no cuenta como primera palabra; F espera 400 con ~20 000 tokens; nuevo prueba_v091.py.
- Pruebas automáticas: 169 pasan.

## 2026-12-14 — Respaldo con gemma en LM Studio (API v0.9.1)
- Descargado en LM Studio google/gemma-4-12b (Gemma 4 12B Instruct, Q4_K_M, 7,56 GB), el mismo modelo que gemma4:12b de Ollama.
- Enrutador: rapido = gemma4:12b → google/gemma-4-12b; general = gemma4:12b → qwen3.5:9b → google/gemma-4-12b → qwen/qwen3.5-9b; vision = solo gemma4:12b; analisis sin cambios (qwen, necesita razonamiento).
- En LM Studio, gemma responde texto pero la imagen da error ("terminated"): marcado sin visión.
- 170 pruebas automáticas pasan.

## 2026-12-14 — Ollama y la API atienden 3 consultas a la vez
- Hallazgo: Ollama tenía OLLAMA_NUM_PARALLEL=1 (n_seq_max = 1): aunque la API dejaba pasar 2, se procesaban de una en una.
- Ollama: /etc/systemd/system/ollama.service.d/paralelo.conf con Environment="OLLAMA_NUM_PARALLEL=3" (fuera del repositorio). gemma4:12b sigue 100 % en GPU (49/49 capas); cada consulta paralela reserva unos 650-770 MiB de caché de contexto.
- API: MAX_CONCURRENTES en docker-compose.yml (por defecto 2) y MAX_CONCURRENTES=3 en compose/.env. Debe coincidir con OLLAMA_NUM_PARALLEL.
- Para volver atrás: borrar paralelo.conf (o poner 2) + daemon-reload + restart ollama, y quitar la línea de compose/.env + docker compose up -d api.
- Nuevo script evaluacion/carga_paralelo.py: repite un escalón del bloque G con las mismas preguntas por usuario.

## 2026-12-15 — API v0.9.2: varios archivos en una respuesta (caso A7)
- Problema (evaluación A7 y experimento evaluacion/experimento_archivos.py): con la herramienta crear_archivo (un archivo por llamada) gemma creaba uno solo cuando se pedían varios y en el texto decía haber creado los demás.
- Cambio: la herramienta pasa a ser crear_archivos, con una lista de archivos (nombre y contenido) en una sola llamada; se retira crear_archivo. Si un archivo de la lista falla, los demás se crean y se avisa cuál no. Sin cambios en límites, extensiones, rutas, caducidad ni en qué modelos la reciben. Mensaje de sistema con archivos ajustado.
- 176 pruebas automáticas pasan.

## 2026-12-15 — API v0.9.3: avisos claros sin el motor principal
- Con Ollama caído, una consulta con imagen (auto o perfil vision) responde 503 explicando que las imágenes solo las atiende el motor principal y que se puede repetir sin la imagen o esperar; coriot-documentos responde 503 explicando que la búsqueda necesita el motor principal (antes decía, sin ser cierto, "La base de conocimiento no responde"). Cada caso deja una línea en el log de la API. Las imágenes nunca se envían a LM Studio.
- 182 pruebas automáticas pasan.

## 2026-12-15 — Copia de seguridad manual (provisional)
- Archivo copia_coriot_20261215_1233.tar (41 MB, permisos 600): en el home de la workstation y en el portátil del responsable (fuera de git y de nubes compartidas).
- Contiene: coriot_rag.dump (pg_dump -Fc de coriot_rag, 5 tablas con datos, 1 MB), openwebui_data.tgz (volumen compose_openwebui-data sin la carpeta cache: cuentas, chats y configuración; Open WebUI se detuvo unos segundos para copiarlo) y coriot_datos.tgz (data/documentos, secrets/ y compose/.env).
- No contiene modelos (se descargan de nuevo), código ni docs (están en GitHub).
- Es una copia única mientras se decide con el jefe la copia rutinaria (fase 9).
