# Imagen derivada de Open WebUI para Coriot IA.
# Solo quita el sufijo " (Open WebUI)" que se añade al nombre de la aplicación
# (licencia de Open WebUI: permitido con 50 usuarios o menos en 30 días).
# Lo visual (logos y colores) NO va aquí: va en temas/<tema>/ montado desde el Compose.
ARG BASE=ghcr.io/open-webui/open-webui:v0.11.4
FROM ${BASE}

RUN sed -i "s/^\(\s*\)WEBUI_NAME += ' (Open WebUI)'/\1pass  # Coriot IA: sin sufijo/" /app/backend/open_webui/env.py \
 && ! grep -q "WEBUI_NAME += ' (Open WebUI)'" /app/backend/open_webui/env.py
