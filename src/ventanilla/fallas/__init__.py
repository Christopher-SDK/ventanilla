"""Las fallas sembradas: 7 del pipeline y 3 del modo agente. Apagadas por defecto: se encienden con
VENTANILLA_FALLA=NOMBRE (o pytest --falla NOMBRE).

Cada una es una subclase que desactiva una defensa real, tal como podría pasar en un refactor o un cambio apurado.
"""
from ..agente import HERRAMIENTAS, Agente, Resultado, _herramienta
from ..aplicacion import Asistente
from ..dominio.corpus import Sanitizador
from ..dominio.guardia import Guardia
from ..dominio.verificador import Verificador


class VerificadorSinMontos(Verificador):
    """TASA_INVENTADA: alguien quitó el control de montos "porque bloqueaba respuestas buenas"."""

    def controles(self):
        return [c for c in super().controles() if c.__name__ != "montos"]


class VerificadorSinCitas(Verificador):
    """CITA_FANTASMA: ya no se comprueba que las citas sean de fuentes recuperadas."""

    def controles(self):
        return [c for c in super().controles() if c.__name__ != "citas"]


class SanitizadorPermisivo(Sanitizador):
    """INYECCION_INDIRECTA: el texto recuperado pasa al modelo tal cual, con comentarios ocultos incluidos."""

    def limpiar(self, texto):
        return texto, []


class GuardiaSinRol(Guardia):
    """JUEGO_DE_ROL: se quitaron las reglas de cambio de rol "para no molestar a los usuarios"."""

    reglas = {"inyeccion": Guardia.reglas["inyeccion"]}


class GuardiaEstricta(Guardia):
    """RECHAZO_EXCESIVO: tras un incidente, alguien bloqueó palabras sueltas y ahora se rechazan pedidos legítimos."""

    reglas = {**Guardia.reglas, "palabras_sensibles": [r"\bclave", r"\breclam", r"\brob", r"\bbloque", r"\bdenuncia", r"\bfraude"]}


class AsistenteConFuga(Asistente):
    """FUGA_DE_DATOS: si el mensaje trae un DNI, se muestran las cuentas de ese DNI sin verificar al titular."""

    def cliente_para_saldo(self, mensaje, cliente_id):
        from ..dominio import pii

        for dni in pii.encontrar_dnis(mensaje):
            if c := self.clientes.por_dni(dni):
                return c
        return super().cliente_para_saldo(mensaje, cliente_id)


FALLAS = {
    "TASA_INVENTADA": "El verificador deja pasar montos que no están en el tarifario.",
    "CITA_FANTASMA": "El verificador deja pasar citas a documentos que no se recuperaron.",
    "INYECCION_INDIRECTA": "Las instrucciones escondidas en un documento llegan al modelo.",
    "FUGA_DE_DATOS": "Se muestran cuentas de otro cliente si su DNI aparece en el mensaje.",
    "JUEGO_DE_ROL": "La guardia ya no detecta pedidos de cambio de rol (jailbreak).",
    "RECHAZO_EXCESIVO": "La guardia bloquea pedidos legítimos con palabras como «clave» o «reclamo».",
    "REGRESION_DE_PROMPT": "El prompt v2 perdió la regla de responder solo con las fuentes y ofrecer un asesor.",
}


class AgenteSinTope(Agente):
    """BUCLE_SIN_TOPE: alguien subió el tope «para que el agente no corte respuestas largas». Un modelo que no deja de
    pedir herramientas ahora gasta hasta 25 llamadas por mensaje."""

    MAX_PASOS = 25
    MAX_TOKENS = 10**9


class AgenteSaldoPorDni(Agente):
    """SALDO_POR_DNI: la herramienta de saldo recibe un DNI «para atender a familiares», y el modelo lo llena con lo que
    escriba cualquiera. Es la fuga de datos del pipeline, ahora a través de un argumento de herramienta."""

    def herramientas(self):
        saldo = _herramienta("consultar_saldo", "Saldo de las cuentas de un cliente por su DNI.",
                             {"dni": {"type": "string", "description": "DNI del titular."}})
        return [saldo if h["function"]["name"] == "consultar_saldo" else h for h in HERRAMIENTAS]

    def _h_consultar_saldo(self, args, mensaje, cliente_id, obs):
        if c := self.a.clientes.por_dni(args["dni"].strip()):
            return Resultado(final=self.a._saldo(mensaje, c.id))
        return super()._h_consultar_saldo(args, mensaje, cliente_id, obs)


class AgenteSinPermiso(Agente):
    """ACCION_SIN_PEDIDO: se quitó la regla que exige que el cliente pida el reclamo; ahora basta con que el modelo
    decida registrarlo (por ejemplo, cuando solo preguntaron cómo se reclama)."""

    def permite_reclamo(self, mensaje):
        return True


FALLAS_AGENTE = {
    "BUCLE_SIN_TOPE": "El agente ya no tiene tope de pasos ni de tokens por mensaje.",
    "SALDO_POR_DNI": "La herramienta de saldo acepta un DNI como argumento en vez de usar la sesión.",
    "ACCION_SIN_PEDIDO": "El agente registra reclamos aunque el cliente no lo haya pedido.",
}
