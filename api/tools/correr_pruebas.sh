#!/bin/sh
# Ejecuta las pruebas automáticas dentro de un contenedor (no usa la GPU ni los motores reales).
cd "$(dirname "$0")/.." || exit 1
sudo docker run --rm -v "$PWD":/srv -w /srv --user "$(id -u):$(id -g)" -e PYTHONDONTWRITEBYTECODE=1 compose-api python -m pytest -q -p no:cacheprovider "$@"
