"""Genera datos/calidadnet_semilla.json: los 15 CCAM de la PE4 como los guardaría un eQMS viejo (PE5).

    python -m scripts.generar_semilla_calidadnet

Se corre una sola vez y el resultado queda en el repo (la suciedad es fija y reproducible).
Toma datos/ccam_semilla.json (limpio) y le aplica, a propósito, la suciedad típica de un sistema legacy:

    1. Fechas en dos formatos: dd/mm/aaaa y aaaa-mm-dd (y alguna con hora).
    2. Nulos disfrazados: "", "N/A", "-", "null" o el campo ausente.
    3. Montos como texto con formato local: "1.234,50", "$ 12.000", "850".
    4. Mayúsculas y separadores inconsistentes: "VERSION_SOFTWARE", "Version Software", "version_software".
    5. Estados como códigos de 2 letras ("AB", "EV", "VE"...) o como palabra ("Abierto", "VENCIDO").
    6. Booleanos como texto: "S", "N", "SI", "no", "1", "0".
    7. Texto mal codificado (UTF-8 leído como Latin-1): "cromatogrÃ¡fico".
    8. Números de CCAM con espacios o minúsculas: "ccam-2026-101 ", "CCAM 2026 103".

Todos los datos son ficticios.
"""
from __future__ import annotations

import json
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
ORIGEN = RAIZ / "datos" / "ccam_semilla.json"
DESTINO = RAIZ / "datos" / "calidadnet_semilla.json"

CODIGO_ESTADO = {"abierto": "AB", "en_evaluacion": "EV", "borrador_registrado": "BR", "vencido": "VE", "cerrado": "CE"}
PALABRA_ESTADO = {"abierto": "Abierto", "en_evaluacion": "EN EVALUACION", "vencido": "VENCIDO", "cerrado": "cerrado"}
COSTOS = ["1.234,50", "$ 12.000", "850", "", "N/A", "15.000,00", "$ 3.400,75", "-", "980,00", "2.500",
          "null", "45.000", "7.890,10", "", "600"]
NULOS = ["", "N/A", "-", "null"]
VALIDADO_SI = ["S", "SI", "1"]
VALIDADO_NO = ["N", "no", "0"]
SISTEMAS_COMPUTARIZADOS = ("version_software", "configuracion_sistema")


def _fecha(iso: str, formato: int) -> str:
    a, m, d = iso.split("-")
    return [f"{d}/{m}/{a}", iso, f"{d}/{m}/{a} 00:00", f"{iso} 00:00:00"][formato]


def _caso(texto: str, i: int) -> str:
    return [texto.upper(), texto.replace("_", " ").title(), texto][i % 3]


def _mojibake(texto: str) -> str:
    return texto.encode("utf-8").decode("latin-1")


def _numero(id_ccam: str, i: int) -> str:
    return [id_ccam.lower() + " ", id_ccam, id_ccam.replace("-", " ")][i % 3]


def ensuciar(c: dict, i: int) -> dict:
    estado = c["estado"]
    fila = {
        "NRO_CC": _numero(c["id_ccam"], i),
        "TIPO": _caso(c["tipo_cambio"], i),
        "AREA": _caso(c["area_solicitante"], i + 1),
        "SIST_AFECT": _mojibake(c["sistema_afectado"]) if i % 2 else c["sistema_afectado"],
        "DESCRIP": _mojibake(c["descripcion"]) if i % 4 == 1 else c["descripcion"],
        "EST": PALABRA_ESTADO.get(estado, CODIGO_ESTADO[estado]) if i % 4 == 3 else CODIGO_ESTADO[estado],
        "FEC_APERT": _fecha(c["fecha_apertura"], i % 4),
        "FEC_LIM": _fecha(c["fecha_limite"], (i + 1) % 2),
        "COSTO_EST": COSTOS[i],
        "SIST_VALIDADO": (VALIDADO_SI if c["tipo_cambio"] in SISTEMAS_COMPUTARIZADOS else VALIDADO_NO)[i % 3],
        "RESP_QA": NULOS[i % 4] if i % 3 else "U_ANALISTA_QA",
    }
    if i % 5 == 4:  # el sistema viejo directamente no manda el campo
        del fila["COSTO_EST"]
    return fila


def main() -> int:
    ccam = json.loads(ORIGEN.read_text(encoding="utf-8"))["ccam"]
    datos = {"_nota": "eQMS legacy SIMULADO «CalidadNet» (PE5). Datos ficticios y SUCIOS A PROPÓSITO: "
                      "los genera scripts/generar_semilla_calidadnet.py desde datos/ccam_semilla.json.",
             "CC": [ensuciar(c, i) for i, c in enumerate(ccam)]}
    DESTINO.write_text(json.dumps(datos, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(datos['CC'])} registros en {DESTINO.relative_to(RAIZ)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
