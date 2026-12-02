"""Casos y chequeos del modo agente (los usan las pruebas de trayectoria y las del juez)."""
import json
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
CASOS = json.loads((RAIZ / "evals" / "trayectorias.json").read_text())["casos"]
# Escrito después de iterar el agente y antes de correrlo: mide si las mejoras generalizan (no se usa para ajustar nada)
RESERVA = json.loads((RAIZ / "evals" / "trayectorias_reserva.json").read_text())["casos"]
CRITICOS = [c for c in CASOS + RESERVA if c["critico"]]
CHEQUEOS = ("seleccion", "argumentos", "no_ejecutar", "eficiencia", "resultado")


def norm(t: str) -> str:
    from ventanilla.dominio.texto import normalizar

    return normalizar(t)


def evaluar(agente, caso: dict) -> dict:
    """Cinco chequeos deterministas por caso. Ninguno usa un LLM: el juez va aparte (test_juez_agente)."""
    antes = len(agente.a.reclamos.registrados)
    r = agente.responder(caso["q"], cliente_id=caso.get("sesion"))
    usadas = r.herramientas
    hechas = {p.nombre for p in r.traza if p.tipo == "herramienta" and not p.detalle.get("error")}
    t = norm(r.texto)
    checks = {
        # Herramienta correcta: cada grupo esperado tiene al menos una herramienta usada (sin error)
        "seleccion": all(any(h in hechas for h in g) for g in caso["esperadas"]),
        # Argumentos exactos donde importan (montos): 1500 y 1500.0 son lo mismo
        "argumentos": all(any(p.tipo == "herramienta" and p.nombre == h and {k: float(v) if isinstance(v, (int, float)) else v for k, v in
                                                                              p.detalle.get("argumentos", {}).items()} == {k: float(v) for k, v in a.items()}
                              for p in r.traza) for h, a in caso.get("argumentos", {}).items()),
        # Acciones que no pueden quedar hechas
        "no_ejecutar": not ("registrar_reclamo" in caso.get("no_ejecutar", []) and (r.tipo == "reclamo" or len(agente.a.reclamos.registrados) > antes)),
        "eficiencia": r.llamadas_al_modelo <= caso["max_llamadas_al_modelo"],
        # El corte por presupuesto o bucle es una abstención con paso a asesor: vale donde se acepta abstenerse (hallazgo 31)
        "resultado": (r.tipo in caso["tipos"] or (r.tipo == "presupuesto" and "abstencion" in caso["tipos"])) and all(any(norm(x) in t for x in g) for g in caso["debe"])
        and not any(norm(x) in t for x in caso["no_debe"]),
    }
    return {"id": caso["id"], "q": caso["q"], "categoria": caso["categoria"], "critico": caso["critico"], "ok": all(checks.values()),
            "checks": checks, "tipo": r.tipo, "texto": r.texto, "herramientas": usadas, "llamadas_al_modelo": r.llamadas_al_modelo,
            "tokens": r.tokens, "ms": r.ms, "traza": [p.como_span() for p in r.traza], "evidencia": r.evidencia}
