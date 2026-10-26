import hashlib
import hmac
import json
import os
from pathlib import Path

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

RUTA_CLAVES = Path(os.getenv("API_KEYS_FILE", "/run/secrets/api_keys.json"))
esquema = HTTPBearer(auto_error=False)


def _cargar_claves() -> dict:
    try:
        return json.loads(RUTA_CLAVES.read_text())
    except (OSError, ValueError):
        return {}


def usuario_actual(
    cred: HTTPAuthorizationCredentials | None = Depends(esquema),
) -> str:
    cabecera = {"WWW-Authenticate": "Bearer"}
    if cred is None:
        raise HTTPException(401, "Falta la clave de API", headers=cabecera)
    huella = hashlib.sha256(cred.credentials.encode()).hexdigest()
    for usuario, esperada in _cargar_claves().items():
        if hmac.compare_digest(huella, esperada):
            return usuario
    raise HTTPException(401, "Clave de API inválida", headers=cabecera)
