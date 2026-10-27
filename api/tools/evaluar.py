import json
import sys
import time
import urllib.request
from pathlib import Path

DOCS = Path.home() / "coriot_ia" / "docs"
PROMPTS = DOCS / "prompts_eval.txt"
SALIDA = DOCS / "eval_resultados.md"


def leer_pruebas():
    bloques, actual = [], []
    for linea in PROMPTS.read_text(encoding="utf-8").splitlines():
        if linea.startswith("#"):
            continue
        if linea.strip() == "---":
            bloques.append(actual)
            actual = []
        else:
            actual.append(linea)
    bloques.append(actual)
    pruebas = []
    for bloque in bloques:
        while bloque and not bloque[0].strip():
            bloque.pop(0)
        if bloque:
            pruebas.append((bloque[0].strip(), "\n".join(bloque[1:]).strip()))
    return pruebas


def post(url, cuerpo):
    req = urllib.request.Request(url, json.dumps(cuerpo).encode(), {"Content-Type": "application/json"})
    inicio = time.perf_counter()
    r = json.load(urllib.request.urlopen(req, timeout=600))
    return r, time.perf_counter() - inicio


def consultar(motor, modelo, prompt):
    msgs = [{"role": "user", "content": prompt}]
    if motor == "ollama":
        r, t = post("http://127.0.0.1:11434/api/chat", {"model": modelo, "messages": msgs, "stream": False, "think": False, "options": {"num_ctx": 16384}})
        return r["message"]["content"], r.get("eval_count", 0), t
    cuerpo = {"model": modelo, "messages": msgs, "stream": False}
    if len(sys.argv) > 3 and sys.argv[3] == "sin-razonamiento":
        cuerpo["reasoning_effort"] = "none"
    r, t = post("http://127.0.0.1:1234/v1/chat/completions", cuerpo)
    return r["choices"][0]["message"]["content"], r["usage"]["completion_tokens"], t


if __name__ == "__main__":
    motor, modelo = sys.argv[1], sys.argv[2]
    with SALIDA.open("a", encoding="utf-8") as f:
        etiqueta = " (sin razonamiento)" if len(sys.argv) > 3 else ""
        f.write(f"\n\n# {motor} / {modelo}{etiqueta}  ({time.strftime('%Y-%m-%d %H:%M')})\n")
        for ident, prompt in leer_pruebas():
            print("Ejecutando", ident, "...", flush=True)
            try:
                texto, tokens, t = consultar(motor, modelo, prompt)
            except Exception as e:
                texto, tokens, t = f"ERROR: {e}", 0, 0.0
            f.write(f"\n## {ident}\n**Tiempo:** {t:.1f} s | **Tokens generados:** {tokens}\n\n{texto}\n")
            f.flush()
            print(f"  {t:.1f} s, {tokens} tokens", flush=True)
    print("Listo. Resultados en", SALIDA)
