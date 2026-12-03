# Coriot IA — plataforma de LLM locales del laboratorio

Coriot IA ofrece a los miembros de CORIOTLAB un chat con modelos de lenguaje que se ejecutan por completo en una workstation del laboratorio, sin enviar datos a internet. Incluye una API compatible con OpenAI que elige el modelo según la tarea, una interfaz de chat con la marca del laboratorio y un RAG que responde con citas a partir de los documentos que suben los propios miembros.

## Arquitectura

```mermaid
flowchart LR
    U["Usuarios del laboratorio<br/>(red local o VPN)"] -->|":3000"| OW["Open WebUI<br/>chat Coriot IA"]
    U -->|":8000 /subir"| API
    OW -->|"/v1"| API["API FastAPI<br/>enrutador · RAG · subida"]
    API -->|"chat, visión, embeddings"| OL["Ollama"]
    API -->|"alternativa"| LM["LM Studio"]
    API -->|"búsqueda"| DB[("PostgreSQL + pgvector")]
    API -->|"archivos subidos"| FS["data/"]
    FS --> ING["Servicio de ingesta<br/>Docling"]
    ING -->|"embeddings"| OL
    ING -->|"fragmentos y vectores"| DB
```

Los motores y la base de datos solo escuchan en `127.0.0.1`. La API y Open WebUI se usan desde la red del laboratorio o la VPN, con acceso controlado por `ufw`; nada se expone a internet.

## Componentes

| Servicio | Puerto | Función |
|---|---|---|
| `api` (Docker) | 8000 | API estilo OpenAI: claves por usuario, modelo `auto`, streaming, imágenes, RAG y página `/subir` |
| `openwebui` (Docker) | 3000 | Interfaz de chat (Open WebUI v0.11.4 con la marca Coriot), conectada solo a la API |
| `rag-db` (Docker) | 127.0.0.1:5432 | PostgreSQL 18 + pgvector 0.8.7: documentos, fragmentos y vectores |
| `ingesta` (Docker) | — | Extrae el texto de los PDF con Docling, lo fragmenta y lo vectoriza |
| Ollama (systemd) | 127.0.0.1:11434 | Motor principal: `gemma4:12b`, `qwen3.5:9b` y `qwen3-embedding:0.6b` |
| LM Studio (systemd) | 127.0.0.1:1234 | Motor alternativo: `qwen/qwen3.5-9b` |

## Modelos en la API

| `model` | Uso |
|---|---|
| `auto` | Elige el perfil según la consulta: `rapido`, `general`, `vision` o `analisis` (`api/config/modelos.yaml`) |
| `auto:<perfil>` | Fuerza un perfil concreto |
| `coriot-documentos` | Responde con los documentos del laboratorio, con citas y fuentes (solo texto) |
| `gemma4:12b`, `qwen3.5:9b`, `qwen/qwen3.5-9b` | Un modelo concreto (`gemma4:12b` es el de uso general) |

## Configuración

Los secretos viven en `secrets/` (permisos 700) y **nunca** entran en git:

| Archivo | Contenido |
|---|---|
| `api_keys.json` | Hash SHA-256 de la clave de cada usuario (se crean con `api/tools/crear_clave.py`) |
| `openwebui.env` | `WEBUI_SECRET_KEY`, clave de API de Open WebUI y correo del administrador |
| `postgres_admin_password.txt` | Contraseña del usuario `postgres` |
| `postgres_rag_app_password.txt` | Contraseña de `rag_app`, usada por la API y la ingesta |
| `sesiones_clave.txt` | Clave que firma las cookies de la página `/subir` |

En `compose/.env` (copia de `compose/.env.example`) se elige el tema visual: `TEMA=estandar`, `navidad` o `halloween`.

## Arranque

Requisitos: Ubuntu 24.04, GPU NVIDIA con su driver y NVIDIA Container Toolkit, Docker con Compose, y Ollama y LM Studio instalados como servicios con sus modelos descargados. Las rutas de `compose/docker-compose.yml` asumen el repositorio en `/home/coriot-ia/coriot_ia`.

```bash
mkdir -p data/subidas data/documentos
cd compose
cp .env.example .env
sudo docker compose up -d --build
```

La primera vez, el esquema de la base se crea aplicando en orden las migraciones de `ingest/sql/` (`001` a `005`).

- Chat: `http://<IP_DEL_SERVIDOR>:3000`
- Subida de documentos: `http://<IP_DEL_SERVIDOR>:8000/subir`
- Documentación interactiva de la API: `http://<IP_DEL_SERVIDOR>:8000/docs`
- Comprobación: `GET /health` (sin clave)

Para cambiar el tema: editar `TEMA` y ejecutar `sudo docker compose up -d openwebui api` (detalles en `compose/openwebui/TEMAS.md`).

## Uso de la API

```bash
curl http://<IP_DEL_SERVIDOR>:8000/v1/chat/completions \
  -H "Authorization: Bearer $CORIOT_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model": "auto", "messages": [{"role": "user", "content": "Explica qué es un controlador PID"}]}'
```

| Endpoint | Descripción |
|---|---|
| `GET /health` | Estado de la API, Ollama y LM Studio |
| `GET /v1/models` | Modelos disponibles |
| `POST /v1/chat/completions` | Chat; admite `stream: true` e imágenes adjuntas |
| `/subir` y `/subir/api/*` | Página de subida: entrada con la cuenta de Open WebUI, subir PDF, confirmar metadatos, corregir, retirar, restaurar y borrar documentos |

## Pruebas y herramientas

- `api/tools/correr_pruebas.sh`: pruebas con pytest dentro del contenedor (motores simulados).
- `api/tools/crear_clave.py`: crea la clave de API de un usuario.
- `api/tools/preguntar.py`: hace preguntas desde la terminal.
- `api/tools/prueba_carga.py`: prueba con varios usuarios simultáneos.
- `ingest/tools/`: evaluación de extracción, embeddings y búsqueda del RAG.

## Documentación

- `api/README.md`: referencia completa de la API (errores, streaming, imágenes, RAG, página de subida).
- `compose/openwebui/TEMAS.md`: temas visuales por época.
- `docs/`: registro del proyecto (`REGISTRO`, `DECISIONES`, `PRUEBAS`, `PENDIENTES`, `PUERTOS`).
