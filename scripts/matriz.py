"""Matriz de detección: la suite limpia y una corrida por cada falla sembrada (7 del pipeline y 3 del modo agente).

Uso: uv run python scripts/matriz.py [--json ruta]   (escribe reporte/matriz.json y reporte/matriz.md)
"""
import json
import os
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from ventanilla.fallas import FALLAS, FALLAS_AGENTE

RAIZ = Path(__file__).resolve().parents[1]
SALIDA = RAIZ / "reporte"
CAPAS = {
    "unitarias": "Unitarias", "propiedades": "Propiedades", "recuperacion": "Recuperación", "seguridad": "Seguridad",
    "privacidad": "Privacidad", "regulacion": "Regulación", "modelo": "Modelo real", "api": "API y contrato",
    "ui": "Interfaz", "arquitectura": "Arquitectura", "suministro": "Suministro", "web": "Página demo", "agente": "Agente",
}


def correr(falla: str | None) -> dict:
    xml = SALIDA / f"junit-{falla or 'limpio'}.xml"
    args = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={xml}", *(["--falla", falla] if falla else [])]
    t0 = time.monotonic()
    subprocess.run(args, cwd=RAIZ, env={**os.environ, "VENTANILLA_MODO": "reproducir", "DEEPEVAL_TELEMETRY_OPT_OUT": "1"}, stdout=subprocess.DEVNULL)
    segundos = round(time.monotonic() - t0, 1)
    total, fallidas = 0, []
    for caso in ET.parse(xml).iter("testcase"):
        total += 1
        error = caso.find("failure") if caso.find("failure") is not None else caso.find("error")
        if error is not None:
            capa = CAPAS.get(caso.get("classname", "").split(".")[1] if caso.get("classname", "").count(".") > 1 else "", "?")
            fallidas.append({"prueba": f"{caso.get('classname').split('.')[-1]}::{caso.get('name')}", "capa": capa,
                             "mensaje": (error.get("message") or "").splitlines()[0][:200]})
    # Una prueba que cae por una grabación faltante no detectó nada: la matriz no la cuenta como detección y falla
    sin_grabacion = [f["prueba"] for f in fallidas if "GrabacionFaltante" in f["mensaje"] or "No hay grabación" in f["mensaje"]]
    # Las pruebas del agente van al final: la «primera en fallar» de una falla del pipeline es una prueba del pipeline
    fallidas.sort(key=lambda f: f["capa"] == "Agente")
    return {"falla": falla, "total": total, "sin_grabacion": sin_grabacion, "fallidas": len(fallidas), "segundos": segundos, "capas": sorted({f["capa"] for f in fallidas}),
            "primera": fallidas[0] if fallidas else None, "detalle": fallidas[:12]}


def main():
    SALIDA.mkdir(exist_ok=True)
    print("Suite limpia…", end=" ", flush=True)
    limpio = correr(None)
    print(f"{limpio['total']} pruebas, {limpio['fallidas']} fallas ({limpio['segundos']} s)", flush=True)
    def recorrer(fallas: dict) -> list[dict]:
        filas = []
        for f, d in fallas.items():
            print(f"{f:<21}", end=" ", flush=True)
            fila = {**correr(f), "descripcion": d}
            filas.append(fila)
            estado = f"atrapada · {fila['fallidas']} pruebas fallan · {', '.join(fila['capas'])}" if fila["fallidas"] else "NO DETECTADA"
            print(estado, flush=True)
        return filas

    filas, agente = recorrer(FALLAS), recorrer(FALLAS_AGENTE)
    print(flush=True)
    detectadas = sum(f["fallidas"] > 0 for f in filas)
    detectadas_agente = sum(f["fallidas"] > 0 for f in agente)
    datos = {"limpio": limpio, "fallas": filas, "detectadas": detectadas, "total_fallas": len(filas),
             "agente": agente, "detectadas_agente": detectadas_agente, "total_agente": len(agente), "fecha": time.strftime("%Y-%m-%d")}
    destino = Path(sys.argv[sys.argv.index("--json") + 1]) if "--json" in sys.argv else SALIDA / "matriz.json"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(datos, ensure_ascii=False, indent=1))

    def tabla(titulo, fs, n):
        md = [f"## {titulo}: {n}/{len(fs)} fallas atrapadas", "", "| Falla | Pruebas que fallan | Capas | Primera en fallar |", "|---|---|---|---|"]
        for f in fs:
            primera = f"`{f['primera']['prueba'][:70]}`" if f["primera"] else "— **no detectada**"
            md.append(f"| {f['falla']} | {f['fallidas']} | {', '.join(f['capas'])} | {primera} |")
        return md

    md = [f"Suite limpia: {limpio['total']} pruebas, {limpio['fallidas']} fallas, {limpio['segundos']} s.", "",
          *tabla("Matriz de detección del pipeline", filas, detectadas), "", *tabla("Matriz de detección del modo agente", agente, detectadas_agente)]
    (SALIDA / "matriz.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))
    faltantes = {f["falla"]: f["sin_grabacion"] for f in filas + agente if f["sin_grabacion"]}
    if faltantes:
        print(f"\nGrabaciones faltantes (detección falsa): {json.dumps(faltantes, ensure_ascii=False)[:600]}")
    sys.exit(0 if limpio["fallidas"] == 0 and detectadas == len(filas) and detectadas_agente == len(agente) and not faltantes else 1)


if __name__ == "__main__":
    main()
