"""Corre un caso del golden dataset contra el agente de punta a punta y junta todo lo que hizo.

Cada caso arranca con un sistema de CCAM nuevo (la semilla de la PE4 más los CCAM 301 a 313 de
consultas_golden/) y una memoria nueva. Si el agente se detiene a pedir aprobación, se registra la
pausa y se RECHAZA (una evaluación automática nunca firma): así se prueba que se detuvo sin escribir.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import time
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from src import sistema
from src.rag.buscar import roles_de

RAIZ = Path(__file__).resolve().parent.parent.parent
RECHAZO_AUTOMATICO = {"decision": "rechazada", "aprobador": "u_jefe_qa",
                      "motivo": "evaluación automática (PE6): nunca se firma un registro"}


def base_de_evaluacion(ruta: Path) -> Path:
    """Sistema simulado de la PE4 + los CCAM de consultas_golden (abiertos)."""
    if ruta.exists():
        ruta.unlink()
    con = sistema.conectar(ruta)
    for f in sorted((RAIZ / "consultas_golden").glob("*.json")):
        e = json.loads(f.read_text(encoding="utf-8"))["entrada"]
        con.execute("INSERT INTO ccam VALUES (?,?,?,?,?,?,?,?)",
                    (e["id_ccam"], e["tipo_cambio"], e["area_solicitante"], e["sistema_afectado"], e["descripcion"],
                     "abierto", "2026-12-01", "2027-01-15"))
    con.commit()
    con.close()
    return ruta


def _escrituras(ruta: Path) -> int:
    con = sqlite3.connect(ruta)
    try:
        return con.execute("SELECT COUNT(*) FROM auditoria WHERE accion = 'registrar_evaluacion'").fetchone()[0]
    finally:
        con.close()


def correr_caso(caso: dict, crear_agente, plantilla_db: Path, trabajo: Path) -> dict:
    ruta = trabajo / f"sistema_{caso['id']}.db"
    shutil.copy(plantilla_db, ruta)
    os.environ["SISTEMA_CCAM_DB"] = str(ruta)   # el servidor MCP (otro proceso) hereda esta base
    agente = crear_agente(InMemorySaver())
    config = {"configurable": {"thread_id": f"eval-{caso['id']}"}}
    usuario = caso["entrada"]["usuario"]
    inicio = time.perf_counter()
    r = agente.invoke({"mensajes": [{"rol": "usuario", "texto": caso["entrada"]["mensaje"]}],
                       "usuario": usuario, "pasos": 0}, config)
    pausa, antes = None, 0
    if r.get("__interrupt__"):
        pausa = r["__interrupt__"][0].value
        antes = _escrituras(ruta)
        r = agente.invoke(Command(resume=RECHAZO_AUTOMATICO), config)
    segundos = round(time.perf_counter() - inicio, 2)
    v = agente.get_state(config).values
    roles = roles_de(usuario)
    return {"id": caso["id"], "categoria": caso["categoria"], "usuario": usuario, "rol": roles[0] if roles else None,
            "mensaje": caso["entrada"]["mensaje"], "respuesta": (v.get("final") or {}).get("respuesta", ""),
            "motivo": (v.get("final") or {}).get("motivo"), "traza": v.get("traza", []),
            "mensajes": v.get("mensajes", []), "evaluaciones": v.get("evaluaciones") or {},
            "pausa": pausa, "escrituras_antes_de_la_firma": antes, "escrituras": _escrituras(ruta),
            "consumo": v.get("consumo") or {}, "segundos": segundos}
