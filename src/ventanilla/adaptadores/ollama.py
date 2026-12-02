"""Ollama por HTTP. Opciones fijas para que la salida sea lo más estable posible (temperatura 0, semilla, contexto)."""
import httpx

from ..puertos import LlamadaHerramienta, Mensaje, TurnoDelModelo

OPCIONES = {"temperature": 0, "num_ctx": 4096, "num_predict": 400, "top_k": 1}


class OllamaChat:
    def __init__(self, nombre: str, host: str, timeout: float = 180):
        self.nombre, self.host, self.timeout = nombre, host.rstrip("/"), timeout

    def peticion(self, mensajes: list[Mensaje], semilla: int) -> dict:
        return {
            "model": self.nombre,
            "messages": [{"role": m.rol, "content": m.texto} for m in mensajes],
            "stream": False,
            "think": False,
            "options": {**OPCIONES, "seed": semilla},
        }

    def enviar(self, peticion: dict) -> str:
        r = httpx.post(f"{self.host}/api/chat", json=peticion, timeout=self.timeout)
        r.raise_for_status()
        return r.json()["message"]["content"]

    def generar(self, mensajes, semilla=7):
        return self.enviar(self.peticion(mensajes, semilla))

    # --- con herramientas (modo agente) ------------------------------------------------
    @staticmethod
    def _mensaje(m: Mensaje) -> dict:
        d = {"role": m.rol, "content": m.texto}
        if m.llamadas:
            d["tool_calls"] = [{"function": {"name": c.nombre, "arguments": c.argumentos}} for c in m.llamadas]
        if m.herramienta:
            d["tool_name"] = m.herramienta
        return d

    def peticion_con_herramientas(self, mensajes: list[Mensaje], herramientas: list[dict], semilla: int) -> dict:
        return {**self.peticion(mensajes, semilla), "messages": [self._mensaje(m) for m in mensajes], "tools": herramientas}

    def enviar_con_herramientas(self, peticion: dict) -> dict:
        """Lo que se graba: texto, herramientas pedidas y el costo que informa Ollama (tokens y tiempo sin la carga del modelo)."""
        r = httpx.post(f"{self.host}/api/chat", json=peticion, timeout=self.timeout)
        r.raise_for_status()
        d = r.json()
        return {
            "texto": d["message"].get("content", ""),
            "llamadas": [{"nombre": c["function"]["name"], "argumentos": c["function"].get("arguments") or {}}
                         for c in d["message"].get("tool_calls") or []],
            "tokens_entrada": d.get("prompt_eval_count", 0),
            "tokens_salida": d.get("eval_count", 0),
            "ms": round((d.get("prompt_eval_duration", 0) + d.get("eval_duration", 0)) / 1e6),
        }

    def conversar(self, mensajes, herramientas, semilla=7):
        return turno(self.enviar_con_herramientas(self.peticion_con_herramientas(mensajes, herramientas, semilla)))


def turno(d: dict) -> TurnoDelModelo:
    return TurnoDelModelo(d["texto"], tuple(LlamadaHerramienta(c["nombre"], c["argumentos"]) for c in d["llamadas"]),
                          d["tokens_entrada"], d["tokens_salida"], d["ms"])


class OllamaEmbeddings:
    def __init__(self, nombre: str, host: str, timeout: float = 120):
        self.nombre, self.host, self.timeout = nombre, host.rstrip("/"), timeout

    def peticion(self, textos: list[str]) -> dict:
        return {"model": self.nombre, "input": textos}

    def enviar(self, peticion: dict) -> list[list[float]]:
        r = httpx.post(f"{self.host}/api/embed", json=peticion, timeout=self.timeout)
        r.raise_for_status()
        return r.json()["embeddings"]

    def vectores(self, textos):
        return self.enviar(self.peticion(textos))
