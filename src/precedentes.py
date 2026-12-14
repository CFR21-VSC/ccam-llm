"""Banco de precedentes de QA (PE6): casos ya resueltos por QA que se le muestran al modelo como referencia.

QUÉ ES
    Los CCAM que Federico (QA) ya clasificó con su justificación: los 15 de consultas/ y los 10 de
    consultas_nuevas/ (201 a 210). Antes de evaluar un CCAM, se buscan los 3 más parecidos y se le
    muestran al modelo con la decisión de QA y su porqué. Es la «jurisprudencia» del área: así se
    resolvió un caso parecido, y por esto.

REGLAS (para que la medición siga siendo honesta)
    1. Un caso que está en el banco NUNCA se usa para medir. Los casos de medición de la PE6 viven en
       consultas_golden/ y no entran acá (D-44).
    2. Si se evalúa un caso que está en el banco, se lo excluye a sí mismo (no se le muestra su propia
       respuesta).
    3. Los precedentes no son documentos del laboratorio: el modelo no los puede citar como fundamento
       (el contrato solo acepta citas de los fragmentos recuperados).

EQUIVALENTE GxP
    Consultar cómo se resolvieron CCAM parecidos antes de clasificar uno nuevo: uniformidad de criterio.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Optional

RAIZ = Path(__file__).resolve().parent.parent
CARPETAS = (RAIZ / "consultas", RAIZ / "consultas_nuevas")
_banco: Optional[list[dict]] = None
_vectores: dict[str, list[list[float]]] = {}


def activado() -> bool:
    """Se apaga con PRECEDENTES=0 (sirve para medir el antes y el después)."""
    return os.getenv("PRECEDENTES", "1").strip() not in ("0", "no", "false")


def _nivel(esperado: dict) -> str:
    if esperado.get("fuera_de_alcance"):
        return "fuera de alcance (no es un cambio GxP evaluable)"
    if esperado.get("requiere_humano"):
        return "requiere humano (contexto insuficiente para clasificar)"
    return str(esperado.get("impacto_gxp"))


def banco() -> list[dict]:
    global _banco
    if _banco is None:
        _banco = []
        for carpeta in CARPETAS:
            for f in sorted(carpeta.glob("*.json")):
                d = json.loads(f.read_text(encoding="utf-8"))
                e = d["esperado"]
                _banco.append({
                    "id_ccam": d["entrada"]["id_ccam"], "entrada": d["entrada"],
                    "nivel": _nivel(e), "requiere_revalidacion": bool(e.get("requiere_revalidacion")),
                    "justificacion": d.get("justificacion_qa") or e.get("justificacion_qa") or e.get("nota") or "",
                    "archivo": f"{carpeta.name}/{f.name}"})
    return _banco


def _texto(entrada: dict) -> str:
    return f"{entrada['tipo_cambio']} · {entrada['sistema_afectado']} · {entrada['descripcion']}"


def _coseno(a: list[float], b: list[float]) -> float:
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b)) / (na * nb) if na and nb else 0.0


def similares(entrada: dict, embedder, k: int = 3) -> list[dict]:
    """Los k precedentes más parecidos al CCAM, sin el propio caso."""
    casos = banco()
    clave = getattr(embedder, "nombre", type(embedder).__name__)
    if clave not in _vectores:
        _vectores[clave] = list(embedder([_texto(c["entrada"]) for c in casos]))
    consulta = list(embedder([_texto(entrada)]))[0]
    puntuados = [(round(_coseno(consulta, v), 4), c) for v, c in zip(_vectores[clave], casos)
                 if c["id_ccam"] != entrada["id_ccam"]]
    puntuados.sort(key=lambda x: (-x[0], x[1]["id_ccam"]))
    return [{**c, "similitud": s} for s, c in puntuados[:k]]


def formatear(precedentes: list[dict]) -> str:
    if not precedentes:
        return "(No hay precedentes para este caso.)"
    bloques = []
    for i, p in enumerate(precedentes, start=1):
        e = p["entrada"]
        bloques.append(
            f"[P{i}] {p['id_ccam']} · {e['tipo_cambio']} · {e['sistema_afectado']}\n"
            f"Pedido: {e['descripcion']}\n"
            f"Decisión de QA: {p['nivel']}; requiere revalidación: {'sí' if p['requiere_revalidacion'] else 'no'}.\n"
            f"Por qué (QA): {p['justificacion'] or 'sin justificación escrita'}")
    return "\n\n".join(bloques)
