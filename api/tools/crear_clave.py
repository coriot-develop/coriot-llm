import hashlib
import json
import os
import secrets
import sys
from pathlib import Path

ruta = Path.home() / "coriot_ia" / "secrets" / "api_keys.json"
if len(sys.argv) != 2:
    sys.exit("Uso: python3 tools/crear_clave.py <usuario>")
usuario = sys.argv[1]
claves = json.loads(ruta.read_text()) if ruta.exists() else {}
if usuario in claves:
    sys.exit("Ya existe una clave para ese usuario")
clave = "cor-" + secrets.token_urlsafe(32)
claves[usuario] = hashlib.sha256(clave.encode()).hexdigest()
ruta.write_text(json.dumps(claves, indent=2))
os.chmod(ruta, 0o600)
print("Usuario:", usuario)
print("Clave (se muestra UNA sola vez, guárdala ya):", clave)
