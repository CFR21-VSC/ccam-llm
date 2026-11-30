"""Corrida de las correcciones de la PE4 (devolución del profesor), en una sola carpeta.

    python -m scripts.corrida_correcciones_pe4              # con Claude (clave en .env)
    python -m scripts.corrida_correcciones_pe4 --simulado   # sin clave (CI)

Es la corrida de la PE4 con las tres mejoras pedidas:
    M-1  grafo.mmd con las aristas condicionales etiquetadas con su condición.
    M-2  cliente_mcp.txt íntegro: esquemas completos, respuestas sin recortar, dos escrituras
         rechazadas y una ejecución exitosa de registrar_evaluacion con aprobación válida.
    M-3  en cada conversación, el estado persistido (pendiente_aprobacion, siguiente nodo, pasos)
         en la pausa, después de retomar y al final, y el historial completo del checkpointer.

Resultado en resultados/corrida_correcciones_pe4_<fecha>/ con su manifiesto.json.
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime

from dotenv import load_dotenv

from scripts.corrida_pe4 import RAIZ, correr


def main() -> int:
    load_dotenv(RAIZ / ".env")
    p = argparse.ArgumentParser(description="Corrida de las correcciones de la PE4.")
    p.add_argument("--simulado", action="store_true", help="decisiones de un guion fijo, sin clave")
    a = p.parse_args()
    destino = RAIZ / "resultados" / f"corrida_correcciones_pe4_{datetime.now():%Y%m%d_%H%M}"
    correr(a.simulado, destino=destino, titulo="Corrida de las correcciones de la PE4")
    return 0


if __name__ == "__main__":
    sys.exit(main())
