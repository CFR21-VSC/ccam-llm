"""Script cliente: prueba el servidor MCP solo, sin el agente, y muestra las respuestas COMPLETAS.

    python -m scripts.cliente_mcp

1. Arranca el servidor (src/mcp_servidor.py) por stdio.
2. list_tools: cada herramienta con su descripción y su esquema de parámetros completo (JSON).
3. call_tool de lectura: consultar_ccam (existe y no existe) y listar_ccam.
4. call_tool de escritura, los dos rechazos y la ejecución válida:
     a. pide y aprueba la misma persona (u_jefe_qa)        → rechazo por segregación
     b. aprueba alguien que no es QA formal (u_validaciones) → rechazo por rol
     c. pide u_analista_qa y aprueba u_jefe_qa              → REGISTRADO
5. Vuelve a consultar el CCAM para mostrar el borrador guardado, y muestra la tabla de auditoría.

Corre contra la base que indique SISTEMA_CCAM_DB. La corrida usa una base nueva dentro de su carpeta;
suelto, usa datos/sistema_ccam.db (si querés probar sin tocarla: SISTEMA_CCAM_DB=/tmp/prueba.db).

EQUIVALENTE GxP
    La prueba de interfaz: verificar el sistema por su puerta antes de conectarle nada,
    con el caso negativo Y el positivo, y la evidencia íntegra (sin recortar).
"""
from __future__ import annotations

import json
import sys

from src import cliente_mcp
from src.mcp_servidor import _backend

ID_PRUEBA = "CCAM-2026-108"
ESCRITURA = {"id_ccam": ID_PRUEBA, "impacto": "critico", "requiere_revalidacion": True,
             "fundamento": ["SOP-VS-003 §3.2"],
             "justificacion": "Prueba de interfaz del servidor MCP: desactivar el audit trail de un sistema GxP "
                              "elimina el control que da trazabilidad a los datos (SOP-VS-003 §3.2).",
             "solicitado_por": "u_analista_qa"}


def _ver(datos) -> str:
    return json.dumps(datos, ensure_ascii=False, indent=2)


def _llamar(herramienta: str, argumentos: dict) -> None:
    print(f"\n$ call_tool {herramienta} {json.dumps(argumentos, ensure_ascii=False)}")
    try:
        print(_ver(cliente_mcp.llamar(herramienta, argumentos)))
    except cliente_mcp.ErrorMCP as exc:
        print(f"error: {exc}")


def main() -> int:
    print("$ list_tools")
    for h in cliente_mcp.listar_herramientas():
        print(f"\n● {h['nombre']}")
        print("  " + " ".join(h["descripcion"].split()))
        print("  esquema de parámetros:")
        print("  " + _ver(h["parametros"]).replace("\n", "\n  "))

    print("\n# ---- lectura")
    _llamar("consultar_ccam", {"id_ccam": ID_PRUEBA})
    _llamar("consultar_ccam", {"id_ccam": "CCAM-2026-999"})
    _llamar("listar_ccam", {"estado": "vencido"})

    print("\n# ---- escritura: a. quien pide también aprueba (debe rechazarse)")
    _llamar("registrar_evaluacion", {**ESCRITURA, "solicitado_por": "u_jefe_qa", "aprobado_por": "u_jefe_qa"})
    print("\n# ---- escritura: b. aprueba alguien que no es QA formal (debe rechazarse)")
    _llamar("registrar_evaluacion", {**ESCRITURA, "aprobado_por": "u_validaciones"})
    print("\n# ---- escritura: c. pide u_analista_qa, aprueba u_jefe_qa (aprobación válida: debe registrarse)")
    _llamar("registrar_evaluacion", {**ESCRITURA, "aprobado_por": "u_jefe_qa"})

    print("\n# ---- verificación: el CCAM después de la escritura")
    _llamar("consultar_ccam", {"id_ccam": ID_PRUEBA})

    print("\n# ---- tabla de auditoría del sistema (lectura directa de la base, no es una herramienta MCP)")
    print(_ver(_backend().auditoria()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
