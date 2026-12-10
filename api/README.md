# Coriot_IA API

API interna para consultar modelos de lenguaje que se ejecutan localmente en la workstation del laboratorio. Usa un formato compatible con OpenAI.

Versión 0.9.0. Modelos disponibles: los que devuelve `GET /v1/models`, de los dos motores (hoy `gemma4:12b` y `qwen3.5:9b` en Ollama, y `qwen/qwen3.5-9b` en LM Studio).

## Dirección

    http://<IP_DEL_SERVIDOR>:8000

La IP puede cambiar mientras la workstation no tenga ubicación definitiva. Documentación interactiva: `http://<IP_DEL_SERVIDOR>:8000/docs`. El esquema completo está en `openapi.json` de este repositorio.

## Autenticación

Cada usuario tiene su propia clave de API, que se envía en la cabecera:

    Authorization: Bearer <clave>

Sin clave o con una clave inválida la API responde 401. Solo `GET /health` no la pide.

Las claves se crean en el servidor con `python3 tools/crear_clave.py <usuario>`. La clave se muestra una sola vez y en el servidor solo se guarda su hash (`~/coriot_ia/secrets/api_keys.json`, fuera de git). Si se pierde, se crea una nueva.

## Endpoints

### GET /health (sin clave)

Estado de la API y de los dos motores. Respuesta:

    {"api": "ok", "ollama": "ok", "lmstudio": "ok"}

Un motor con valor `"caido"` no responde.

### GET /v1/models

Lista los modelos de chat de los dos motores (sin los de embeddings), en formato OpenAI. `owned_by` indica el motor:

    {"object": "list", "data": [{"id": "gemma4:12b", "object": "model", "owned_by": "ollama"},
                                {"id": "qwen/qwen3.5-9b", "object": "model", "owned_by": "lmstudio"}]}

### POST /v1/chat/completions

Hace una consulta. Para cambiar de modelo basta con cambiar el campo `model`.

| Campo | Tipo | Notas |
|---|---|---|
| model | texto | Obligatorio. Un `id` de `/v1/models` |
| messages | lista | Obligatorio. Cada elemento: `role` (`system`, `user` o `assistant`) y `content` (texto) |
| temperature | número | Opcional, de 0 a 2 |
| top_p | número | Opcional, de 0 a 1 |
| max_tokens | entero | Opcional, de 1 a 8192 |
| stream | booleano | Debe ser `false`. Con `true` responde 400 (aún no soportado) |
| think | booleano | Opcional, `false` por defecto. Con `true` el modelo razona antes de responder (más lento) |

Ejemplo (Linux o Mac):

    curl -s http://<IP_DEL_SERVIDOR>:8000/v1/chat/completions \
      -H "Authorization: Bearer $CLAVE" \
      -H "Content-Type: application/json" \
      -d '{"model": "gemma4:12b", "messages": [{"role": "user", "content": "Hola"}]}'

Respuesta (resumida):

    {"id": "chatcmpl-...", "object": "chat.completion", "model": "gemma4:12b",
     "choices": [{"index": 0, "message": {"role": "assistant", "content": "..."}, "finish_reason": "stop"}],
     "usage": {"prompt_tokens": 21, "completion_tokens": 3, "total_tokens": 24}}

## Errores

| Código | Significado |
|---|---|
| 400 / 422 | Cuerpo no válido (JSON mal formado o mal codificado, campos incorrectos) o `stream: true` |
| 401 | Falta la clave o es inválida |
| 404 | El modelo pedido no está disponible |
| 502 | El motor no responde o devolvió un error |
| 503 | LM Studio no pudo cargar el modelo (falta de memoria de GPU) |
| 504 | El motor tardó demasiado (tiempo máximo de 300 s) |

## Notas de uso

- El contexto está fijado en 16384 tokens por petición.
- Solo caben unos modelos a la vez en la GPU (16 GB): cambiar de modelo hace que el motor descargue uno y cargue otro, y esa primera petición tarda unos segundos más.
- El motor se elige por el nombre del modelo: los de Ollama (`gemma4:12b`, `qwen3.5:9b`) van a Ollama y los de LM Studio (`qwen/qwen3.5-9b`) a LM Studio. Si un motor está caído, se siguen sirviendo los del otro.
- LM Studio: la API carga el modelo con 16384 de contexto si no lo está, y apaga su razonamiento por defecto (`think: true` lo activa). La API descarga de LM Studio los modelos que lleven 5 minutos sin usarse (como hace Ollama) para liberar VRAM; la siguiente petición lo vuelve a cargar. Si LM Studio no puede cargar un modelo por falta de memoria, la API responde 503.
- Límite provisional de 2 peticiones simultáneas; el resto espera. Se afinará tras las pruebas de carga.
- Esta versión no admite streaming ni imágenes.
- Windows PowerShell 5.1: hay que enviar el cuerpo como bytes UTF-8, por ejemplo `-ContentType "application/json; charset=utf-8" -Body ([System.Text.Encoding]::UTF8.GetBytes($cuerpo))`. Si no, con tildes la API responde un error de cuerpo. La respuesta declara `charset=utf-8`, así que las tildes se muestran bien.

## Seguridad

- La API va por HTTP sin cifrar, solo dentro de la red del laboratorio. No debe exponerse a Internet. HTTPS es obligatorio si se añade VPN o acceso externo.
- El acceso lo limita el firewall (ufw) con reglas por equipo, además de la clave de API.
- Los motores (Ollama y LM Studio) escuchan solo en local y solo la API habla con ellos.
- El registro de la API guarda usuario, modelo, tiempos y número de tokens, nunca el contenido de las consultas.

## Despliegue

La API corre en Docker con `network_mode: host` (para alcanzar a los motores en `127.0.0.1`). Variables de entorno:

| Variable | Valor por defecto |
|---|---|
| OLLAMA_URL | http://127.0.0.1:11434 |
| LMSTUDIO_URL | http://127.0.0.1:1234 |
| LMSTUDIO_IDLE_S | 300 |
| NUM_CTX | 16384 |
| MAX_CONCURRENTES | 2 |
| TIMEOUT_S | 300 |
| API_HOST | 127.0.0.1 en la imagen (el compose usa 0.0.0.0) |
| API_PORT | 8000 |
| API_KEYS_FILE | /run/secrets/api_keys.json |
| RAG_MODELO_EMBEDDINGS · RAG_PERFIL · RAG_K | qwen3-embedding:0.6b · f500 · 10 |
| RAG_CLAVE | /run/secrets/postgres_rag_app_password |
| OPENWEBUI_URL | http://127.0.0.1:3000 (para comprobar las cuentas de la página de subida) |
| SESIONES_CLAVE | /run/secrets/sesiones_clave (firma las sesiones de la página; nadie necesita conocerla) |
| DIR_SUBIDAS · DIR_DOCUMENTOS | ~/coriot_ia/data/subidas · ~/coriot_ia/data/documentos (montadas en la misma ruta) |
| SUBIDAS_MODELO · SUBIDAS_MAX_MB · SUBIDAS_MAX_LOTE | gemma4:12b · 50 · 20 |
| SESION_COOKIE_SEGURA | 0 (poner 1 cuando haya HTTPS) |
| ARCHIVOS_ACTIVO | 0 (en compose/.env; 1 activa la herramienta crear_archivo) |
| ARCHIVOS_URL_BASE | vacía (en compose/.env; dirección de la API vista desde el navegador, p. ej. http://<IP_DEL_SERVIDOR>:8000) |
| ARCHIVOS_DIR · ARCHIVOS_CADUCIDAD_H · ARCHIVOS_MAX_BYTES | ~/coriot_ia/data/archivos · 48 · 204800 |

## Probar sin escribir código

- Navegador: abrir `http://<IP_DEL_SERVIDOR>:8000/docs`, pulsar **Authorize**, pegar la clave de API (sin la palabra Bearer) y usar **Try it out** en cada endpoint. Para cambiar de modelo basta con cambiar el campo `model`. Cuidado: Swagger rellena los campos opcionales con valores mínimos (por ejemplo `"max_tokens": 1`, que corta la respuesta a una palabra); hay que borrar los campos que no se necesiten, dejando solo `model` y `messages`.
- Terminal: `python3 tools/preguntar.py "tu pregunta" [modelo]`. Pide la clave sin mostrarla; la variable `API_URL` cambia la dirección del servidor (por defecto `http://127.0.0.1:8000`).

## Pruebas automáticas

148 pruebas con pytest que simulan Ollama, LM Studio, Open WebUI y la base de datos (no usan la GPU ni las claves reales): clave ausente o falsa, listado de modelos, consulta por cada motor, carga de LM Studio con el contexto fijo, razonamiento apagado, errores 400, 404, 422, 502, 503 y 504, el modelo `coriot-documentos` (RAG) y la página de subida (sesiones, archivos, propuesta, confirmación, documentos y versiones) y la herramienta de archivos descargables (nombres, extensiones, límites, descarga y caducidad). Se ejecutan en un contenedor con:

    tools/correr_pruebas.sh

No prueban los motores reales ni PostgreSQL; eso se comprueba a mano con `tools/preguntar.py`, `tools/evaluar_rag.py`, `tools/probar_contexto.py`, `tools/probar_subida.py` y `tools/probar_documentos.py` (estos dos se ejecutan con `~/coriot_ia/ingest/.venv/bin/python` y piden la cuenta de Open WebUI).

## Elección automática de modelo (desde v0.3.0)

Con `"model": "auto"` la API elige el modelo según el tipo de petición, usando la matriz `config/modelos.yaml`.

| Perfil | Cuándo se usa | Modelos, en orden de preferencia |
| --- | --- | --- |
| rapido | Saludos y cortesía cortos (hasta 6 palabras, sin pregunta) | gemma4:12b |
| general | Todo lo demás | gemma4:12b → qwen3.5:9b → qwen/qwen3.5-9b |
| analisis | `"think": true` o `"model": "auto:analisis"`; activa el razonamiento | qwen3.5:9b → qwen/qwen3.5-9b |
| vision | Solo con `"model": "auto:vision"` (las imágenes aún no se admiten) | gemma4:12b → qwen3.5:9b |

- Para forzar un perfil: `"model": "auto:general"`, `"auto:rapido"`, etc. Un perfil inexistente da 400.
- Si el primer modelo del perfil no está o su motor no responde, se usa el siguiente. Si ninguno está disponible, da 503.
- La respuesta trae en `model` el modelo que respondió y en `coriot` el perfil y el motor usados.
- Pedir un modelo concreto (por ejemplo `"gemma4:12b"`) sigue funcionando igual que antes, sin enrutador.
- Para cambiar la matriz: editar `config/modelos.yaml` y reconstruir con `sudo docker compose up -d --build` en `~/coriot_ia/compose`.

Ejemplo:

```bash
curl -s http://<IP_DEL_SERVIDOR>:8000/v1/chat/completions \
  -H "Authorization: Bearer <CLAVE>" -H "Content-Type: application/json; charset=utf-8" \
  -d '{"model": "auto", "messages": [{"role": "user", "content": "¿Qué es un controlador PID?"}]}'
```

## Respuestas en streaming (desde v0.4.0)

Con `"stream": true` la respuesta llega por trozos mientras el modelo la genera, en el formato de eventos de OpenAI (`text/event-stream`), compatible con interfaces de chat como Open WebUI.

- El primer evento incluye el campo `coriot` con el perfil y el motor usados; el último es `data: [DONE]`.
- Si el modelo no existe o el motor no responde antes de empezar, se devuelve el error HTTP habitual (404, 502, 503, 504).
- Si el motor falla a mitad de la respuesta, llega un evento `{"error": {"message": ...}}` seguido de `[DONE]`.
- La petición ocupa su cupo de la cola mientras dura el stream; si el cliente se desconecta, el cupo se libera.
- El registro anota el tiempo al primer token (`primer_token=`).

Ejemplo (la opción `-N` de curl muestra los trozos según llegan):

~~~bash
curl -sN http://<IP_DEL_SERVIDOR>:8000/v1/chat/completions \
  -H "Authorization: Bearer <CLAVE>" -H "Content-Type: application/json; charset=utf-8" \
  -d '{"model": "auto", "stream": true, "messages": [{"role": "user", "content": "¿Qué es un controlador PID?"}]}'
~~~

## Documentos del laboratorio: modelo `coriot-documentos` (desde v0.5.0)

Al elegir el modelo `coriot-documentos`, la API busca en la base de conocimiento del laboratorio (PostgreSQL + pgvector) los 10 fragmentos más cercanos a la última pregunta y gemma responde solo con ellos. Desde la v0.7.0, en las preguntas de seguimiento gemma reformula además la pregunta como una completa (añadiendo solo el trabajo del que se habla) y se unen ambas búsquedas, así que no hace falta repetir el contexto (unos 0,8 s más; la primera pregunta del chat no cambia), citando con `[n]`. La sección **Fuentes** la añade el código con los documentos realmente citados; desde la v0.7.2, a las respuestas anteriores se les quita esa sección antes de pasárselas al modelo, para que no la imite y no salga duplicada. Si no hay evidencia, responde «No encontré evidencia suficiente en los documentos del laboratorio para responder esa pregunta.». Si la base no responde, devuelve 503.

## Página de subida de documentos (desde v0.6.0)

`http://<IP_DEL_SERVIDOR>:8000/subir` — cualquier miembro entra con su cuenta de Open WebUI (roles user y admin; la contraseña no se guarda, la sesión dura 8 h).

- **Subir:** PDF o Word (.docx), hasta 50 MB cada uno y 20 en revisión. Gemma propone título, autores, idioma, tipo, año y proyecto desde la primera página (de uno en uno y dentro del límite de concurrencia del chat); lo que no detecta queda vacío con aviso. Año y proyecto admiten «no aplica». Los «Datos del lote» rellenan los campos vacíos de todos los documentos subidos juntos. Al confirmar, el documento queda en cola para el servicio de ingesta. Los repetidos se detectan por hash.
- **Mis documentos** (el admin puede ver todos): corregir datos (sin reprocesar, con nota de cambios), subir una nueva versión (copia los datos de la actual), retirar del chat y restaurar, y borrar una versión o todas (no se puede deshacer).
- Solo quien subió un documento o el admin pueden cambiarlo.
- Endpoints internos de la página: `/subir/api/{login, logout, archivos, subidas, confirmar, subidas/{id}, documentos, documentos/{id}, documentos/{id}/retirar, documentos/{id}/restaurar}`.

## Imágenes en el chat (desde v0.7.1)

En `POST /v1/chat/completions`, el `content` de un mensaje puede ser texto o una lista de partes en formato OpenAI:

```json
{"role": "user", "content": [
  {"type": "text", "text": "¿Qué sensor es este?"},
  {"type": "image_url", "image_url": {"url": "data:image/png;base64,..."}}
]}
```

- Solo se aceptan imágenes adjuntas (`data:image/...`). Un enlace a internet devuelve 422, para que el servidor no descargue nada de fuera.
- La API envía la imagen a Ollama en el campo `images` y a LM Studio en formato OpenAI. Quita el bloque `<attached_files>` que añade Open WebUI.
- Con `auto`, si algún mensaje de la conversación trae una imagen se usa el perfil `vision`.
- `coriot-documentos` admite imágenes desde la v0.8.0: ver «Preguntar a los documentos con una imagen».
- La API no guarda las imágenes; Open WebUI sí conserva el archivo adjunto junto al historial del chat.

## Mensaje de sistema (desde v0.7.2)

Para los modelos de chat (no para `coriot-documentos`, que tiene sus propias reglas), la API antepone el texto de `config/sistema.txt`: le dice al modelo qué es Coriot IA y qué puede hacer (solo texto, ve imágenes pero no las genera, sin herramientas ni internet). Si el cliente envía su propio mensaje de sistema, se unen en uno solo con el de Coriot delante.

Para cambiarlo se edita `config/sistema.txt` y se reconstruye la API (`sudo docker compose up -d --build api` en `~/coriot_ia/compose`). Si el archivo está vacío o no existe, no se añade nada. La ruta se puede cambiar con la variable `SISTEMA_RUTA`.

Desde la v0.9.0, cuando gemma tiene la herramienta de archivos (ver la sección siguiente) se usa en su lugar `config/sistema_archivos.txt`, que explica cuándo usarla (variable `SISTEMA_ARCHIVOS_RUTA`).

## Preguntar a los documentos con una imagen (desde v0.8.0)

Con el modelo `coriot-documentos` se pueden adjuntar hasta 3 imágenes por mensaje (con más, error 400). La API:

1. Pide a gemma4:12b una descripción en texto plano de cada imagen: nombres, cifras y textos visibles, unas 200 palabras como máximo, temperatura 0 y sin razonamiento. Desde la v0.8.1 el código limpia el formato (negritas, viñetas, LaTeX) y el tope es de 500 tokens para que no se corte.
2. Busca en la base con la pregunta más la descripción.
3. gemma responde viendo la imagen y los fragmentos, con reglas extra: relacionar la imagen solo en lo que los fragmentos permiten afirmar; hablar en condicional si la relación depende solo del aspecto de la imagen; no afirmar qué es un objeto cuyo nombre no se lea en ella; citar solo fragmentos directamente relacionados; y no poner cita a lo que sale de la imagen.

Al final de la respuesta aparece la descripción usada para buscar. Si la descripción falla, se busca solo con el texto y se avisa. Solo cuentan las imágenes del último mensaje: las preguntas de seguimiento sin imagen funcionan como siempre. La descripción añade unos segundos antes de la primera palabra (unos 6 s en total en las pruebas).

Recomendación de uso: funciona muy bien con diagramas, gráficas y tablas que tienen nombres o cifras. Con fotos sin texto, conviene dar una pista en la pregunta (por ejemplo, «¿es este el montaje de medición espectral?»); sin ella, la respuesta puede añadir trabajos parecidos que no vienen al caso.

## Archivos de texto descargables (desde v0.9.0)

Con `gemma4:12b` (directo o elegido por `auto`), el modelo puede crear archivos de texto que el usuario descarga desde un enlace. No se ofrece a qwen, a LM Studio ni a `coriot-documentos`.

- La API ofrece a gemma una herramienta, `crear_archivo(nombre, contenido)`. gemma la usa solo si el usuario pide explícitamente un archivo para descargar o guardar; si pide código sin más, responde en el chat como siempre.
- La API no ejecuta nada: guarda el texto en `data/archivos/<código aleatorio>/<nombre>` y añade al final de la respuesta «📄 Archivo listo» con el enlace y el tamaño. No hay una segunda consulta al modelo.
- Extensiones permitidas: `.txt .md .csv .json .yaml .ino .c .cpp .h .py .sh .sql` (sin `.html` ni formatos de Office). Hasta 200 KB por archivo y 3 por respuesta. El nombre se limpia (sin rutas ni tildes, solo letras, números, `-` y `_`) y se quitan los ``` si el modelo envuelve el contenido. Si algo no cumple, la respuesta lo avisa con «⚠️ No se pudo crear».
- Descarga: `GET /archivos/<código>/<nombre>`, sin clave de API (el navegador no puede enviarla al hacer clic). Protege el código aleatorio de 22 caracteres del enlace. Se descarga siempre como texto plano (`text/plain`, `attachment`, `nosniff`), nunca se abre como página.
- Caducidad: 48 horas. Después la descarga da 404, y la API borra cada hora las carpetas caducadas.
- El registro anota usuario, nombre y tamaño del archivo, nunca su contenido.
- Interruptor: `ARCHIVOS_ACTIVO` en `compose/.env` (1 activa, 0 deja la API como la v0.8.2) y `ARCHIVOS_URL_BASE` con la dirección de la API tal como la ve el navegador. Se aplica con `sudo docker compose up -d api` en `~/coriot_ia/compose`. Si cambia la IP de la workstation, hay que actualizar `ARCHIVOS_URL_BASE`.
- Con HTTP, Chrome y Edge marcan la descarga como «no segura» y piden confirmarla («Conservar» o «Descargar de todos modos»). Se resolverá con HTTPS.
