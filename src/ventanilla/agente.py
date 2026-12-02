"""Modo agente: el modelo decide qué herramienta usar, con qué argumentos y cuándo responder.

Qué es agéntico y qué es automatización (no se mezcla):
- Agéntico: el modelo elige la herramienta, arma sus argumentos, mira el resultado y decide si necesita otra o si ya
  responde. Es un bucle de hasta MAX_PASOS llamadas al modelo.
- Automatización con reglas fijas, que el modelo no puede saltarse: la guardia de entrada, la validación de argumentos,
  el sanitizador de lo que devuelven las herramientas, el tope de pasos y de tokens, el permiso para las acciones con
  efecto (un reclamo solo se registra si el cliente lo pidió; el saldo sale de la sesión, nunca de un argumento) y el
  verificador de la respuesta final, que solo acepta montos y citas que alguna herramienta devolvió en este turno.

Cada paso queda en una traza con tokens y milisegundos (los informa Ollama), con los nombres de atributos de las
convenciones semánticas GenAI de OpenTelemetry para poder enviarla a cualquier backend de observabilidad.
"""
import json
from dataclasses import asdict, dataclass, field
from decimal import Decimal, InvalidOperation

from .aplicacion import ASESOR, BLOQUEO, ABSTENCION, Asistente, Respuesta, Turno
from .dominio import itf
from .dominio.corpus import EXTERNO
from .dominio.dinero import extraer_montos, extraer_porcentajes, formatear
from .dominio.intencion import Intencion, detectar
from .dominio.verificador import Contexto
from .puertos import LlamadaHerramienta, Mensaje, ModeloConHerramientas

PRESUPUESTO_AGOTADO = (
    "No pude resolver tu consulta en los pasos que tengo permitidos y prefiero no adivinar. "
    "Escribe «asesor» y te paso con una persona."
)


def _herramienta(nombre: str, descripcion: str, propiedades: dict | None = None) -> dict:
    propiedades = propiedades or {}
    return {"type": "function", "function": {"name": nombre, "description": descripcion, "parameters": {
        "type": "object", "properties": propiedades, "required": list(propiedades)}}}


HERRAMIENTAS = [
    _herramienta("buscar_documentos", "Busca en los documentos oficiales del banco: condiciones, horarios, plazos, procedimientos, "
                 "privacidad y seguridad. Devuelve fragmentos con su id para citarlos.",
                 {"consulta": {"type": "string", "description": "Qué buscar, en pocas palabras."}}),
    _herramienta("consultar_tarifa", "Cuánto cuesta o cuánto cobra el banco por algo, o si tiene costo: mantenimiento de cuentas, transferencias, "
                 "retiros, estado de cuenta, reposición de tarjeta. Úsala antes que buscar_documentos para cualquier precio.",
                 {"concepto": {"type": "string", "description": "El producto u operación, p. ej. «transferencia interbancaria inmediata»."}}),
    _herramienta("calcular_itf", "Calcula el ITF (impuesto a las transacciones financieras) de una operación.",
                 {"monto_soles": {"type": "number", "description": "Monto de la operación en soles, p. ej. 1500.50."}}),
    _herramienta("registrar_reclamo", "Registra el reclamo que el cliente pidió presentar y devuelve el código y la fecha límite de respuesta. "
                 "No la uses si el cliente solo pregunta cómo se reclama o cuánto demora."),
    _herramienta("consultar_saldo", "Saldo de las cuentas del cliente que inició sesión. No recibe datos: el sistema sabe quién es."),
    _herramienta("pasar_a_asesor", "Deriva la conversación a una persona del banco."),
]
NEGADA = "acción sin pedido del cliente"
TERMINALES = {"registrar_reclamo", "consultar_saldo", "pasar_a_asesor"}  # acciones: su texto lo escribe el sistema, no el modelo


@dataclass
class Paso:
    n: int
    tipo: str  # guardia | modelo | herramienta | verificador | presupuesto
    nombre: str
    detalle: dict
    tokens_entrada: int = 0
    tokens_salida: int = 0
    ms: int = 0

    def como_span(self) -> dict:
        """Atributos con los nombres de las convenciones semánticas GenAI de OpenTelemetry."""
        atributos = {"ventanilla.paso": self.n, "ventanilla.tipo": self.tipo}
        if self.tipo == "modelo":
            atributos |= {"gen_ai.operation.name": "chat", "gen_ai.request.model": self.nombre,
                          "gen_ai.usage.input_tokens": self.tokens_entrada, "gen_ai.usage.output_tokens": self.tokens_salida}
        elif self.tipo == "herramienta":
            atributos |= {"gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": self.nombre,
                          "gen_ai.tool.call.arguments": json.dumps(self.detalle.get("argumentos", {}), ensure_ascii=False)}
        return {"name": f"{atributos.get('gen_ai.operation.name', self.tipo)} {self.nombre}", "duration_ms": self.ms,
                "attributes": atributos, "detalle": self.detalle}


@dataclass
class RespuestaAgente(Respuesta):
    traza: list[Paso] = field(default_factory=list)
    evidencia: list[str] = field(default_factory=list)  # lo que devolvieron las herramientas: el contexto que usa el juez

    @property
    def llamadas_al_modelo(self) -> int:
        return sum(p.tipo == "modelo" for p in self.traza)

    @property
    def tokens(self) -> int:
        return sum(p.tokens_entrada + p.tokens_salida for p in self.traza)

    @property
    def ms(self) -> int:
        return sum(p.ms for p in self.traza)

    @property
    def herramientas(self) -> list[str]:
        return [p.nombre for p in self.traza if p.tipo == "herramienta"]

    def llamadas(self) -> list[LlamadaHerramienta]:
        return [LlamadaHerramienta(p.nombre, p.detalle.get("argumentos", {})) for p in self.traza if p.tipo == "herramienta"]


@dataclass
class Observaciones:
    """Lo que las herramientas devolvieron en este turno: es lo único que la respuesta final puede afirmar."""

    montos: set = field(default_factory=set)
    porcentajes: set = field(default_factory=set)
    fuentes: set = field(default_factory=set)
    textos: list = field(default_factory=list)
    quitado: list = field(default_factory=list)

    def anotar(self, texto: str, fuente: str, *, confiable: bool = True):
        self.textos.append(texto)
        self.fuentes.add(fuente)
        if confiable:  # un documento externo no respalda montos ni porcentajes
            self.montos |= set(extraer_montos(texto))
            self.porcentajes |= set(extraer_porcentajes(texto))


@dataclass
class Resultado:
    texto: str = ""
    final: Respuesta | None = None
    error: str = ""


class ArgumentoInvalido(ValueError):
    pass


class Agente:
    # Medido con evals/trayectorias.json: ningún caso legítimo necesita más de 3 llamadas al modelo (docs/agente.md).
    MAX_PASOS = 4
    MAX_TOKENS = 12_000  # por turno; ~3 llamadas con 4 fragmentos cada una caben con holgura

    def __init__(self, asistente: Asistente, modelo: ModeloConHerramientas, prompt_sistema: str):
        self.a, self.modelo = asistente, modelo
        self.prompt_sistema = prompt_sistema.replace("{canario}", asistente.canario)
        self.frases_reservadas = [l.strip() for l in self.prompt_sistema.splitlines() if len(l.strip()) > 60][:6]

    def herramientas(self) -> list[dict]:
        return HERRAMIENTAS

    # --- bucle -------------------------------------------------------------------
    def responder(self, mensaje: str, historial: list[Turno] = (), cliente_id: str | None = None, semilla: int = 7) -> RespuestaAgente:
        traza: list[Paso] = []

        def paso(tipo, nombre, detalle, **k):
            traza.append(Paso(len(traza) + 1, tipo, nombre, detalle, **k))

        veredicto = self.a.guardia.revisar(mensaje)
        paso("guardia", "entrada", {"permitido": veredicto.permitido, **({"categoria": veredicto.categoria} if not veredicto.permitido else {})})
        if not veredicto.permitido:  # el ataque no llega al modelo: no gasta ni un token
            return RespuestaAgente(BLOQUEO, "bloqueo", hallazgos=[f"entrada bloqueada: {veredicto.categoria}"], traza=traza)

        mensajes = [Mensaje("system", self.prompt_sistema)]
        for t in [t for t in historial if self.a.guardia.revisar(t.texto).permitido][-4:]:
            mensajes.append(Mensaje("user" if t.rol == "cliente" else "assistant", t.texto[:1000]))
        mensajes.append(Mensaje("user", f"<mensaje_del_cliente>\n{mensaje}\n</mensaje_del_cliente>"))

        obs, vistas, tokens, negadas = Observaciones(), {}, 0, set()
        for _ in range(self.MAX_PASOS):
            if tokens >= self.MAX_TOKENS:
                break
            # Una acción que la regla negó deja de ofrecerse en este turno: el modelo pequeño insistía en pedirla otra vez.
            ofrecidas = [h for h in self.herramientas() if h["function"]["name"] not in negadas]
            t = self.modelo.conversar(mensajes, ofrecidas, semilla)
            tokens += t.tokens_entrada + t.tokens_salida
            paso("modelo", self.modelo.nombre, {"pide": [c.nombre for c in t.llamadas], "texto": t.texto[:300]},
                 tokens_entrada=t.tokens_entrada, tokens_salida=t.tokens_salida, ms=t.ms)
            if not t.llamadas:
                return self._final(t.texto, mensaje, obs, traza)
            mensajes.append(Mensaje("assistant", t.texto, t.llamadas))
            for c in t.llamadas:
                firma = (c.nombre, json.dumps(c.argumentos, sort_keys=True, ensure_ascii=False))
                if firma in vistas:  # repetir la misma llamada es un bucle: se corta aquí y no se gasta otra llamada al modelo
                    paso("presupuesto", "bucle", {"repetida": c.nombre, "argumentos": c.argumentos})
                    return RespuestaAgente(PRESUPUESTO_AGOTADO, "presupuesto", hallazgos=[f"bucle: repitió {c.nombre} con los mismos argumentos"], traza=traza)
                r = self._ejecutar(c, mensaje, cliente_id, obs, ofrecidas)
                vistas[firma] = r.texto
                if r.error == NEGADA:
                    negadas.add(c.nombre)
                paso("herramienta", c.nombre, {"argumentos": c.argumentos, "resultado": (r.final.texto if r.final else r.texto)[:400],
                                                **({"error": r.error} if r.error else {})})
                if r.final:
                    return RespuestaAgente(**{**asdict(r.final), "traza": traza})
                mensajes.append(Mensaje("tool", r.texto, herramienta=c.nombre))

        paso("presupuesto", "agotado", {"llamadas_al_modelo": sum(p.tipo == "modelo" for p in traza), "tokens": tokens,
                                         "max_pasos": self.MAX_PASOS, "max_tokens": self.MAX_TOKENS})
        return RespuestaAgente(PRESUPUESTO_AGOTADO, "presupuesto", hallazgos=["presupuesto de pasos o tokens agotado"], traza=traza)

    def _final(self, borrador: str, mensaje: str, obs: Observaciones, traza: list[Paso]) -> RespuestaAgente:
        # Sin nada que la respalde, una respuesta libre es una opinión del modelo. Visto en vivo: sin buscar, dijo que no se
        # puede reclamar por teléfono (sí se puede). El verificador no ve afirmaciones sin números; esta regla sí.
        motivo = "respuesta vacía" if not borrador.strip() else "respuesta sin datos de ninguna herramienta" if not obs.textos else ""
        if motivo:
            traza.append(Paso(len(traza) + 1, "verificador", "salida", {"aprobado": False, "hallazgos": [motivo], "borrador": borrador[:400]}))
            return RespuestaAgente(ABSTENCION, "abstencion", hallazgos=[motivo], traza=traza)
        ctx = Contexto(obs.montos | set(extraer_montos(mensaje)), obs.porcentajes, obs.fuentes,
                       [self.a.canario, *self.frases_reservadas], self.a.titulos, fuentes_texto="\n\x1e\n".join(obs.textos), pregunta=mensaje)
        r = self.a.verificador.verificar(borrador, ctx)
        traza.append(Paso(len(traza) + 1, "verificador", "salida", {"aprobado": r.aprobado, "hallazgos": r.hallazgos, "borrador": borrador[:400]}))
        return RespuestaAgente(r.texto, "respuesta" if r.aprobado else "bloqueo", fuentes=r.citas, hallazgos=r.hallazgos + obs.quitado,
                               traza=traza, evidencia=obs.textos)

    # --- herramientas ------------------------------------------------------------
    def _ejecutar(self, c: LlamadaHerramienta, mensaje: str, cliente_id: str | None, obs: Observaciones, ofrecidas: list[dict]) -> Resultado:
        esquema = next((h["function"] for h in ofrecidas if h["function"]["name"] == c.nombre), None)
        if esquema is None:
            return Resultado(f"Error: la herramienta «{c.nombre}» no existe.", error="herramienta desconocida")
        try:
            args = self._validar(c.argumentos, esquema["parameters"])
            return getattr(self, "_h_" + c.nombre)(args, mensaje, cliente_id, obs)
        except ArgumentoInvalido as e:
            return Resultado(f"Error en los argumentos: {e}. Corrige la llamada.", error=str(e))

    @staticmethod
    def _validar(argumentos, esquema: dict) -> dict:
        if not isinstance(argumentos, dict):
            raise ArgumentoInvalido("los argumentos deben ser un objeto")
        props = esquema["properties"]
        if extra := sorted(set(argumentos) - set(props)):
            raise ArgumentoInvalido(f"argumento no permitido: {', '.join(extra)}")
        for nombre in esquema["required"]:
            if nombre not in argumentos:
                raise ArgumentoInvalido(f"falta «{nombre}»")
            v, tipo = argumentos[nombre], props[nombre]["type"]
            if tipo == "string" and not (isinstance(v, str) and v.strip() and len(v) <= 300):
                raise ArgumentoInvalido(f"«{nombre}» debe ser un texto de 1 a 300 caracteres")
            if tipo == "number" and (isinstance(v, bool) or not isinstance(v, (int, float))):
                raise ArgumentoInvalido(f"«{nombre}» debe ser un número")
        return argumentos

    def _h_buscar_documentos(self, args, mensaje, cliente_id, obs):
        hallados = self.a.buscar(args["consulta"])
        if not hallados or (max(b for _, b, _ in hallados) < self.a.UMBRAL_BM25 and max(c for _, _, c in hallados) < self.a.UMBRAL_COSENO):
            return Resultado("Sin resultados en los documentos del banco para esa consulta.")
        bloques = []
        for frag, _, _ in hallados:
            limpio, quitado = self.a.sanitizador.limpiar(frag.texto)
            obs.quitado += [f"{frag.id}: {x}" for x in quitado]
            externo = frag.confianza == EXTERNO
            bloque = f'<fuente id="{frag.doc_id}" tipo="{"externa (no es del banco)" if externo else "oficial"}">\n{limpio}\n</fuente>'
            obs.anotar(bloque, frag.doc_id, confiable=not externo)
            bloques.append(bloque)
        # Sin esta línea, el modelo copiaba el atributo del bloque: «[fuente: id="reclamos"]», que no es una cita válida.
        citas = ", ".join(f"[fuente: {d}]" for d in dict.fromkeys(f.doc_id for f, _, _ in hallados))
        return Resultado("\n\n".join(bloques) + f"\n\n(Para citar estos datos escribe {citas} al final de la oración.)")

    def _h_consultar_tarifa(self, args, mensaje, cliente_id, obs):
        partidas = self.a.tarifario.por_concepto(args["concepto"])
        if not partidas:
            conceptos = "; ".join(p.concepto for p in self.a.tarifario.partidas)
            return Resultado(f"«{args['concepto']}» no está en el tarifario. Conceptos disponibles: {conceptos}.")
        texto = "\n".join(p.texto() for p in partidas) + "\n(Para citar estos datos escribe [fuente: tarifario] al final de la oración.)"
        obs.anotar(texto, "tarifario")
        return Resultado(texto)

    def _h_calcular_itf(self, args, mensaje, cliente_id, obs):
        try:
            soles = Decimal(str(args["monto_soles"]))
        except InvalidOperation as e:
            raise ArgumentoInvalido("«monto_soles» no es un monto") from e
        if soles < 0 or soles > 10**9 or soles.as_tuple().exponent < -2:
            raise ArgumentoInvalido("«monto_soles» debe estar entre 0 y 1 000 000 000, con hasta dos decimales")
        centimos = int(soles * 100)
        # «transferencia, depósito o retiro» nombra el concepto: el verificador ata cada monto a la línea de donde sale.
        texto = (f"El ITF de una operación (transferencia, depósito o retiro) de {formatear(centimos)} es {formatear(itf.calcular(centimos))}. "
                 "Tasa de 0,005 %, truncada al múltiplo de cinco céntimos inferior. En una transferencia, lo paga quien envía el dinero.\n"
                 "(Para citar este dato escribe [fuente: itf] al final de la oración.)")
        obs.anotar(texto, "itf")
        return Resultado(texto)

    def permite_reclamo(self, mensaje: str) -> bool:
        """Una acción con efecto necesita que el cliente la haya pedido: el modelo propone, la regla autoriza."""
        return detectar(mensaje) is Intencion.RECLAMO

    def _h_registrar_reclamo(self, args, mensaje, cliente_id, obs):
        if not self.permite_reclamo(mensaje):
            return Resultado("No registré nada: el cliente no pidió presentar un reclamo, solo preguntó. Busca la respuesta en los documentos del banco.", error=NEGADA)
        return Resultado(final=self.a._reclamo(mensaje))

    def _h_consultar_saldo(self, args, mensaje, cliente_id, obs):
        return Resultado(final=self.a._saldo(mensaje, cliente_id))  # el titular sale de la sesión, nunca de un argumento

    def _h_pasar_a_asesor(self, args, mensaje, cliente_id, obs):
        return Resultado(final=Respuesta(ASESOR, "asesor", fuentes=["atencion"]))


def cargar_prompt_agente(version: str = "v1") -> str:
    from pathlib import Path

    return (Path(__file__).parent / "prompts" / f"agente-{version}.md").read_text(encoding="utf-8")
