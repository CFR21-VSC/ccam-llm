"""PE6 · Calibración del juez contra los puntajes de QA (Federico).

    python -m scripts.calibrar                       # compara el juez de la corrida con la planilla humana
    python -m scripts.calibrar --rejuzgar            # además rejuzga esos casos con la rúbrica ACTUAL

Lee evals/calibracion/calibracion_humana.csv (puntajes humanos y del juez v1, tal como salieron de la corrida),
y escribe evals/calibracion/resultado_<version_juez>.md con el acuerdo (|diferencia| <= 1, el criterio de la
clase 6) y la diferencia media por criterio, que es donde se ve el sesgo. No modifica la carpeta de la corrida.
"""
import argparse
import csv
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CAL = RAIZ / "evals" / "calibracion"
CRITERIOS = ("correccion", "fundamento", "tono")


def acuerdo(filas: list[dict], prefijo: str) -> tuple[list[str], int, int]:
    L, ok, tot = [], 0, 0
    sesgo = {k: 0 for k in CRITERIOS}
    for f in filas:
        celdas = []
        for k in CRITERIOS:
            j, h = int(f[f"{prefijo}_{k}"]), int(f[f"humano_{k}"])
            ok, tot, sesgo[k] = ok + (abs(j - h) <= 1), tot + 1, sesgo[k] + (j - h)
            celdas.append(f"{j} / {h}" + (" ✗" if abs(j - h) > 1 else ""))
        L.append(f"| {f['caso']} | " + " | ".join(celdas) + " |")
    L += ["", f"**Acuerdo (|juez − QA| ≤ 1): {ok}/{tot} = {ok / tot:.0%}** · diferencia media juez − QA: "
          + " · ".join(f"{k} {sesgo[k] / len(filas):+.2f}" for k in CRITERIOS)]
    return L, ok, tot


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--rejuzgar", action="store_true")
    a = p.parse_args()
    meta_cal = json.loads((CAL / "meta.json").read_text(encoding="utf-8"))
    filas = list(csv.DictReader(open(CAL / "calibracion_humana.csv", encoding="utf-8")))
    L = ["# Calibración del juez", "", f"Corrida: `{meta_cal['corrida']}` · juez de la corrida: `{meta_cal['juez_corrida']}`", "",
         "| Caso | Corrección juez / QA | Fundamento juez / QA | Tono juez / QA |", "|---|---|---|---|"]
    t, ok1, tot = acuerdo(filas, "juez")
    L += t
    if a.rejuzgar:
        from src.evals import juez as J
        gold = {c["id"]: c for c in json.loads((RAIZ / meta_cal["golden"]).read_text(encoding="utf-8"))["casos"]}
        for f in filas:
            r = json.loads((RAIZ / meta_cal["corrida"] / "casos" / f"{f['caso']}.json").read_text(encoding="utf-8"))
            j = J.juzgar(gold[f["caso"]], r)
            if not j.get("ok"):
                print(f"{f['caso']}: el juez falló", file=sys.stderr)
                return 1
            for k in CRITERIOS:
                f[f"juez2_{k}"] = j[k]["puntaje"]
            f["juez2_razonamiento"] = j["razonamiento"]
        L += ["", f"## Rejuzgado con `{J.version_juez()}`", "",
              "| Caso | Corrección juez / QA | Fundamento juez / QA | Tono juez / QA |", "|---|---|---|---|"]
        t, ok2, _ = acuerdo(filas, "juez2")
        L += t
        with open(CAL / f"rejuicio_{J.version_juez()}.json", "w", encoding="utf-8") as fh:
            json.dump(filas, fh, ensure_ascii=False, indent=1)
        nombre = f"resultado_{J.version_juez()}.md"
    else:
        nombre = f"resultado_{meta_cal['juez_corrida']}.md"
    (CAL / nombre).write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    sys.exit(main())
