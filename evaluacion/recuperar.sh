#!/bin/bash
# Solo por si la prueba de fallo se interrumpe a medias: vuelve a levantar todo y borra las claves temporales.
# Uso: bash recuperar.sh
cd "$(dirname "$0")" || exit 1
sudo systemctl start ollama
sudo systemctl restart lmstudio
sudo docker compose -f "$HOME/coriot_ia/compose/docker-compose.yml" up -d rag-db api
sleep 15
python3 -c "import comun; print('Claves temporales borradas:', comun.borrar_claves())"
echo "Estado:"; curl -s http://127.0.0.1:8000/health; echo
