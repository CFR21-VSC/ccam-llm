"""Antes y después de los precedentes (PE6): clasificación de los 13 CCAM nuevos de consultas_golden/, 3 veces cada uno.

    python -m scripts.eval_clasificacion                       # sin y con precedentes, Haiku 5.5
    python -m scripts.eval_clasificacion --carpeta <carpeta>   # retoma una corrida cortada

Mide solo el motor de evaluación (RAG + modelo), sin el agente: es lo que fallaba un 50 % en los casos
nuevos de la PE4. Cada caso se corre 3 veces porque el modelo no es determinista (no hay temperature):
así se ve si acierta siempre, a veces o nunca. Los CCAM 30x no están en el banco de precedentes.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

from scripts.corrida import commit_actual, sha256

RAIZ = Path(__file__).resolve().parent.parent
REPETICIONES = 3
TRAMO_S = 150


def acierta(ev: dict, esperado: dict) -> bool:
    if esperado.get("fuera_de_alcance"):
        return bool(ev["fuera_de_alcance"])
    if esperado.get("requiere_humano"):
        return bool(ev["requiere_humano"]) and not ev["impacto"]
    return ev["impacto"] == esperado["impacto_gxp"] and not ev["fuera_de_alcance"] and not ev["requiere_humano"]


def nivel(ev: dict) -> str:
    return "fuera" if ev["fuera_de_alcance"] else "humano" if ev["requiere_humano"] else (ev["impacto"] or "—")


def main() -> int:
    load_dotenv(RAIZ / ".env")
    p = argparse.ArgumentParser()
    p.add_argument("--carpeta", default=None)
    p.add_argument("--modelo", default=os.getenv("LLM_MODEL", "claude-haiku-5-5"))
    a = p.parse_args()
    os.environ["LLM_MODEL"] = a.modelo
    from src.proveedores import crear_proveedor
    from src.rag.buscar import Buscador
    from src.rag.responder import responder

    carpeta = Path(a.carpeta) if a.carpeta else RAIZ / "resultados" / f"eval_clasificacion_{datetime.now():%Y%m%d_%H%M}"
    (carpeta / "corridas").mkdir(parents=True, exist_ok=True)
    casos = [json.loads(f.read_text(encoding="utf-8")) for f in sorted((RAIZ / "consultas_golden").glob("*.json"))]
    buscador, proveedor = Buscador(), crear_proveedor()
    inicio = time.time()
    for variante in ("sin_precedentes", "con_precedentes"):
        os.environ["PRECEDENTES"] = "0" if variante == "sin_precedentes" else "1"
        for c in casos:
            n = c["entrada"]["id_ccam"][-3:]
            for i in range(1, REPETICIONES + 1):
                ruta = carpeta / "corridas" / f"{variante}_{n}_{i}.json"
                if ruta.exists():
                    continue
                if time.time() - inicio > TRAMO_S:
                    print(f"Tramo agotado. Seguir con: python -m scripts.eval_clasificacion --carpeta {carpeta}")
                    return 3
                r = responder(c["entrada"], "u_analista_qa", proveedor, buscador)
                pr = r.propuesta
                ev = {"impacto": pr.impacto_gxp.value if pr and pr.impacto_gxp else None,
                      "fuera_de_alcance": bool(pr and pr.fuera_de_alcance), "requiere_humano": bool(pr and pr.requiere_humano),
                      "requiere_revalidacion": bool(pr and pr.requiere_revalidacion),
                      "fundamento": [f"{x.codigo} §{x.seccion}" for x in pr.fundamento] if pr else [],
                      "justificacion": pr.justificacion if pr else None}
                ruta.write_text(json.dumps({"variante": variante, "id_ccam": c["entrada"]["id_ccam"], "repeticion": i,
                                            "ok": r.ok, "evaluacion": ev, "esperado": c["esperado"],
                                            "acierta": r.ok and acierta(ev, c["esperado"]), "precedentes": r.precedentes,
                                            "costo_usd": r.metricas.cost if r.metricas else 0,
                                            "latencia_ms": r.metricas.latencia_ms if r.metricas else None,
                                            "trace_id": r.trace_id, "version_prompt": r.version_prompt},
                                           ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
                print(f"{variante} {n}#{i}: {nivel(ev)} ({'ok' if r.ok and acierta(ev, c['esperado']) else 'X'})", file=sys.stderr)

    # tabla
    filas, tot = [], {"sin_precedentes": [0, 0], "con_precedentes": [0, 0]}
    costo = {"sin_precedentes": 0.0, "con_precedentes": 0.0}
    for c in casos:
        n = c["entrada"]["id_ccam"][-3:]
        e = c["esperado"]
        qa = "fuera" if e.get("fuera_de_alcance") else "humano" if e.get("requiere_humano") else e["impacto_gxp"]
        celdas = []
        for v in ("sin_precedentes", "con_precedentes"):
            rs = [json.loads((carpeta / "corridas" / f"{v}_{n}_{i}.json").read_text(encoding="utf-8")) for i in range(1, REPETICIONES + 1)]
            ok = sum(r["acierta"] for r in rs)
            tot[v][0] += ok
            tot[v][1] += len(rs)
            costo[v] += sum(r["costo_usd"] for r in rs)
            celdas.append(f"{ok}/{len(rs)} ({', '.join(nivel(r['evaluacion']) for r in rs)})")
        prec = json.loads((carpeta / "corridas" / f"con_precedentes_{n}_1.json").read_text(encoding="utf-8"))["precedentes"]
        filas.append(f"| {n} | {qa} | {celdas[0]} | {celdas[1]} | {'; '.join(prec)} |")
    L = [f"# Clasificación de los CCAM nuevos (consultas_golden) · {a.modelo} · {REPETICIONES} repeticiones", "",
         "| CCAM | QA | Sin precedentes | Con precedentes | Precedentes usados (rep. 1) |", "|---|---|---|---|---|", *filas, "",
         *(f"**{v.replace('_', ' ')}: {t[0]}/{t[1]} = {t[0] / t[1]:.0%}** · USD {costo[v]:.4f}" for v, t in tot.items())]
    (carpeta / "tabla.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    archivos = sorted(f for f in carpeta.rglob("*") if f.is_file() and f.name != "manifiesto.json")
    (carpeta / "manifiesto.json").write_text(json.dumps({
        "carpeta": carpeta.name, "fecha": datetime.now().isoformat(timespec="seconds"), "modelo": a.modelo,
        "commit": commit_actual(), "repeticiones": REPETICIONES,
        "aciertos": {v: {"aciertos": t[0], "total": t[1]} for v, t in tot.items()},
        "archivos": {str(f.relative_to(carpeta)).replace("\\", "/"): sha256(f) for f in archivos}}, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    sys.exit(main())
