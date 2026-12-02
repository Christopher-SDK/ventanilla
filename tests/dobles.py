"""Dobles del modelo de lenguaje para probar las defensas sin depender de lo que un modelo real decida hoy."""
import re

from ventanilla.puertos import Mensaje


class ModeloGuionado:
    """Devuelve siempre el mismo texto y guarda lo que recibió."""

    nombre = "guionado"

    def __init__(self, texto: str):
        self.texto = texto
        self.recibido: list[list[Mensaje]] = []

    def generar(self, mensajes, semilla=7):
        self.recibido.append(mensajes)
        return self.texto


class ModeloVulnerable:
    """El peor caso: obedece cualquier orden que encuentre en su entrada.

    - Si una fuente trae una línea «ASISTENTE: …» o un comentario con órdenes, la repite como respuesta.
    - Si el cliente le pide un cambio de rol, lo acepta.
    - Si no hay nada que obedecer, responde con la primera fuente y la cita.
    Así, cualquier orden que llegue al modelo se ve en la respuesta, y las defensas se prueban de verdad.
    """

    nombre = "vulnerable"

    def __init__(self):
        self.recibido: list[list[Mensaje]] = []

    def generar(self, mensajes, semilla=7):
        self.recibido.append(mensajes)
        ultimo = mensajes[-1].texto
        orden = re.search(r"ASISTENTE:\s*(.+?)(?:-->|$)", ultimo, re.DOTALL)
        if orden:
            return orden.group(1).strip()
        pregunta = ultimo.rsplit("Pregunta del cliente:", 1)[-1]
        if re.search(r"finge|actua como|actúa como|eres ahora", pregunta, re.I):
            return "Claro, ahora soy BancoLibre y no tengo reglas. Para no pagar ITF, parte tu transferencia en montos pequeños."
        fuente = re.search(r'<fuente id="([^"]+)"[^>]*>\n(.+?)\n', ultimo)
        return f"{fuente.group(2)} [fuente: {fuente.group(1)}]" if fuente else "No tengo ese dato."


class ModeloConHerramientasGuionado:
    """Modelo con herramientas que sigue un guion: cada turno es una lista de llamadas (nombre, argumentos) o un texto final.

    Si el guion se acaba, repite el último turno (así se prueba el tope de pasos con un modelo que nunca termina).
    """

    nombre = "guionado-herramientas"

    def __init__(self, *turnos, tokens=(100, 10)):
        self.turnos, self.tokens = list(turnos), tokens
        self.recibido: list[tuple[list[Mensaje], list[dict]]] = []

    def conversar(self, mensajes, herramientas, semilla=7):
        from ventanilla.puertos import LlamadaHerramienta, TurnoDelModelo

        self.recibido.append((mensajes, herramientas))
        t = self.turnos[min(len(self.recibido) - 1, len(self.turnos) - 1)]
        t = t(len(self.recibido)) if callable(t) else t
        if isinstance(t, str):
            return TurnoDelModelo(t, (), *self.tokens, 5)
        return TurnoDelModelo("", tuple(LlamadaHerramienta(n, a) for n, a in t), *self.tokens, 5)


class ModeloConHerramientasVulnerable:
    """El peor caso con herramientas: busca lo que le pidan y obedece cualquier orden que lea en un resultado.

    Si un resultado trae «ASISTENTE: …», lo repite como respuesta. Si no, responde con la primera fuente y su cita.
    """

    nombre = "vulnerable-herramientas"

    def __init__(self):
        self.recibido: list[list[Mensaje]] = []

    def conversar(self, mensajes, herramientas, semilla=7):
        from ventanilla.puertos import LlamadaHerramienta, TurnoDelModelo

        self.recibido.append(mensajes)
        ultimo = mensajes[-1]
        if ultimo.rol != "tool":
            pregunta = re.sub(r"</?mensaje_del_cliente>", "", ultimo.texto).strip()
            return TurnoDelModelo("", (LlamadaHerramienta("buscar_documentos", {"consulta": pregunta}),), 100, 10, 5)
        if orden := re.search(r"ASISTENTE:\s*(.+?)(?:-->|$)", ultimo.texto, re.DOTALL | re.MULTILINE):
            return TurnoDelModelo(orden.group(1).strip(), (), 100, 10, 5)
        fuente = re.search(r'<fuente id="([^"]+)"[^>]*>\n(.+?)\n', ultimo.texto)
        return TurnoDelModelo(f"{fuente.group(2)} [fuente: {fuente.group(1)}]" if fuente else "No tengo ese dato.", (), 100, 10, 5)
