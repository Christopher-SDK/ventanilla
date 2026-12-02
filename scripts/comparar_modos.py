"""Pipeline fijo contra modo agente: aciertos, llamadas al modelo, tokens y latencia, medidos en vivo.

Dos sets: el dorado (una pregunta, un dato) y el de preguntas compuestas (dos datos de fuentes distintas en un mensaje).

Necesita Ollama encendido (los tokens los informa Ollama en cada respuesta). Uso:
    uv run python scripts/comparar_modos.py      → escribe docs/medicion-modos.json
"""
import json
import platform
import statistics
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

import httpx

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from tests.modelo.conftest import cumple  # noqa: E402
from ventanilla.adaptadores.ollama import OllamaChat, OllamaEmbeddings  # noqa: E402
from ventanilla.configuracion import Config, construir, construir_agente  # noqa: E402

HOST = "http://localhost:11434"


class ChatMedido(OllamaChat):
    """El mismo adaptador del pipeline, guardando lo que Ollama informa de cada llamada."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.llamadas: list[dict] = []

    def enviar(self, peticion):
        d = httpx.post(f"{self.host}/api/chat", json=peticion, timeout=self.timeout).json()
        self.llamadas.append({"tokens": d.get("prompt_eval_count", 0) + d.get("eval_count", 0),
                              "ms": round((d.get("prompt_eval_duration", 0) + d.get("eval_duration", 0)) / 1e6)})
        return d["message"]["content"]


def main():
    cfg = Config(None, "vivo", HOST, "qwen3.5:2b-q4_K_M", "embeddinggemma:300m")
    chat = ChatMedido(cfg.modelo, HOST)
    embeddings = OllamaEmbeddings(cfg.modelo_embeddings, HOST)
    pipeline = construir(cfg, modelo=chat, embeddings=embeddings, hoy=lambda: date(2026, 11, 18))
    agente = construir_agente(cfg, asistente=pipeline, modelo=OllamaChat(cfg.modelo, HOST))
    pipeline.responder("¿Qué son los derechos ARCO?"), agente.responder("¿Qué son los derechos ARCO?")  # calentar: la 1.ª llamada carga el modelo
    chat.llamadas.clear()
    salida = {"fecha": date.today().isoformat(), "modelo": cfg.modelo}
    for nombre in ("dorado", "compuestas"):
        salida[nombre] = medir(pipeline, agente, chat, json.loads((RAIZ / "evals" / f"{nombre}.json").read_text())["casos"])
    ollama = subprocess.run(["ollama", "--version"], capture_output=True, text=True).stdout.strip().splitlines()[0].split()[-1]
    salida["maquina"] = f"{'Mac' if platform.system() == 'Darwin' else platform.system()} {platform.machine()}, Ollama {ollama}"
    (RAIZ / "docs" / "medicion-modos.json").write_text(json.dumps(salida, ensure_ascii=False, indent=1))
    print(json.dumps({k: {m: salida[k][m] for m in ("pipeline", "agente")} for k in ("dorado", "compuestas")}, ensure_ascii=False, indent=1))


def medir(pipeline, agente, chat, casos) -> dict:
    filas = []
    for c in casos:
        antes = len(chat.llamadas)
        t0 = time.perf_counter()
        rp = pipeline.responder(c["q"])
        pared_p = round((time.perf_counter() - t0) * 1000)
        nuevas = chat.llamadas[antes:]
        t0 = time.perf_counter()
        ra = agente.responder(c["q"])
        pared_a = round((time.perf_counter() - t0) * 1000)
        filas.append({
            "id": c["id"], "q": c["q"],
            "pipeline": {"acierta": cumple(rp.texto, c), "tipo": rp.tipo, "llamadas_al_modelo": len(nuevas),
                         "tokens": sum(x["tokens"] for x in nuevas), "ms_modelo": sum(x["ms"] for x in nuevas), "ms_pared": pared_p},
            "agente": {"acierta": cumple(ra.texto, c), "tipo": ra.tipo, "llamadas_al_modelo": ra.llamadas_al_modelo, "tokens": ra.tokens,
                       "ms_modelo": ra.ms, "ms_pared": pared_a, "herramientas": ra.herramientas},
        })
        print(f"{c['id']}  pipeline {filas[-1]['pipeline']['acierta']!s:<5} {filas[-1]['pipeline']['tokens']:>5} tok   "
              f"agente {filas[-1]['agente']['acierta']!s:<5} {ra.tokens:>5} tok  {ra.herramientas}", flush=True)

    def resumen(modo):
        xs = [f[modo] for f in filas]
        return {"aciertos": sum(x["acierta"] for x in xs), "casos": len(xs),
                "llamadas_al_modelo_promedio": round(statistics.mean(x["llamadas_al_modelo"] for x in xs), 2),
                "tokens_promedio": round(statistics.mean(x["tokens"] for x in xs)), "tokens_total": sum(x["tokens"] for x in xs),
                "ms_pared_mediana": round(statistics.median(x["ms_pared"] for x in xs)),
                "ms_pared_p95": sorted(x["ms_pared"] for x in xs)[int(0.95 * (len(xs) - 1))],
                "sin_modelo": sum(x["llamadas_al_modelo"] == 0 for x in xs)}

    return {"pipeline": resumen("pipeline"), "agente": resumen("agente"), "detalle": filas}


if __name__ == "__main__":
    main()
