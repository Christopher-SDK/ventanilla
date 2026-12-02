"""Fuzzing del contrato OpenAPI con Schemathesis: entradas generadas a partir del esquema, ninguna puede dar 500 ni salirse del contrato."""
import schemathesis
from hypothesis import HealthCheck, settings

from ventanilla.adaptadores.api import crear_app
from ventanilla.configuracion import construir, construir_agente
from tests.dobles import ModeloConHerramientasGuionado, ModeloGuionado


class EmbeddingsDeterministas:
    """Vectores por hash de palabras: el fuzzing genera textos que nunca se grabaron."""

    nombre = "hash"

    def vectores(self, textos):
        import hashlib

        salida = []
        for t in textos:
            v = [0.0] * 64
            for palabra in t.lower().split():
                v[int(hashlib.md5(palabra.encode()).hexdigest(), 16) % 64] += 1.0
            salida.append(v)
        return salida


_ASISTENTE = construir(modelo=ModeloGuionado("Debes enviarla antes de las 15:00. [fuente: tarifario]"), embeddings=EmbeddingsDeterministas())
_AGENTE = construir_agente(asistente=_ASISTENTE, modelo=ModeloConHerramientasGuionado([("calcular_itf", {"monto_soles": 1500})], "El ITF es S/ 0,05. [fuente: itf]"))
APP = crear_app(_ASISTENTE, agente=_AGENTE, por_minuto=10**9)
schema = schemathesis.openapi.from_asgi("/openapi.json", APP)


@schema.parametrize()
@settings(max_examples=60, deadline=None, derandomize=True, suppress_health_check=list(HealthCheck))  # siempre los mismos casos: una prueba que falla al azar no sirve
def test_la_api_cumple_su_contrato(case):
    case.call_and_validate()
