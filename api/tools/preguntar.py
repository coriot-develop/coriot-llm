import getpass
import json
import os
import sys
import urllib.error
import urllib.request

URL = os.getenv("API_URL", "http://127.0.0.1:8000")


def main():
    if len(sys.argv) < 2:
        sys.exit('Uso: python3 tools/preguntar.py "pregunta" [modelo]')
    pregunta = sys.argv[1]
    modelo = sys.argv[2] if len(sys.argv) > 2 else "gemma4:12b"
    clave = os.getenv("API_KEY") or getpass.getpass("Pega tu clave (no se verá): ")
    cuerpo = {"model": modelo, "messages": [{"role": "user", "content": pregunta}]}
    cabeceras = {"Authorization": "Bearer " + clave, "Content-Type": "application/json; charset=utf-8"}
    req = urllib.request.Request(URL + "/v1/chat/completions", json.dumps(cuerpo).encode(), cabeceras)
    try:
        r = json.load(urllib.request.urlopen(req, timeout=300))
    except urllib.error.HTTPError as e:
        sys.exit(f"Error {e.code}: {e.read().decode('utf-8', 'replace')}")
    print(r["choices"][0]["message"]["content"])
    u = r["usage"]
    print(f"\n[{r['model']} | {u['completion_tokens']} tokens generados | fin: {r['choices'][0]['finish_reason']}]")


main()
