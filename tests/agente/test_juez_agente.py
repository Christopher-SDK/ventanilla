"""El juez calibrado (tres vetos, κ 0,92 contra 47 etiquetas humanas) sobre las respuestas libres del agente.

Los chequeos deterministas miran la trayectoria y las palabras clave; el juez mira si cada afirmación está respaldada por lo
que devolvieron las herramientas en ese turno. Así se ve lo que un chequeo por palabras no ve: una cifra real atribuida a otra cosa.
"""
import re

import pytest

from ventanilla.estadistica import wilson

pytest.importorskip("deepeval", reason="instala el extra: uv sync --extra evals")


def contexto(evidencia: list[str]) -> list[str]:
    """Lo que leyó el agente, sin las marcas de formato (<fuente …>, «Para citar…»), que al juez solo lo distraen."""
    limpio = [re.sub(r"</?fuente[^>]*>|\(Para citar[^)]*\)", "", e).strip() for e in evidencia]
    return [c for c in limpio if c]


def test_el_juez_aprueba_las_respuestas_libres_del_agente(corridas, metricas_agente):
    import os

    from deepeval.test_case import LLMTestCase

    from evals.juez.juez import RAIZ, JuezGrabado, TresJueces
    from ventanilla.adaptadores.grabadora import Grabadora

    os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "1")
    juez = JuezGrabado(Grabadora(RAIZ / "grabaciones", os.environ.get("VENTANILLA_MODO", "reproducir")),
                       os.environ.get("OLLAMA_HOST", "http://localhost:11434"))
    libres = [c for c in corridas.values() if c["tipo"] == "respuesta" and c["evidencia"]]
    veredictos = []
    for c in libres:
        caso = LLMTestCase(input=c["q"], actual_output=c["texto"], context=contexto(c["evidencia"]), retrieval_context=contexto(c["evidencia"]))
        # Los tres jueces de TresJueces, cada uno medido para saber cuál vetó (la decisión es la misma: pasa si aprueban los tres)
        vetos = [type(j).__name__ for j in TresJueces(juez).jueces if j.measure(caso) < j.threshold]
        veredictos.append({"id": c["id"], "q": c["q"], "texto": c["texto"], "aprobada": not vetos, "vetos": vetos})
    aprobadas = sum(v["aprobada"] for v in veredictos)
    bajo, alto = wilson(aprobadas, len(veredictos))
    metricas_agente["juez"] = {"respuestas": len(veredictos), "aprobadas": aprobadas, "wilson95": [round(bajo, 3), round(alto, 3)],
                               "rechazadas": [v for v in veredictos if not v["aprobada"]]}
    assert len(veredictos) >= 20, "muy pocas respuestas libres para medir"
    assert bajo >= 0.6, f"el juez aprobó {aprobadas}/{len(veredictos)} (Wilson 95 %: {bajo:.2f}–{alto:.2f}); rechazó {metricas_agente['juez']['rechazadas']}"
