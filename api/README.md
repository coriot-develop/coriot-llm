# Coriot_IA API

API interna para consultar modelos de lenguaje que se ejecutan localmente en la workstation del laboratorio. Usa un formato compatible con OpenAI.

Versión 0.1.0. Modelos disponibles: los que devuelve `GET /v1/models` (hoy `gemma4:12b` y `qwen3.5:9b`).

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

Estado de la API y del motor. Respuesta:

    {"api": "ok", "ollama": "ok"}

`"ollama": "caido"` indica que el motor no responde.

### GET /v1/models

Lista los modelos disponibles, en formato OpenAI:

    {"object": "list", "data": [{"id": "gemma4:12b", "object": "model", "owned_by": "ollama"}]}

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
| 504 | El motor tardó demasiado (tiempo máximo de 300 s) |

## Notas de uso

- El contexto está fijado en 16384 tokens por petición.
- Solo caben unos modelos a la vez en la GPU (16 GB): cambiar de modelo hace que el motor descargue uno y cargue otro, y esa primera petición tarda unos segundos más.
- Límite provisional de 2 peticiones simultáneas; el resto espera. Se afinará tras las pruebas de carga.
- Esta versión no admite streaming ni imágenes.
- Windows PowerShell 5.1: hay que enviar el cuerpo como bytes UTF-8, por ejemplo `-ContentType "application/json; charset=utf-8" -Body ([System.Text.Encoding]::UTF8.GetBytes($cuerpo))`. Si no, con tildes la API responde un error de cuerpo. Al mostrar la respuesta, las tildes pueden verse mal por la codificación de esa consola.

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
| NUM_CTX | 16384 |
| MAX_CONCURRENTES | 2 |
| TIMEOUT_S | 300 |
| API_HOST | 127.0.0.1 en la imagen (el compose usa 0.0.0.0) |
| API_PORT | 8000 |
| API_KEYS_FILE | /run/secrets/api_keys.json |
