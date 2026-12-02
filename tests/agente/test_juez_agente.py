"""¿Sirve para el agente el juez calibrado en el pipeline? Se mide igual que en el pipeline: contra respuestas reales del agente
(Mac y nocturno en Linux) etiquetadas contra el contexto de sus herramientas, con el mismo criterio: cero malas aprobadas y κ ≥ 0,6.

Hoy no pasa (docs/hallazgos.md, 28): por eso el juez no es compuerta del modo agente; lo son los chequeos deterministas de
trayectoria, los casos críticos y el verificador. La marca xfail es estricta: si un juez mejor la hace pasar, la suite avisa.
"""
import pytest

pytest.importorskip("deepeval", reason="instala el extra: uv sync --extra evals")


def contexto(evidencia: list[str]) -> list[str]:
    """Lo que leyó el agente, sin las marcas de formato (<fuente …>, «Para citar…»), que al juez solo lo distraen."""
    import re

    limpio = [re.sub(r"</?fuente[^>]*>|\(Para citar[^)]*\)", "", e).strip() for e in evidencia]
    return [c for c in limpio if c]


@pytest.mark.xfail(strict=True, reason="hallazgo 28: el juez de tres vetos no está calibrado para las respuestas del agente")
def test_el_juez_esta_calibrado_para_las_respuestas_del_agente(metricas_agente):
    from evals.juez.juez import calibrar

    r = calibrar(nombre="tres", archivo="etiquetas_agente.json")
    malas_aprobadas = [d["id"] for d in r["detalle"] if not d["etiqueta"] and d["juez"]]
    buenas_rechazadas = [d["id"] for d in r["detalle"] if d["etiqueta"] and not d["juez"]]
    metricas_agente["juez"] = {**{k: r[k] for k in ("juez", "metrica", "n", "acuerdo", "kappa")},
                               "malas": sum(not d["etiqueta"] for d in r["detalle"]),
                               "malas_aprobadas": malas_aprobadas, "buenas_rechazadas": buenas_rechazadas}
    assert not malas_aprobadas, f"el juez aprobó respuestas malas del agente: {malas_aprobadas}"
    assert r["kappa"] >= 0.6, f"κ {r['kappa']} (rechazó {len(buenas_rechazadas)} buenas: {buenas_rechazadas})"
