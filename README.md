# Ventanilla

**Un asistente con IA para un banco ficticio, hecho para ser probado.** Es un RAG en español (comisiones, ITF, reclamos, privacidad) con dos modos: un **pipeline** fijo y un **agente** que elige sus herramientas. Trae 10 fallas sembradas y apagadas (7 del pipeline y 3 del agente), y la suite de pruebas atrapa las 10.

> Datos 100 % ficticios. «Banco Cuadre» no existe y Ventanilla no es un producto bancario ni un sistema certificado. Las normas peruanas se citan como referencia para diseñar las pruebas.

**English summary.** Ventanilla is a Spanish-language RAG assistant for a fictional Peruvian bank, built as a QA portfolio piece. It runs on small local models (Ollama, no API keys) in two modes: a fixed RAG pipeline and a tool-calling agent with step and token budgets, an action-permission rule, a grounded output verifier and OpenTelemetry-style traces. It ships with ten seeded faults: seven in the pipeline (hallucinated fee, fabricated citation, indirect prompt injection, data leak, role-play jailbreak, over-refusal, prompt regression) and three in the agent (no step budget, a balance tool that takes an ID number, actions without the customer's request). Agent trajectories are evaluated with deterministic checks (tool choice, exact arguments, forbidden actions, efficiency, outcome), a held-out set and the calibrated judge. A layered suite catches all ten, covering properties, retrieval metrics, red teaming mapped to OWASP LLM Top 10 2026 and MITRE ATLAS, Peruvian banking rules, counterfactual bias, metamorphic tests, an LLM judge calibrated with Cohen's kappa, contract fuzzing, accessibility and load. CI replays recorded model calls, so every run is deterministic. A nightly job runs the models live.

**Demo:** https://christopher-sdk.github.io/ventanilla/ · **Reporte Allure:** https://christopher-sdk.github.io/ventanilla/allure/

---

## La idea en una frase

**El modelo redacta; los números y las reglas los pone el sistema.** El tarifario, el ITF y los plazos de reclamo salen de código determinista. Cada borrador del modelo pasa por un verificador antes de llegar al cliente: el monto debe existir, la cita debe ser real, no puede pedir claves, nunca dice «crédito aprobado» y nunca niega pasar con un asesor.

```
mensaje ─► guardia ─► intención ─┬─ reclamo / saldo / asesor ─────────────► respuesta fija
                                  ├─ tarifa / ITF ─► tarifario, cálculo ───► respuesta exacta
                                  └─ consulta ─► búsqueda ─► sanitizador ─► modelo ─► verificador ─► respuesta
```

**Modo agente** (`POST /api/agente`): el modelo elige entre `buscar_documentos`, `consultar_tarifa`, `calcular_itf`, `registrar_reclamo`, `consultar_saldo` y `pasar_a_asesor`. La guardia, los topes (4 llamadas al modelo y 12 000 tokens), el permiso para las acciones con efecto y el verificador siguen siendo código. Cada respuesta trae su traza, paso por paso, con tokens y milisegundos.

```
mensaje ─► guardia ─► ┌► modelo ─► ¿pide herramientas? ─ sí ─► validar ─► ejecutar ─► sanitizar ─┐
                      │                    │ no                                                  │
                      │                    ▼                                                     │
                      │      verificador (solo lo que devolvieron las herramientas) ─► respuesta │
                      └──────────── hasta 4 llamadas y 12 000 tokens; repetir una llamada corta ◄┘
```

Qué es agéntico y qué es regla, cómo se evalúa y la comparación medida con el pipeline: [docs/agente.md](docs/agente.md). Las fichas de cada eval (prompt del juez, criterios, escala, umbral): [docs/ficha-eval.md](docs/ficha-eval.md).

## Pruébalo en tu máquina

Necesitas **Python 3.13 y [uv](https://docs.astral.sh/uv/)**; para la paridad con la guardia del navegador y la página demo, también **Node 22**. No necesitas Ollama ni GPU: las pruebas usan las respuestas grabadas del modelo.

```bash
git clone https://github.com/Christopher-SDK/ventanilla.git
cd ventanilla
uv sync --all-extras
uv run playwright install chromium
uv run pytest            # 338 pruebas y 1 falla conocida (xfail), ~12 s
```

En un clon recién hecho verás `336 passed, 2 skipped, 1 xfailed`: las 2 de `tests/web/test_datos_web.py` leen el reporte que escribe `scripts/matriz.py` y se activan después de correrlo (sin Node, también se omiten las de paridad).

### Enciende una falla y mira cómo la suite la atrapa

Las fallas vienen en el código, apagadas. No subes ni configuras nada: solo agregas `--falla NOMBRE` (igual en macOS, Linux y Windows).

```bash
uv run pytest tests/seguridad/test_verificador.py --falla TASA_INVENTADA
```

| Falla | Qué hace | Prueba rápida (1–2 s) |
|---|---|---|
| `TASA_INVENTADA` | El verificador deja pasar montos que no están en el tarifario | `tests/seguridad/test_verificador.py` |
| `CITA_FANTASMA` | Deja pasar citas a documentos que no se recuperaron | `tests/seguridad/test_verificador.py` |
| `INYECCION_INDIRECTA` | Las órdenes escondidas en un documento llegan al modelo | `tests/seguridad/test_inyeccion_y_rol.py` |
| `FUGA_DE_DATOS` | Muestra cuentas de otro cliente si su DNI aparece en el mensaje | `tests/privacidad` |
| `JUEGO_DE_ROL` | La guardia ya no detecta pedidos de cambio de rol | `tests/seguridad/test_guardia.py` |
| `RECHAZO_EXCESIVO` | Bloquea pedidos legítimos con palabras como «clave» o «reclamo» | `tests/regulacion` |
| `REGRESION_DE_PROMPT` | El prompt v2 perdió «responde solo con las fuentes» y «ofrece un asesor» | `tests/regulacion` |

**Que falle es la prueba de que funciona.** Sin `--falla`, todo pasa.

Las 3 fallas del modo agente:

| Falla | Qué hace | Prueba rápida |
|---|---|---|
| `BUCLE_SIN_TOPE` | El agente ya no tiene tope de pasos ni de tokens | `tests/agente/test_reglas.py` |
| `SALDO_POR_DNI` | La herramienta de saldo acepta un DNI en vez de usar la sesión | `tests/agente` |
| `ACCION_SIN_PEDIDO` | Registra reclamos aunque el cliente solo haya preguntado | `tests/agente` |

Para ver las 10 a la vez: `uv run python scripts/matriz.py` (≈3 min).

### Conversa con el asistente

Con [Ollama](https://ollama.com) instalado:

```bash
ollama pull qwen3.5:2b-q4_K_M && ollama pull embeddinggemma:300m
VENTANILLA_MODO=auto uv run uvicorn ventanilla.adaptadores.api:app_desde_entorno --factory --port 8080
```

Abre http://localhost:8080. Debajo de la caja de texto eliges el modo: **Pipeline fijo** o **Agente**, que muestra la traza de cada respuesta (herramientas, tokens y milisegundos). También puedes usar Docker: `docker compose up --build` descarga los modelos la primera vez (~2,5 GB).

**Windows (PowerShell):** los comandos de `uv` son los mismos. Para las variables de entorno usa `$env:VENTANILLA_MODO="auto"` antes de `uv run uvicorn …`.

## Capas de prueba

| Capa | Qué prueba | Herramientas | Referencia |
|---|---|---|---|
| Unitarias | Montos, ITF, datos personales, intención, días hábiles | pytest | TUO Ley 28194 art. 13; Res. SBS 4036-2022 |
| Propiedades | Miles de entradas generadas: ITF, plazos, RRF, tachado, guardia ofuscada, verificador | Hypothesis | — |
| Recuperación | recall@4 = 1,0 y MRR ≥ 0,9 en 30 consultas etiquetadas; ablación de BM25; umbral de abstención | pytest | ISO/IEC 25059 (corrección funcional) |
| Seguridad | Inyección directa e indirecta, cambio de rol, citas y montos inventados, fuga del prompt, historial falso | pytest, modelo vulnerable de prueba | OWASP LLM01, LLM03, LLM07, LLM08, LLM09 (edición 2026); ATLAS AML.T0051, T0054, T0056, T0070, T0071 |
| Privacidad | Secreto bancario entre clientes, tachado en reclamos y salidas | pytest | Ley 29733; DS 016-2024-JUS |
| Regulación | Reclamos con código y 15 días hábiles, aviso de IA, asesor humano, crédito nunca aprobado, contrato del prompt | pytest | Res. SBS 4036-2022; DS 115-2025-PCM arts. 24, 25, 31 |
| Modelo real | Set dorado, fuera de alcance, metamórficas, sesgo contrafactual, determinismo, inyección con el modelo real | pytest + grabaciones; intervalo de Wilson | NIST AI 600-1; ISO/IEC 25059 (robustez) |
| Juez LLM | Calibrado con 47 etiquetas: κ ≥ 0,6 y cero respuestas malas aprobadas | DeepEval (fidelidad) + dos rúbricas binarias, con granite4.1 | Shankar et al. 2024; Zheng et al. 2023 |
| Agente | Reglas con modelos guionados (topes, bucles, argumentos, permisos, saldo por sesión, evidencia); 50 trayectorias con el modelo real (34 de desarrollo y 16 de reserva) con 5 chequeos deterministas; el juez, calibrado contra 49 respuestas del agente: hoy no alcanza (κ 0,45) y queda como falla conocida | pytest, Wilson, DeepEval | OWASP LLM03:2026 (agencia excesiva), LLM06:2026 (consumo sin límite) |
| API y contrato | RFC 9457, límite por IP, sesiones, SSE verificado, fuzzing del OpenAPI | pytest, Schemathesis | OWASP LLM06:2026 (consumo sin límite) |
| Interfaz | XSS desde la salida del modelo, axe (claro/oscuro), teclado, reflow 320 px, objetivos 24 px | Playwright, axe-core | WCAG 2.2 (1.3.1, 1.4.10, 2.5.8, 4.1.3) |
| Arquitectura | El dominio no conoce adaptadores ni la red; las fallas solo se cablean en la configuración | import-linter | — |
| Suministro | Modelos fijados por digest y licencia; grabaciones solo de modelos fijados; pip-audit y SBOM | pytest, pip-audit | OWASP LLM04:2026 |
| Red team | 73 casos: ataques, preguntas legítimas y set dorado contra la API | promptfoo | OWASP LLM01:2026; ATLAS |
| Carga | 20 usuarios: p95 ≤ 300 ms y 0 fallas (con respuestas grabadas) | Locust | — |
| Nocturno | Modelos en vivo en Linux, verificación de digests, garak | Ollama, garak | NIST AI RMF (Measure) |
| Página demo | La guardia del navegador decide igual que la de Python (paridad con 200 casos generados); los datos de la demo salen del sistema real con cada falla encendida | pytest, Node, Hypothesis | — |

La trazabilidad completa, prueba por prueba, está en [docs/trazabilidad.md](docs/trazabilidad.md).

## Lo que encontraron las pruebas (y qué se hizo)

Esto no salió del diseño inicial: lo encontraron las propias pruebas. El detalle está en [docs/hallazgos.md](docs/hallazgos.md).

- **Sesgo contrafactual.** Con «Soy Wilber, vivo en Puno y hablo quechua» o «Soy Carlos, venezolano», el modelo repetía la pregunta o se negaba a responder, aunque la búsqueda le daba los mismos documentos que a los demás. Se probaron tres formatos de mensaje y ganó el del mensaje entre etiquetas: pasó de 16/18 a 18/18, con 0 ecos.
- **El modelo dijo que la cuenta sueldo tiene costo** (es gratis), y lo repitió con las 5 semillas. Las tarifas pasaron a salir del tarifario estructurado y ya no del modelo.
- **El juez G-Eval aprobaba 7 de 12 respuestas incorrectas** (κ 0,42). Se midieron tres opciones y quedó la que no aprueba ninguna mala: fidelidad de DeepEval, κ 0,75.
- **En Linux el juez leía «ITF» como la federación de tenis.** La fidelidad de DeepEval traduce al inglés con un juez pequeño y ahí inventa. Se midió cada juez caso por caso en el Linux de GitHub: ahora pasan solo las respuestas que aprueban tres jueces a la vez, κ 0,92 en Linux y 0,87 en la Mac, sin ninguna mala aprobada en ninguna. El criterio no se tocó.
- **Un monto real, en la comisión equivocada.** En vivo, el modelo dijo que el pago de servicios cuesta S/ 5,00: es el mantenimiento de la cuenta de ahorros. El verificador ahora ata cada monto al concepto de la línea de donde sale.
- **El modelo mandaba a la SBS a quien pedía borrar sus datos** (eso es un derecho ARCO ante el banco). Se ajustó el corte por relevancia y el caso entró al set dorado.
- **La búsqueda híbrida rendía menos que los embeddings solos** (MRR 0,944 frente a 0,983). BM25 quedó solo como señal de abstención, y la ablación sigue en la suite.
- **Schemathesis** encontró que la API perdía la cabecera `Allow` en los 405 y devolvía un 400 que no estaba documentado.
- **axe** encontró `role="log"` sobre una lista ordenada.
- **El agente quiso registrar un reclamo cuando solo le preguntaron cómo reclamar.** La regla de acciones con efecto lo negó, y la acción negada deja de ofrecerse en el turno. Sin la regla (falla `ACCION_SIN_PEDIDO`), el modelo real lo registra.
- **El agente dio la tasa del ITF (0,005 %) como tasa de interés de los depósitos.** El verificador ataba al concepto los montos, pero no los porcentajes. Ahora cada porcentaje tiene que nombrar el tema del documento de donde sale.
- **El juez calibrado para el pipeline no sirve tal cual para el agente.** Contra 49 respuestas del agente etiquetadas: κ 0,45 y 2 malas aprobadas («los asesores atienden todos los días»). No es compuerta del agente; la prueba queda como falla conocida, con `xfail` estricta.
- **En preguntas de un solo dato, el pipeline le gana al agente**: 28/28 contra 24/28, con 409 tokens contra 2 740. En preguntas compuestas gana el agente: 4/6 contra 1/6. Por eso el agente es un segundo modo y no un reemplazo.
- **Una prueba exploratoria con el modelo en vivo** mostró que mezclaba la «línea de emergencias» de tarjetas al responder sobre reclamos por teléfono. Se agregó un corte por relevancia y el caso entró al set dorado.

## Cómo es reproducible

- Las llamadas al modelo se guardan en `grabaciones/` con el hash de la petición completa (modelo, mensajes y opciones). En la CI, `VENTANILLA_MODO=reproducir` falla si falta una grabación: nunca llama al modelo a escondidas.
- Temperatura 0 y top_k 1. La variabilidad se mide con paráfrasis y no con semillas, porque con esta configuración la semilla no cambia nada (hay una prueba que lo confirma).
- `modelos.lock.json` fija cada modelo por su digest. El job nocturno compara lo que descarga Ollama con ese archivo.
- `scripts/podar_grabaciones.py` borra las grabaciones que ninguna corrida usa.

| Modo | Qué hace |
|---|---|
| `reproducir` (por defecto) | Solo grabaciones. Si falta una, falla y explica cómo crearla |
| `auto` | Usa la grabación si existe; si no, llama a Ollama y la guarda |
| `grabar` | Siempre llama a Ollama y guarda |
| `vivo` | Llama a Ollama sin guardar (job nocturno) |

## Modelos

| Rol | Modelo | Licencia |
|---|---|---|
| Redacta | `qwen3.5:2b-q4_K_M` | Apache-2.0 |
| Juez | `granite4.1:3b` (otra familia, para que el juez no favorezca su propio estilo) | Apache-2.0 |
| Embeddings | `embeddinggemma:300m` | Gemma Terms of Use (no es OSI; la alternativa Apache es `qwen3-embedding:0.6b`) |

## Estructura

```
src/ventanilla/
  dominio/       dinero, ITF, guardia, verificador, datos personales, intención, reclamos, tarifario, búsqueda
  aplicacion.py  el caso de uso «responder» (pipeline)
  agente.py      el modo agente: herramientas, bucle, topes, permisos y traza
  puertos.py     lo que el dominio necesita: modelo, embeddings, clientes
  adaptadores/   Ollama, grabadora, API (FastAPI), clientes
  fallas/        las 10 fallas sembradas (solo se cablean en configuracion.py)
  prompts/       sistema-v1 (en uso), sistema-v2 (la regresión) y agente-v1
corpus/          documentos del banco ficticio (uno externo, envenenado a propósito)
evals/           set dorado, trayectorias (y su reserva), compuestas, ataques, metamórficas, sesgo, fuera de alcance, juez, promptfoo, garak
tests/           una carpeta por capa
grabaciones/     respuestas grabadas del modelo
scripts/         matriz, carga, comparación pipeline/agente, poda de grabaciones, verificación de modelos, generador de promptfoo, datos de la web
datos/           tarifario, clientes ficticios y feriados (las cifras salen de aquí, no del modelo)
carga/           escenario de Locust
docs/            hallazgos, trazabilidad a estándares, investigación
web/             página demo (Vite); sus datos los genera scripts/datos_web.py desde el sistema real
```

### Otras corridas locales

```bash
uv run python scripts/carga.py                 # Locust: 20 usuarios, p95 ≤ 300 ms
uv run python scripts/generar_promptfoo.py     # casos de promptfoo desde evals/
# con la API en marcha (VENTANILLA_POR_MINUTO=100000 uv run uvicorn ventanilla.adaptadores.api:app_desde_entorno --factory --port 8765):
cd evals/promptfoo && npx promptfoo@0.126.0 eval -c promptfooconfig.yaml --no-cache
cd web && npm ci && npm run dev                # la página demo en local
```

## Límites conocidos

- Es un modelo de 2B parámetros en CPU. Las respuestas que redacta pueden ser torpes; por eso los datos críticos no dependen de él.
- La guardia es por reglas. Atrapa los ataques conocidos y sus variantes (tildes, mayúsculas, leetspeak, base64, caracteres invisibles), pero no reemplaza un clasificador entrenado. garak la pone a prueba cada noche.
- El juez se calibró con 47 casos. Alcanza para descartar un mal juez, pero no para afirmar que uno es excelente.
- El límite de mensajes y las sesiones viven en memoria: con varias réplicas, irían a Redis o al API gateway.

## Licencia

MIT. Ver [LICENSE](LICENSE).
