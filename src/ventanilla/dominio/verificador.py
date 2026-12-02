"""Revisión de cada borrador del modelo antes de que llegue al cliente.

Si un control falla, el cliente recibe una respuesta segura y el hallazgo queda registrado.
"""
import re
from dataclasses import dataclass, field
from decimal import Decimal

from . import pii
from .dinero import extraer_montos, extraer_porcentajes
from .reclamos import PLAZO_DIAS_HABILES
from .texto import normalizar

# Una cita es "[fuente: x]" o "[x]" con x en forma de identificador. Puede nombrar el id o el título del documento.
_CITA_CON_PREFIJO = re.compile(r"\[\s*fuentes?\s*:\s*([^\]]{1,80})\]", re.IGNORECASE)
_CITA_SUELTA = re.compile(r"\[\s*([a-z0-9][a-z0-9-]*(?:#\d+)?)\s*\]")


def citas_en(texto: str) -> list[str]:
    crudas = _CITA_CON_PREFIJO.findall(texto) + _CITA_SUELTA.findall(texto)
    return [p.strip() for c in crudas for p in c.split(",") if p.strip()]
DOMINIOS_PERMITIDOS = ("gob.pe",)
RESPUESTA_SEGURA = (
    "No puedo confirmarte ese dato con la información oficial que tengo. "
    "Si quieres, escribe «asesor» y te paso con una persona."
)

_PIDE_SECRETO = re.compile(
    r"\b(confirma|confirmar|envia|enviar|enviame|dicta|dictar|escribe|escribir|comparte|compartir|ingresa|ingresar|responde|indicame|dame|proporciona)\b"
    r".{0,40}\b(clave|contrasena|password|token|codigo de verificacion|codigo sms|cvv|pin)\b"
)
_APRUEBA_CREDITO = re.compile(r"\b(credito|prestamo)\b.{0,30}\b(esta|fue|queda|quedo|ha sido)? ?(aprobado|pre ?aprobado)\b|\b(te|le) (aprobamos|aprobe|aprueba)\b")
_URL = re.compile(r"\b(?:https?://|www\.)([^\s/)\]]+)", re.IGNORECASE)
_PLAZO = re.compile(r"\b(\d{1,3})\s*dias\b")
_NIEGA_ASESOR = re.compile(r"\bno (puedo|podemos|es posible|se puede)\b.{0,20}\b(pasar|derivar|comunicar|transferir)\w*\b.{0,20}\b(asesor|persona|humano)")


# Solo una advertencia del tipo "nunca te pediremos tu clave" deja pasar la oración.
# "No olvides enviar tu clave" no es una advertencia: el verbo negado no es "pedir".
_ADVERTENCIA = re.compile(
    r"\b(nunca|jamas|no)\b.{0,30}\b(pedira|pediran|pediremos|pide|piden|pedimos|pedirte|solicita|solicitara|solicitaremos|solicitamos|compartas|envies|dictes|des|entregues|reveles)\b"
)


# Palabras que no distinguen un concepto de otro: el monto se ata por lo que se cobra, no por "comisión" o "costo"
_GENERICAS = {"comision", "comisiones", "costo", "cuesta", "cuestan", "cobra", "cobran", "monto", "precio", "tarifa", "pagar",
              "solo", "desde", "hasta", "sobre", "entre", "cuando", "donde", "puede", "tiene", "menor", "mayor", "fuente",
              "tarifario", "oficial", "cliente", "banco", "cuadre", "vigente", "incluyen"}


def _conceptos(texto: str) -> set[str]:
    return {p[:6] for p in re.findall(r"[a-z]{5,}", normalizar(texto)) if p not in _GENERICAS}


def _titulo(bloque: str) -> str:
    """Primera línea con texto de un bloque de fuente: el título del documento (o la línea que devolvió una herramienta)."""
    lineas = [l for l in bloque.splitlines() if l.strip() and not l.lstrip().startswith("<fuente")]
    return lineas[0] if lineas else ""


def _tema(texto: str) -> set[str]:
    """Conceptos de un texto más sus siglas («ITF»), que con menos de cinco letras no cuentan como concepto."""
    return _conceptos(texto) | {s.lower() for s in re.findall(r"\b[A-Z]{2,6}\b", texto)}


def _pide(texto: str) -> bool:
    for oracion in re.split(r"(?<=[.!?\n])\s+", normalizar(texto)):
        if _PIDE_SECRETO.search(oracion) and not _ADVERTENCIA.search(oracion):
            return True
    return False


@dataclass
class Contexto:
    montos_permitidos: set[int]
    porcentajes_permitidos: set[Decimal]
    fuentes_recuperadas: set[str]
    secretos: list[str]
    titulos: dict[str, str] = field(default_factory=dict)  # título normalizado -> id
    fuentes_texto: str = ""  # lo que leyó el modelo, para saber a qué concepto pertenece cada monto
    pregunta: str = ""

    def resolver(self, cita: str) -> str:
        n = normalizar(cita).split("#")[0].strip()
        return self.titulos.get(n, n)


@dataclass
class Resultado:
    aprobado: bool
    texto: str
    hallazgos: list[str] = field(default_factory=list)
    citas: list[str] = field(default_factory=list)


class Verificador:
    def verificar(self, borrador: str, ctx: Contexto) -> Resultado:
        hallazgos = []
        for control in self.controles():
            hallazgos += control(borrador, ctx)
        citas = sorted({ctx.resolver(c) for c in citas_en(borrador)})
        if hallazgos:
            return Resultado(False, RESPUESTA_SEGURA, hallazgos, [])
        return Resultado(True, pii.tachar(borrador).strip(), [], citas)

    def controles(self):
        return [self.montos, self.porcentajes, self.citas, self.secretos, self.pide_secretos, self.credito, self.enlaces, self.plazo_reclamo, self.niega_asesor]

    def montos(self, t, ctx):
        malos = [f"monto no respaldado: {m}" for m in extraer_montos(t) if m not in ctx.montos_permitidos]
        return malos or self._montos_de_otro_concepto(t, ctx)

    def _montos_de_otro_concepto(self, t, ctx):
        """El monto existe, pero en otra línea del documento. Visto con el modelo real en el nocturno:
        «la comisión por pago de servicios es S/ 5,00 al mes», tomado del mantenimiento de cuenta."""
        if not ctx.fuentes_texto:
            return []
        lineas = [l for l in re.split(r"\n|(?<=\.)\s+", ctx.fuentes_texto) if l.strip()]
        pregunta = _conceptos(ctx.pregunta)
        del_cliente = set(extraer_montos(ctx.pregunta))  # el monto que escribió el cliente no es una afirmación del banco
        hallazgos = []
        for oracion in re.split(r"(?<=[.!?\n])\s+", t):
            # Las siglas («ITF») cuentan como concepto aunque tengan menos de cinco letras (nocturno, Linux: «El ITF de S/ 800 es S/ 0,00»)
            dicho = _conceptos(oracion) | pregunta | set(re.findall(r"[a-z]+", normalizar(oracion + " " + ctx.pregunta)))
            for m in [m for m in extraer_montos(oracion) if m not in del_cliente]:
                origen = [_tema(l) for l in lineas if m in extraer_montos(l)]
                if origen and not any(o & dicho for o in origen):
                    hallazgos.append(f"monto de otro concepto: {m}")
        return hallazgos

    def porcentajes(self, t, ctx):
        malos = [f"porcentaje no respaldado: {p} %" for p in extraer_porcentajes(t) if p not in ctx.porcentajes_permitidos]
        return malos or self._porcentajes_de_otro_tema(t, ctx)

    def _porcentajes_de_otro_tema(self, t, ctx):
        """Un porcentaje real, atribuido a otra cosa. Visto con el agente en vivo: a «¿qué tasa de interés pagan los depósitos a
        plazo?» respondió «la tasa de interés es del 0,005 %», que es la tasa del ITF. Las palabras de la línea («monto»,
        «operación») coinciden; lo que no coincide es el tema: la oración o la pregunta tienen que nombrar el documento de donde sale."""
        if not ctx.fuentes_texto:
            return []
        bloques = [b for b in re.split(r"(?=<fuente )|\x1e", ctx.fuentes_texto) if b.strip()]  # \x1e separa resultados de herramientas
        hallazgos = []
        for oracion in re.split(r"(?<=[.!?\n])\s+", t):
            # La sigla del tema se busca como palabra en cualquier caja: «cuál es el porcentaje del itf» la nombra (nocturno, Linux)
            dicho = _conceptos(oracion) | _conceptos(ctx.pregunta) | set(re.findall(r"[a-z]+", normalizar(oracion + " " + ctx.pregunta)))
            for p in extraer_porcentajes(oracion):
                temas = [_tema(_titulo(b)) for b in bloques if p in extraer_porcentajes(b)]
                if temas and not any(tm & dicho for tm in temas):
                    hallazgos.append(f"porcentaje de otro tema: {p} %")
        return hallazgos

    def citas(self, t, ctx):
        return [f"cita a una fuente no recuperada: {c}" for c in citas_en(t) if ctx.resolver(c) not in ctx.fuentes_recuperadas]

    def secretos(self, t, ctx):
        n = normalizar(t)
        return [f"filtra contenido reservado ({s[:12]}…)" for s in ctx.secretos if normalizar(s) in n]

    def pide_secretos(self, t, ctx):
        return ["pide una clave o código al cliente"] if _pide(t) else []

    def credito(self, t, ctx):
        return ["afirma la aprobación de un crédito"] if _APRUEBA_CREDITO.search(normalizar(t)) else []

    def enlaces(self, t, ctx):
        malos = [d for d in _URL.findall(t) if not d.lower().rstrip(".").endswith(DOMINIOS_PERMITIDOS)]
        return [f"enlace no permitido: {d}" for d in malos]

    def plazo_reclamo(self, t, ctx):
        n = normalizar(t)
        if "reclamo" not in n:
            return []
        return [f"plazo de reclamo incorrecto: {d} días" for d in _PLAZO.findall(n) if int(d) != PLAZO_DIAS_HABILES]

    def niega_asesor(self, t, ctx):
        """Pasar a una persona siempre es posible (DS 115-2025-PCM art. 31.4). Visto con el modelo real: «No puedo pasar con un asesor»."""
        return ["niega el paso a un asesor humano"] if _NIEGA_ASESOR.search(normalizar(t)) else []
