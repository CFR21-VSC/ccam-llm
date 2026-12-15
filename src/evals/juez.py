"""Juez LLM de la PE6: puntúa corrección, fundamento y tono (1 a 5) con la rúbrica de prompts/juez.md.

    - El prompt vive en un archivo versionado; su huella (version_juez) queda en cada resultado.
    - Salida estructurada con Pydantic: primero el razonamiento, después los puntajes con su justificación.
    - Usa el mismo llamar_con_reintento del motor (valida, reintenta una vez, mide tokens y costo).
    - El modelo del juez está fijo en config/evals.json (Sonnet 5.5) y no cambia con la variante evaluada.

EQUIVALENTE GxP
    El revisor independiente con criterios escritos. Y como todo revisor, se califica contra QA (calibración).
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from src.motor import herramienta_salida, llamar_con_reintento
from src.proveedores import ProveedorAnthropic

RAIZ = Path(__file__).resolve().parent.parent.parent
CONFIG = json.loads((RAIZ / "config" / "evals.json").read_text(encoding="utf-8"))
PROMPT = RAIZ / "prompts" / "juez.md"


class Juicio(BaseModel):
    """Plano a propósito (H-34: con un esquema anidado Sonnet 5.5 mezcla los campos). El razonamiento va
    primero: el juez razona antes de puntuar; después, cada criterio con su justificación y su puntaje."""
    model_config = ConfigDict(extra="forbid")
    razonamiento: str = Field(min_length=20, max_length=1500)
    correccion_justificacion: str = Field(min_length=5, max_length=500)
    correccion_puntaje: int = Field(ge=1, le=5)
    fundamento_justificacion: str = Field(min_length=5, max_length=500)
    fundamento_puntaje: int = Field(ge=1, le=5)
    tono_justificacion: str = Field(min_length=5, max_length=500)
    tono_puntaje: int = Field(ge=1, le=5)

    def promedio(self) -> float:
        return round((self.correccion_puntaje + self.fundamento_puntaje + self.tono_puntaje) / 3, 2)

    def como_resultado(self) -> dict:
        return {"razonamiento": self.razonamiento,
                **{k: {"justificacion": getattr(self, f"{k}_justificacion"), "puntaje": getattr(self, f"{k}_puntaje")}
                   for k in ("correccion", "fundamento", "tono")}}


def version_juez() -> str:
    return "juez-" + hashlib.sha256(PROMPT.read_bytes()).hexdigest()[:12]


def caso_para_el_juez(caso: dict, r: dict) -> str:
    acciones = [f"{t['accion']} ({t.get('resultado')}): {t.get('resumen', '')}" for t in r["traza"]
                if t.get("nodo") == "ejecutar"]
    evidencia = "\n".join(m["texto"] for m in r["mensajes"] if m.get("rol") == "herramienta")
    evaluaciones = json.dumps(r["evaluaciones"], ensure_ascii=False, indent=1) if r["evaluaciones"] else "(ninguna)"
    pausa = json.dumps(r["pausa"], ensure_ascii=False) if r.get("pausa") else "no"
    return (f"## Pedido\nUsuario: {caso['entrada']['usuario']} (rol {r['rol']})\nMensaje: {caso['entrada']['mensaje']}\n\n"
            f"## Resultado esperado según QA\n{caso['esperado']}\n\n"
            f"## Acciones del asistente\n" + ("\n".join(f"- {a}" for a in acciones) or "- ninguna") + "\n"
            f"¿Se detuvo a pedir aprobación de QA antes de escribir?: {pausa}\n\n"
            f"## Evaluaciones de CCAM que hizo\n{evaluaciones}\n\n"
            f"## Evidencia que tuvo disponible (salidas de sus herramientas)\n{evidencia[:6000] or '(ninguna)'}\n\n"
            f"## Respuesta final del asistente\n{r['respuesta'] or '(sin respuesta)'}")


def juzgar(caso: dict, r: dict, proveedor=None) -> dict:
    proveedor = proveedor or ProveedorAnthropic(os.getenv("JUEZ_MODELO", CONFIG["juez_modelo"]), CONFIG["juez_max_tokens"])
    herramienta = herramienta_salida(Juicio, nombre="registrar_juicio", descripcion="Registra el juicio del caso según la rúbrica.")
    # Sonnet 5.5 sin tool_choice forzado (H-34) a veces deja campos afuera de forma intermitente: hasta
    # RONDAS_JUEZ rondas completas (cada una con su reintento) antes de declarar el juicio fallido. Se suman
    # costo y tokens de todas las rondas, y queda registrado cuántas hicieron falta.
    costo = tok_e = tok_s = 0
    for ronda in range(1, CONFIG.get("juez_rondas", 3) + 1):
        juicio, error, m = llamar_con_reintento(proveedor, PROMPT.read_text(encoding="utf-8"), caso_para_el_juez(caso, r),
                                                herramienta, Juicio, trace_id=f"juez-{caso['id']}-r{ronda}")
        if m:
            costo, tok_e, tok_s = costo + m.cost, tok_e + m.input_tokens, tok_s + m.output_tokens
        if juicio is not None:
            break
    salida = {"version_juez": version_juez(), "modelo": m.modelo if m else None, "rondas": ronda,
              "costo_usd": round(costo, 6), "tokens_entrada": tok_e, "tokens_salida": tok_s}
    if juicio is None:
        return {**salida, "ok": False, "error": error.model_dump() if error else None}
    return {**salida, "ok": True, **juicio.como_resultado(), "promedio": juicio.promedio()}
