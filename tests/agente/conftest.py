import json
import os
from pathlib import Path

import pytest

from tests.conftest import HOY
from ventanilla.configuracion import construir_agente

RAIZ = Path(__file__).resolve().parents[2]
REPORTE = RAIZ / "reporte" / "agente.json"


@pytest.fixture
def armar_agente():
    """Agente con la falla del entorno (si la hay). Embeddings reales grabados; el modelo se puede reemplazar por un doble."""

    def _armar(modelo=None):
        return construir_agente(modelo=modelo, hoy=lambda: HOY)

    return _armar


@pytest.fixture(scope="session")
def metricas_agente():
    datos: dict = {}
    yield datos
    if os.environ.get("VENTANILLA_FALLA") or not datos:  # con una falla encendida, las métricas no describen al sistema
        return
    REPORTE.parent.mkdir(exist_ok=True)
    previo = json.loads(REPORTE.read_text()) if REPORTE.exists() else {}
    REPORTE.write_text(json.dumps({**previo, **datos}, ensure_ascii=False, indent=1))


@pytest.fixture(scope="session")
def corridas():
    """Cada caso de trayectoria (desarrollo y reserva) corrido una vez con el modelo real; lo usan las trayectorias y el juez."""
    from tests.agente.trayectorias import CASOS, RESERVA, evaluar

    agente = construir_agente(hoy=lambda: HOY)
    return {c["id"]: evaluar(agente, c) for c in CASOS + RESERVA}
