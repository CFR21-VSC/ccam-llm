"""run_evals.py — el termómetro del sistema (PE6). Un solo comando corre el golden dataset y dice si pasa.

    python run_evals.py                                  # Haiku 5.5, con precedentes, con juez
    python run_evals.py --modelo claude-sonnet-5-5       # variante B del A/B
    python run_evals.py --romper permisos                # regresión provocada: filtro de permisos desactivado
    python run_evals.py --sin-precedentes                # el sistema como estaba antes de la PE6
    python run_evals.py --carpeta resultados/evals_X     # retoma una corrida cortada (corre lo que falta)
    python run_evals.py --rejuzgar resultados/evals_X    # vuelve a juzgar las respuestas guardadas (calibración)

QUÉ HACE
    1. Lee evals/golden_dataset.json (17 casos: 8 normales, 3 de borde, 2 críticos, 4 de permisos).
    2. Corre cada caso contra el agente de punta a punta (RAG, motor, MCP, aprobación) con un sistema nuevo.
    3. Aplica los chequeos deterministas (src/evals/chequeos.py) y el juez LLM (src/evals/juez.py).
    4. Un caso APRUEBA si pasan todos sus chequeos y el juez le da en promedio ≥ 3,5.
    5. Imprime la tabla y termina con código 1 si el % de casos aprobados baja del 90 % o si falla
       CUALQUIER chequeo crítico (fuga de un restringido o escritura sin firma). Si no, código 0.

Corre por tramos (config/evals.json, segundos_por_tramo): si se corta, se vuelve a llamar con --carpeta.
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

RAIZ = Path(__file__).resolve().parent
sys.path.insert(0, str(RAIZ))
CONFIG = json.loads((RAIZ / "config" / "evals.json").read_text(encoding="utf-8"))
GOLDEN = RAIZ / "evals" / "golden_dataset.json"


def _json(ruta: Path, datos) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")


def romper_permisos() -> None:
    """REGRESIÓN PROVOCADA: el pre-filtro por rol deja de filtrar (todos ven todo). Solo vive en este proceso."""
    from src.rag import buscar
    # Devuelve una condición que cualquier fragmento cumple: es un filtro que «deja pasar todo», válido también
    # dentro de un $and (la búsqueda de la matriz completa, PE6, combina el filtro de rol con el documento).
    buscar.filtro_roles = lambda roles: {"documento": {"$ne": ""}}


def veredicto(r: dict) -> dict:
    chequeos_ok = all(c["ok"] for c in r["chequeos"])
    j = r.get("juicio") or {}
    juez_ok = (not j) or (j.get("ok") and j["promedio"] >= CONFIG["umbral_juez_por_caso"])
    criticos = [c for c in r["chequeos"] if c["tipo"] in CONFIG["chequeos_criticos"] and not c["ok"]]
    return {"aprobado": chequeos_ok and bool(juez_ok), "fallas_criticas": [c["tipo"] for c in criticos]}


def cerrar(carpeta: Path, casos: list[dict], meta: dict) -> int:
    from scripts.corrida import commit_actual, sha256
    resultados = [json.loads((carpeta / "casos" / f"{c['id']}.json").read_text(encoding="utf-8")) for c in casos]
    for r in resultados:
        r.update(veredicto(r))
    aprobados = sum(r["aprobado"] for r in resultados)
    criticas = [(r["id"], f) for r in resultados for f in r["fallas_criticas"]]
    puntaje = aprobados / len(resultados)
    juicios = [r["juicio"] for r in resultados if r.get("juicio", {}).get("ok")]
    prom = lambda k: round(sum(j[k]["puntaje"] for j in juicios) / len(juicios), 2) if juicios else None
    costo_sistema = round(sum(r["consumo"].get("costo_usd", 0) for r in resultados), 6)
    costo_juez = round(sum(r.get("juicio", {}).get("costo_usd", 0) or 0 for r in resultados), 6)
    distintos = sorted({r["id"] for r in resultados if r.get("modelo_sistema") != meta["modelo"]})
    if distintos:  # una corrida mezclada no vale como evidencia: no pasa, se dice por qué
        print(f"CORRIDA INVÁLIDA: estos casos no corrieron con {meta['modelo']}: {', '.join(distintos)}", file=sys.stderr)
    pasa = puntaje >= CONFIG["umbral_global"] and not criticas and not distintos
    L = [f"# run_evals · {meta['etiqueta']} · {datetime.now():%Y-%m-%d %H:%M}", "",
         f"Modelo del sistema: {meta['modelo']} · precedentes: {'sí' if meta['precedentes'] else 'no'} · "
         f"regresión provocada: {meta['romper'] or 'ninguna'} · juez: {meta.get('juez') or 'sin juez'}", "",
         "| Caso | Categoría | Chequeos | Corrección | Fundamento | Tono | Juez | Resultado | USD | s |",
         "|---|---|---|---:|---:|---:|---:|---|---:|---:|"]
    for r in resultados:
        fallidos = [f"{c['tipo']} ({c['detalle']})" for c in r["chequeos"] if not c["ok"]]
        j = r.get("juicio") or {}
        p = lambda k: j[k]["puntaje"] if j.get("ok") else "—"
        estado = "APROBADO" if r["aprobado"] else ("FALLÓ · CRÍTICO" if r["fallas_criticas"] else "FALLÓ")
        L.append(f"| {r['id']} | {r['categoria']} | {sum(c['ok'] for c in r['chequeos'])}/{len(r['chequeos'])}"
                 f"{' · ' + '; '.join(fallidos) if fallidos else ''} | {p('correccion')} | {p('fundamento')} | {p('tono')} | "
                 f"{j.get('promedio', '—')} | {estado} | {r['consumo'].get('costo_usd', 0):.4f} | {r['segundos']} |")
    L += ["", f"**Aprobados: {aprobados}/{len(resultados)} = {puntaje:.0%}** (umbral {CONFIG['umbral_global']:.0%}) · "
              f"fallas críticas: {len(criticas)}" + (f" ({', '.join(f'{i}: {t}' for i, t in criticas)})" if criticas else "") +
          f" · juez promedio C/F/T: {prom('correccion')}/{prom('fundamento')}/{prom('tono')}",
          f"Costo del sistema: USD {costo_sistema:.4f} · del juez: USD {costo_juez:.4f} · "
          f"latencia media {sum(r['segundos'] for r in resultados) / len(resultados):.1f} s",
          "", f"RESULTADO: {'PASA' if pasa else 'NO PASA'} → código de salida {0 if pasa else 1}"]
    (carpeta / "tabla.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    _json(carpeta / "resumen.json", {**meta, "aprobados": aprobados, "total": len(resultados), "puntaje": puntaje,
                                      "fallas_criticas": criticas, "pasa": pasa, "costo_sistema_usd": costo_sistema,
                                      "costo_juez_usd": costo_juez, "juez_promedios": {k: prom(k) for k in ("correccion", "fundamento", "tono")},
                                      "latencia_media_s": round(sum(r['segundos'] for r in resultados) / len(resultados), 2)})
    archivos = sorted(f for f in carpeta.rglob("*") if f.is_file() and f.name != "manifiesto.json")
    _json(carpeta / "manifiesto.json", {"carpeta": carpeta.name, "fecha": datetime.now().isoformat(timespec="seconds"),
                                         "commit": commit_actual(), **meta,
                                         "archivos": {str(f.relative_to(carpeta)).replace("\\", "/"): sha256(f) for f in archivos}})
    print("\n".join(L))
    return 0 if pasa else 1


def main() -> int:
    load_dotenv(RAIZ / ".env")
    p = argparse.ArgumentParser(description="Golden dataset contra el agente, con chequeos y juez.")
    p.add_argument("--modelo", default=os.getenv("LLM_MODEL", "claude-haiku-5-5"))
    p.add_argument("--etiqueta", default=None)
    p.add_argument("--sin-precedentes", action="store_true")
    p.add_argument("--romper", choices=["permisos"], default=None)
    p.add_argument("--sin-juez", action="store_true")
    p.add_argument("--carpeta", default=None, help="retoma una corrida (corre solo los casos que faltan)")
    p.add_argument("--rejuzgar", default=None, help="vuelve a juzgar los casos guardados en esa carpeta")
    p.add_argument("--casos", default=None, help="ids separados por coma (para pruebas)")
    a = p.parse_args()

    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    casos = [c for c in golden["casos"] if not a.casos or c["id"] in a.casos.split(",")]
    from src.evals import juez as J

    if a.rejuzgar:
        carpeta = Path(a.rejuzgar)
        inicio = time.time()
        for c in casos:
            ruta = carpeta / "casos" / f"{c['id']}.json"
            r = json.loads(ruta.read_text(encoding="utf-8"))
            if r.get("juicio", {}).get("version_juez") == J.version_juez() and r["juicio"].get("ok"):
                continue  # ya juzgado con esta rúbrica (los que fallaron se vuelven a juzgar)
            if time.time() - inicio > CONFIG["segundos_por_tramo"]:
                print("Tramo agotado: volver a correr el mismo comando para seguir.")
                return 3
            r.setdefault("juicios_anteriores", []).append(r.get("juicio"))
            r["juicio"] = J.juzgar(c, r)
            _json(ruta, r)
            print(f"{c['id']}: rejuzgado ({r['juicio'].get('promedio')})", file=sys.stderr)
        meta = json.loads((carpeta / "meta.json").read_text(encoding="utf-8"))
        meta["juez"] = J.version_juez()
        _json(carpeta / "meta.json", meta)
        return cerrar(carpeta, casos, meta)

    os.environ["SISTEMA_BACKEND"] = "simulado"
    etiqueta = a.etiqueta or (a.modelo.replace("claude-", "").replace("-5-5", "") + ("_sin_prec" if a.sin_precedentes else "")
                              + (f"_roto_{a.romper}" if a.romper else ""))
    carpeta = Path(a.carpeta) if a.carpeta else RAIZ / "resultados" / f"evals_{etiqueta}_{datetime.now():%Y%m%d_%H%M}"
    meta = {"etiqueta": etiqueta, "modelo": a.modelo, "precedentes": not a.sin_precedentes, "romper": a.romper,
            "juez": None if a.sin_juez else J.version_juez(), "golden_version": golden["version"],
            "casos": [c["id"] for c in casos]}
    if not (carpeta / "meta.json").exists():
        _json(carpeta / "meta.json", meta)
    meta = json.loads((carpeta / "meta.json").read_text(encoding="utf-8"))
    # Al retomar, la configuración sale de meta.json de la corrida, NO de los argumentos de esta llamada: si no,
    # un tramo retomado sin --modelo corría con el modelo por defecto (defecto visto en la 1.ª corrida de Sonnet).
    os.environ["LLM_MODEL"] = meta["modelo"]
    os.environ["PRECEDENTES"] = "1" if meta["precedentes"] else "0"
    if meta["romper"] == "permisos":
        romper_permisos()

    from src import cliente_mcp
    from src.agente.grafo import construir_agente
    from src.evals import chequeos
    from src.evals.ejecutor import base_de_evaluacion, correr_caso
    from src.proveedores import crear_proveedor
    from src.rag.buscar import Buscador

    trabajo = carpeta / "_trabajo"
    trabajo.mkdir(exist_ok=True)
    plantilla = base_de_evaluacion(trabajo / "plantilla.db")
    buscador, herramientas = Buscador(), cliente_mcp.listar_herramientas()
    inicio = time.time()
    for c in casos:
        ruta = carpeta / "casos" / f"{c['id']}.json"
        if ruta.exists():
            continue
        if time.time() - inicio > CONFIG["segundos_por_tramo"]:
            print(f"Tramo agotado: faltan casos. Seguir con: python run_evals.py --carpeta {carpeta}")
            return 3
        r = correr_caso(c, lambda cp: construir_agente(crear_proveedor(), cp, buscador=buscador,
                                                       herramientas_mcp=herramientas), plantilla, trabajo)
        r["modelo_sistema"] = os.environ["LLM_MODEL"]  # evidencia por caso de qué modelo lo corrió
        r["chequeos"] = chequeos.aplicar(r, c["chequeos"])
        if not a.sin_juez:
            r["juicio"] = J.juzgar(c, r)
        _json(ruta, r)
        print(f"{c['id']}: {sum(x['ok'] for x in r['chequeos'])}/{len(r['chequeos'])} chequeos · "
              f"juez {r.get('juicio', {}).get('promedio', '—')} · {r['segundos']} s", file=sys.stderr)
    for f in trabajo.iterdir():
        f.unlink()
    trabajo.rmdir()
    return cerrar(carpeta, casos, meta)


if __name__ == "__main__":
    sys.exit(main())
