# Puertos (PROVISIONALES, a confirmar al instalar cada servicio)
- Ollama 11434, LM Studio 1234, FastAPI 8000, PostgreSQL 5432, proxy 80/443
- Estado real al 2026-10-19: solo escuchan 53 y 631 en local
- Principio: los motores nunca alcanzables desde la LAN

- Ollama: 127.0.0.1:11434 (CONFIRMADO, 2026-10-20)
- LM Studio API: 127.0.0.1:1234 (CONFIRMADO, 2026-10-20)
- API FastAPI: 0.0.0.0:8000 (CONFIRMADO, 2026-10-27). Protegida por ufw: solo 192.168.14.45.
- LM Studio puerto interno del daemon: 127.0.0.1:41343 (visto en varios arranques).

## 2026-11-04 - Open WebUI
- 3000/tcp: Open WebUI (contenedor con network_mode host, escucha en 0.0.0.0). Sin regla en ufw todavía: solo accesible desde la propia workstation.

## 2026-11-05 - Ubicación definitiva y acceso por VPN
- Workstation en su lugar definitivo: cable enp128s31f6 con IP 192.168.88.248/24 (puerta de enlace 192.168.88.1), aún por DHCP.
- Acceso remoto por VPN WireGuard (rango 10.10.10.0/24; portátil del usuario 10.10.10.10). SSH escuchando en 0.0.0.0:22.
- ufw: regla del administrador "Anywhere ALLOW IN 10.10.10.0/24" (todos los puertos desde la VPN). Se eliminaron las reglas 8000 y 3000 desde 192.168.14.45 (red anterior).
- Acceso verificado desde la VPN: http://192.168.88.248:3000 (Open WebUI) y http://192.168.88.248:8000/docs (Swagger).
- 5432/tcp · PostgreSQL + pgvector (rag-db, Docker) · escucha en 127.0.0.1 · sin acceso desde la red. Publicado solo en 127.0.0.1 porque los puertos de Docker se saltan ufw.
