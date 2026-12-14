"""Corrida de las correcciones de la PE5 (devolución del profesor), en una sola carpeta.

    python -m scripts.corrida_correcciones_pe5              # el agente responde con Claude (clave en .env)
    python -m scripts.corrida_correcciones_pe5 --simulado   # sin clave (CI)

M-2 de la devolución: «mostrá en texto el payload completo del webhook junto a su representación
visual, con todos los metadatos relevantes». Esta corrida CAPTURA el intercambio HTTP real, sin
recortes, en los dos sentidos:

    entrada   POST /webhook: línea de pedido, todos los encabezados (incluida X-Hub-Signature-256),
              el cuerpo crudo byte a byte y la respuesta (estado, encabezados, cuerpo, milisegundos)
    proceso   la fila de la cola, las líneas del rastro logs/canal.jsonl de ese evento y la traza del agente
    salida    POST a la API de envío (servidor de prueba): encabezados, cuerpo crudo y respuesta

Y lo mismo para los tres rechazos: firma inválida, evento vencido y evento repetido.
Lo único que no se muestra es el App Secret: la firma sí (es pública por diseño, viaja en el encabezado).

Resultado en resultados/corrida_correcciones_pe5_<fecha>/ con su manifiesto.json.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import time
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

from scripts.corrida import commit_actual, sha256
from scripts.corrida_pe5 import ANALISTA, RAIZ, _json, _levantar

TEXTO = "Hola, ¿en qué estado está el CCAM-2026-108 y cuándo vence?"
GUION = [{"accion": "consultar_ccam", "razon": "Preguntan por un CCAM puntual.", "id_ccam": "CCAM-2026-108"},
         {"accion": "responder", "razon": "Ya tengo el estado.",
          "respuesta": "El CCAM-2026-108 está abierto y vence el 2026-12-08."}]


def _intercambio(r) -> dict:
    """Pedido y respuesta HTTP completos, tal cual viajaron."""
    q = r.request
    return {"pedido": {"metodo": q.method, "url": str(q.url), "encabezados": dict(q.headers),
                       "cuerpo_crudo": q.content.decode("utf-8"), "bytes": len(q.content)},
            "respuesta": {"estado": r.status_code, "razon": r.reason_phrase, "encabezados": dict(r.headers),
                          "cuerpo_crudo": r.text, "ms": round(r.elapsed.total_seconds() * 1000, 1)}}


def _http_texto(x: dict) -> str:
    """El intercambio en el formato en que se lee HTTP (como curl -v)."""
    p, r = x["pedido"], x["respuesta"]
    ruta = p["url"].split("://", 1)[1].split("/", 1)[1]
    L = [f"> {p['metodo']} /{ruta} HTTP/1.1"] + [f"> {k}: {v}" for k, v in p["encabezados"].items()] + [">"]
    L += [f"> {l}" for l in p["cuerpo_crudo"].splitlines() or [""]]
    L += ["", f"< HTTP/1.1 {r['estado']} {r['razon']}   ({r['ms']} ms)"] + [f"< {k}: {v}" for k, v in r["encabezados"].items()]
    L += ["<", f"< {r['cuerpo_crudo']}"]
    return "\n".join(L)


def correr(simulado: bool) -> Path:
    import httpx

    carpeta = RAIZ / "resultados" / f"corrida_correcciones_pe5_{datetime.now():%Y%m%d_%H%M}"
    carpeta.mkdir(parents=True, exist_ok=False)
    trabajo = carpeta / "_trabajo"
    trabajo.mkdir()
    for var in ("CALIDADNET_CLIENT_SECRET", "CALIDADNET_PORTAL_SECRET", "WHATSAPP_APP_SECRET"):
        if not os.getenv(var):
            os.environ[var] = secrets.token_urlsafe(24)
    os.environ.update(CALIDADNET_DB=str(trabajo / "calidadnet.db"), CANAL_DB=str(trabajo / "canal.db"),
                      AGENTE_MEMORIA_DB=str(trabajo / "memoria_agente.db"), SISTEMA_BACKEND="calidadnet",
                      WHATSAPP_PRUEBA_LOG=str(trabajo / "enviados.jsonl"))

    from src import adaptador
    from src.agente.grafo import construir_agente, memoria
    from src.canal import cola, servidor_prueba, whatsapp
    from src.canal.webhook import LOG, Trabajador, crear_app
    from src.legacy import calidadnet
    from src.proveedores import ProveedorSimulado

    os.environ["CALIDADNET_URL"] = _levantar(calidadnet.app)
    os.environ["WHATSAPP_API_URL"] = _levantar(servidor_prueba.app)
    adaptador._cliente = None
    agente = construir_agente(ProveedorSimulado("guion", guion=json.loads(json.dumps(GUION))) if simulado else None,
                              memoria())
    url = _levantar(crear_app(Trabajador(crear_agente=lambda: agente), con_trabajador=True))
    lineas_log_antes = LOG.read_text(encoding="utf-8").count("\n") if LOG.exists() else 0

    def postear(notif: dict, secreto: str | None = None) -> dict:
        cuerpo = json.dumps(notif, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        firma = whatsapp.firmar(cuerpo, secreto or os.environ["WHATSAPP_APP_SECRET"])
        with httpx.Client() as http:
            r = http.post(f"{url}/webhook", content=cuerpo,
                          headers={"Content-Type": "application/json", "User-Agent": "facebookexternalua",
                                   "X-Hub-Signature-256": firma})
        return _intercambio(r)

    ts = int(time.time())
    principal = whatsapp.mensaje_ejemplo(TEXTO, ANALISTA, f"wamid.HBgN{secrets.token_hex(8).upper()}", timestamp=ts)
    casos = {
        "1_firma_invalida": postear(whatsapp.mensaje_ejemplo("hola", ANALISTA, "wamid.PRUEBA_FIRMA"), secreto="otro-secreto"),
        "2_evento_vencido": postear(whatsapp.mensaje_ejemplo("hola", ANALISTA, "wamid.PRUEBA_VIEJO", timestamp=ts - 360)),
        "3_evento_valido": postear(principal),
        "4_mismo_evento_repetido": postear(principal),
    }
    event_id = principal["entry"][0]["changes"][0]["value"]["messages"][0]["id"]
    limite = time.time() + 150
    while time.time() < limite:
        fila = next((f for f in cola.filas() if f["event_id"] == event_id), None)
        if fila and fila["estado"] in ("respondido", "error"):
            break
        time.sleep(0.3)
    detalle = json.loads(fila["detalle"] or "{}")
    rastro = [json.loads(l) for l in LOG.read_text(encoding="utf-8").splitlines()[lineas_log_antes:]]
    salida = next(e for e in servidor_prueba.enviados if e["cuerpo"]["to"] == ANALISTA)
    captura = {
        "nota": "Intercambio HTTP real de esta corrida, sin recortes. El App Secret no se muestra; la firma sí.",
        "mensaje_whatsapp_entrada": principal,
        "webhook": casos,
        "cola": {k: (json.loads(v) if k == "detalle" and v else v) for k, v in fila.items()},
        "rastro_logs_canal": rastro,
        "agente": {"usuario": detalle.get("usuario"), "thread_id": detalle.get("thread_id"),
                   "motivo": detalle.get("motivo"), "traza": detalle.get("traza", []), "consumo": detalle.get("consumo", {})},
        "salida_api_whatsapp": {"pedido": {k: salida[k] for k in ("metodo", "ruta", "encabezados", "cuerpo_crudo")},
                                "respuesta": {"messaging_product": "whatsapp",
                                              "contacts": [{"input": salida["cuerpo"]["to"], "wa_id": salida["cuerpo"]["to"]}],
                                              "messages": [{"id": salida["wamid"]}]},
                                "recibido_utc": salida["recibido_utc"]},
    }
    _json(carpeta / "webhook_captura.json", captura)
    L = ["# Intercambio HTTP real del canal (corrida de correcciones de la PE5)",
         "# > = lo que se envía · < = lo que se recibe. El App Secret no se muestra; la firma sí.", ""]
    for k, x in casos.items():
        L += [f"## {k}", _http_texto(x), ""]
    L += ["## cola (fila del evento válido)", json.dumps(captura["cola"], ensure_ascii=False, indent=2), "",
          "## rastro logs/canal.jsonl (el texto del mensaje va como huella, nunca en claro)"]
    L += [json.dumps(l, ensure_ascii=False) for l in rastro]
    s = captura["salida_api_whatsapp"]
    L += ["", f"## salida a la API de envío (servidor de prueba)", f"> {s['pedido']['metodo']} {s['pedido']['ruta']} HTTP/1.1"]
    L += [f"> {k}: {v}" for k, v in s["pedido"]["encabezados"].items()] + [">", f"> {s['pedido']['cuerpo_crudo']}", "",
          "< HTTP/1.1 200 OK", f"< {json.dumps(s['respuesta'], ensure_ascii=False)}"]
    (carpeta / "webhook_captura.txt").write_text("\n".join(L) + "\n", encoding="utf-8")

    for f in sorted(trabajo.iterdir()):
        f.unlink()
    trabajo.rmdir()
    archivos = sorted(f for f in carpeta.rglob("*") if f.is_file() and f.name != "manifiesto.json")
    _json(carpeta / "manifiesto.json", {
        "corrida": carpeta.name, "fecha": datetime.now().isoformat(timespec="seconds"),
        "modo": "simulado" if simulado else "real",
        "modelo": "simulado" if simulado else os.getenv("LLM_MODEL", "claude-haiku-5-5"), "commit": commit_actual(),
        "costo_usd": (detalle.get("consumo") or {}).get("costo_usd", 0),
        "archivos": {str(f.relative_to(carpeta)).replace("\\", "/"): sha256(f) for f in archivos}})
    print("\n".join(L))
    return carpeta


def main() -> int:
    load_dotenv(RAIZ / ".env")
    p = argparse.ArgumentParser(description="Corrida de las correcciones de la PE5.")
    p.add_argument("--simulado", action="store_true", help="decisiones de un guion fijo, sin clave")
    correr(p.parse_args().simulado)
    return 0


if __name__ == "__main__":
    sys.exit(main())
