"""Corrida única de la PE5: integración con el eQMS legacy, OAuth2, webhook con cola y canal WhatsApp.

    python -m scripts.corrida_pe5               # el agente decide con Claude (clave en .env)
    python -m scripts.corrida_pe5 --simulado    # sin clave: decisiones de un guion fijo (CI)

QUÉ HACE (todo en resultados/corrida_pe5_<fecha>/)
    1. pytest de la PE5 (tests/test_integracion.py -v) y de todo el repo          → pruebas.txt
    2. Levanta CalidadNet, el servidor de prueba de WhatsApp y el webhook (con su trabajador),
       cada uno en su puerto, con bases nuevas dentro de la carpeta de la corrida.
    3. Dato sucio antes y después del adaptador (3 CCAM elegidos por su suciedad)    → dato_sucio.json
    4. OAuth2 contra CalidadNet: token por scope, firma negada, 403 y 401           → oauth.txt
    5. Webhook: firma inválida, evento vencido, evento válido y el mismo repetido   → webhook.txt
    6. Canal: 4 mensajes de WhatsApp de punta a punta                                → canal/W*.json y canal.txt
         W1 consulta de estado (analista QA)
         W2 evaluar y registrar (analista QA): queda pendiente de firma; QA formal aprueba en el
            sistema (fuera de WhatsApp) y recién ahí se escribe en CalidadNet
         W3 consulta con CalidadNet en mantenimiento (503): el agente avisa que no pudo
         W4 número no registrado: no llega al agente
    7. Auditoría final de CalidadNet, medicion.md y manifiesto.json con hashes.

Los secretos de desarrollo (CalidadNet y WhatsApp) se generan al azar para esta corrida si no están
en el entorno: nunca se escriben en la carpeta.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

from scripts.corrida import commit_actual, sha256

RAIZ = Path(__file__).resolve().parent.parent
ANALISTA, JEFE_QA, DESCONOCIDO = "5491100000002", "5491100000004", "5491199999999"

MENSAJES = [
    {"id": "W1", "tipo": "consulta de estado", "telefono": ANALISTA,
     "texto": "Hola, ¿en qué estado está el CCAM-2026-108 y cuándo vence?"},
    {"id": "W2", "tipo": "evaluar y registrar (queda pendiente de firma)", "telefono": ANALISTA,
     "texto": "Evaluá el impacto del CCAM-2026-110 y registrá el borrador de evaluación en el sistema.",
     "aprobacion": {"decision": "aprobada", "aprobador": "u_jefe_qa", "motivo": ""}},
    {"id": "W3", "tipo": "CalidadNet en mantenimiento (503)", "telefono": ANALISTA, "caida": True,
     "texto": "¿Cómo está el CCAM-2026-103?"},
    {"id": "W4", "tipo": "número no registrado", "telefono": DESCONOCIDO, "texto": "Hola, ¿me pasás el estado del CCAM-2026-101?"},
]

GUION = [  # solo en --simulado; en orden de procesamiento
    {"accion": "consultar_ccam", "razon": "Preguntan por un CCAM puntual.", "id_ccam": "CCAM-2026-108"},
    {"accion": "responder", "razon": "Ya tengo el estado.", "respuesta": "El CCAM-2026-108 está abierto y vence el 2026-12-08."},
    {"accion": "evaluar_ccam", "razon": "Piden evaluar el impacto.", "id_ccam": "CCAM-2026-110"},
    {"accion": "registrar_evaluacion", "razon": "Piden registrar el borrador.", "id_ccam": "CCAM-2026-110"},
    {"accion": "responder", "razon": "Quedó registrado.", "respuesta": "Registré el borrador del CCAM-2026-110 con la firma de QA."},
    {"accion": "consultar_ccam", "razon": "Preguntan por un CCAM puntual.", "id_ccam": "CCAM-2026-103"},
]


def _json(ruta: Path, datos) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")


def _puerto() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _levantar(app) -> str:
    import uvicorn
    puerto = _puerto()
    servidor = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=puerto, log_level="warning"))
    threading.Thread(target=servidor.run, daemon=True).start()
    while not servidor.started:
        time.sleep(0.02)
    return f"http://127.0.0.1:{puerto}"


def correr(simulado: bool) -> Path:
    carpeta = RAIZ / "resultados" / f"corrida_pe5_{datetime.now():%Y%m%d_%H%M}"
    carpeta.mkdir(parents=True, exist_ok=False)
    trabajo = carpeta / "_trabajo"
    trabajo.mkdir()
    for var in ("CALIDADNET_CLIENT_SECRET", "CALIDADNET_PORTAL_SECRET", "WHATSAPP_APP_SECRET"):
        if not os.getenv(var):
            os.environ[var] = secrets.token_urlsafe(24)
    os.environ.update(CALIDADNET_DB=str(trabajo / "calidadnet.db"), CANAL_DB=str(trabajo / "canal.db"),
                      AGENTE_MEMORIA_DB=str(trabajo / "memoria_agente.db"), SISTEMA_BACKEND="calidadnet",
                      WHATSAPP_PRUEBA_LOG=str(carpeta / "canal" / "whatsapp_enviados.jsonl"))
    if simulado:
        os.environ.setdefault("RAG_EMBEDDINGS", "simulado")

    # 1. pruebas
    print("pytest...", file=sys.stderr)
    p1 = subprocess.run([sys.executable, "-m", "pytest", "tests/test_integracion.py", "-v", "-p", "no:cacheprovider"],
                        cwd=RAIZ, capture_output=True, text=True, encoding="utf-8", timeout=600)
    p2 = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=RAIZ,
                        capture_output=True, text=True, encoding="utf-8", timeout=900)
    resumen_total = p2.stdout.strip().splitlines()[-1] if p2.stdout.strip() else p2.stderr[-300:]
    (carpeta / "pruebas.txt").write_text(
        "$ python -m pytest tests/test_integracion.py -v\n" + p1.stdout + p1.stderr[-1500:]
        + "\n$ python -m pytest -q   (todo el repositorio)\n" + resumen_total + "\n", encoding="utf-8")

    # 2. servidores
    import httpx
    from langgraph.types import Command

    from src import adaptador
    from src.canal import cola, servidor_prueba, whatsapp
    from src.canal.webhook import Trabajador, crear_app
    from src.legacy import calidadnet
    os.environ["CALIDADNET_URL"] = _levantar(calidadnet.app)
    os.environ["WHATSAPP_API_URL"] = _levantar(servidor_prueba.app)
    adaptador._cliente = None

    from src.agente.grafo import construir_agente, memoria
    from src.proveedores import ProveedorSimulado
    proveedor = ProveedorSimulado("guion", guion=json.loads(json.dumps(GUION))) if simulado else None
    agente = construir_agente(proveedor, memoria())
    trabajador = Trabajador(crear_agente=lambda: agente)
    url_webhook = _levantar(crear_app(trabajador, con_trabajador=True))
    url_cn = os.environ["CALIDADNET_URL"]

    # 3. dato sucio antes y después
    tok = httpx.post(f"{url_cn}/oauth/token", data={"grant_type": "client_credentials", "client_id": "agente-ccam",
                                                     "client_secret": os.environ["CALIDADNET_CLIENT_SECRET"],
                                                     "scope": "lectura"}).json()["access_token"]
    ejemplos = []
    for nro in ("CCAM-2026-102", "CCAM-2026-104", "CCAM-2026-111"):
        crudo = httpx.get(f"{url_cn}/api/v1/cambios/{nro}", headers={"Authorization": f"Bearer {tok}"}).json()["CC"]
        limpio = adaptador.limpiar_ccam(crudo)
        ejemplos.append({"antes_calidadnet": crudo, "despues_adaptador": json.loads(limpio.model_dump_json()),
                         "contrato_mcp": limpio.contrato_mcp()})
    _json(carpeta / "dato_sucio.json", ejemplos)

    # 4. OAuth2
    L = []

    def pedido(etiqueta: str, r: httpx.Response, ocultar_token: bool = False):
        cuerpo = r.json()
        if ocultar_token and "access_token" in cuerpo:
            cuerpo["access_token"] = cuerpo["access_token"][:6] + "…(oculto)"
        L.append(f"{etiqueta}\n  → {r.status_code} {json.dumps(cuerpo, ensure_ascii=False)}"
                 + (f"\n  WWW-Authenticate: {r.headers['www-authenticate']}" if "www-authenticate" in r.headers else ""))

    def token(scope, secreto=None):
        return httpx.post(f"{url_cn}/oauth/token", data={"grant_type": "client_credentials", "client_id": "agente-ccam",
                                                          "client_secret": secreto or os.environ["CALIDADNET_CLIENT_SECRET"],
                                                          "scope": scope})
    pedido("POST /oauth/token  scope=lectura   (agente-ccam)", token("lectura"), True)
    pedido("POST /oauth/token  scope=escritura (agente-ccam)", token("escritura"), True)
    pedido("POST /oauth/token  scope=firma     (agente-ccam)  ← permiso negado a propósito", token("firma"))
    pedido("POST /oauth/token  secreto incorrecto", token("lectura", "otro"))
    t_lec = token("lectura").json()["access_token"]
    pedido("GET  /api/v1/cambios/CCAM-2026-110 sin token", httpx.get(f"{url_cn}/api/v1/cambios/CCAM-2026-110"))
    pedido("POST /api/v1/cambios/CCAM-2026-110/evaluaciones con token de LECTURA",
           httpx.post(f"{url_cn}/api/v1/cambios/CCAM-2026-110/evaluaciones", headers={"Authorization": f"Bearer {t_lec}"},
                      json={"IMPACTO": "MENOR", "SOLIC": "u_analista_qa", "APROB": "u_jefe_qa"}))
    (carpeta / "oauth.txt").write_text("\n\n".join(L) + "\n", encoding="utf-8")

    # 5. webhook
    L = []

    def postear(etiqueta: str, notif: dict, secreto: str | None = None) -> httpx.Response:
        cuerpo = json.dumps(notif, ensure_ascii=False).encode("utf-8")
        firma = whatsapp.firmar(cuerpo, secreto or os.environ["WHATSAPP_APP_SECRET"])
        inicio = time.perf_counter()
        r = httpx.post(f"{url_webhook}/webhook", content=cuerpo,
                       headers={"Content-Type": "application/json", "X-Hub-Signature-256": firma})
        L.append(f"{etiqueta}\n  → {r.status_code} {r.text}  ({(time.perf_counter() - inicio) * 1000:.0f} ms ida y vuelta)")
        return r
    postear("Firma HMAC inválida (otro secreto)", whatsapp.mensaje_ejemplo("hola", ANALISTA, "wamid.PRUEBA_FIRMA"), "otro")
    postear("Evento de hace 6 minutos (firma válida)",
            whatsapp.mensaje_ejemplo("hola", ANALISTA, "wamid.PRUEBA_VIEJO", timestamp=int(time.time()) - 360))
    previos_webhook = list(L)

    # 6. canal de punta a punta
    resultados = []
    for i, m in enumerate(MENSAJES, start=1):
        print(f"{m['id']}...", file=sys.stderr)
        if m.get("caida"):
            os.environ["CALIDADNET_FUERA_DE_SERVICIO"] = "1"
        notif = whatsapp.mensaje_ejemplo(m["texto"], m["telefono"], f"wamid.HBgN{i:02d}{secrets.token_hex(6).upper()}")
        L = []
        r = postear(f"{m['id']} entra por el webhook", notif)
        if i == 1:
            postear(f"{m['id']} el MISMO evento otra vez (Meta reintenta)", notif)
        event_id = notif["entry"][0]["changes"][0]["value"]["messages"][0]["id"]
        limite = time.time() + 170
        while time.time() < limite:
            fila = next((f for f in cola.filas() if f["event_id"] == event_id), None)
            if fila and fila["estado"] in ("respondido", "error"):
                break
            time.sleep(0.3)
        os.environ.pop("CALIDADNET_FUERA_DE_SERVICIO", None)
        detalle = json.loads(fila["detalle"] or "{}")
        datos = {**m, "entrada_whatsapp": notif, "webhook": L, "cola": {k: fila[k] for k in
                 ("id", "event_id", "estado", "intentos", "creado_utc", "procesado_utc")},
                 "respuesta": fila["respuesta"], "motivo": detalle.get("motivo"), "usuario": detalle.get("usuario"),
                 "thread_id": detalle.get("thread_id"), "traza": detalle.get("traza", []),
                 "consumo": detalle.get("consumo", {}),
                 "salida_whatsapp": next((e["cuerpo"] for e in reversed(servidor_prueba.enviados)
                                          if e["cuerpo"]["text"]["body"] == fila["respuesta"]), None)}
        if m.get("aprobacion") and detalle.get("motivo") == "pendiente_firma_qa":
            # QA formal aprueba en el sistema (CLI del agente, fuera de WhatsApp), con el mismo thread_id
            config = {"configurable": {"thread_id": detalle["thread_id"]}}
            datos["pendiente_aprobacion_en_la_pausa"] = agente.get_state(config).values.get("pendiente_aprobacion")
            fin = agente.invoke(Command(resume=m["aprobacion"]), config)
            datos["aprobacion_qa"] = {"aprobador": m["aprobacion"]["aprobador"], "canal": "sistema (no WhatsApp)",
                                      "final": fin.get("final"), "traza": fin.get("traza", []),
                                      "consumo": fin.get("consumo", {}),
                                      "pendiente_aprobacion_final": agente.get_state(config).values.get("pendiente_aprobacion")}
        _json(carpeta / "canal" / f"{m['id']}.json", datos)
        resultados.append(datos)
        if i == 1:
            previos_webhook += L
    (carpeta / "webhook.txt").write_text("\n\n".join(previos_webhook) + "\n", encoding="utf-8")

    # 7. auditoría, medición y manifiesto
    adaptador._cliente = None
    audit = adaptador.auditoria()
    _json(carpeta / "auditoria_calidadnet.json", audit)
    costo = round(sum((r.get("consumo") or {}).get("costo_usd", 0) + ((r.get("aprobacion_qa") or {}).get("consumo") or {})
                      .get("costo_usd", 0) for r in resultados), 6)
    L = [f"# Corrida PE5 — {datetime.now():%Y-%m-%d %H:%M}", "", f"Modo: {'simulado' if simulado else 'real'}. "
         f"Pruebas de la PE5: {p1.stdout.strip().splitlines()[-1] if p1.stdout.strip() else '—'}. Todo el repo: {resumen_total}.",
         "", "| Msj | Tipo | Usuario | Motivo | Cola | Respuesta (WhatsApp) |", "|---|---|---|---|---|---|"]
    for r in resultados:
        L.append(f"| {r['id']} | {r['tipo']} | {r['usuario'] or '—'} | {r['motivo']} | {r['cola']['estado']} "
                 f"(intentos {r['cola']['intentos']}) | {(r['respuesta'] or '')[:160]} |")
    escrituras = [a for a in audit if a["accion"] == "registrar_evaluacion"]
    L += ["", f"Auditoría de CalidadNet: {len(audit)} filas; escrituras {len([a for a in escrituras if a['resultado'] == 'OK'])} OK, "
          f"{len([a for a in escrituras if a['resultado'] != 'OK'])} rechazadas; denegaciones por scope "
          f"{len([a for a in audit if a['accion'].startswith('denegado')])}. Costo del agente: USD {costo:.6f}.", ""]
    for nombre in ("oauth.txt", "webhook.txt"):
        L += [f"## {nombre}", "```", (carpeta / nombre).read_text(encoding="utf-8").strip(), "```", ""]
    (carpeta / "medicion.md").write_text("\n".join(L), encoding="utf-8")

    for f in sorted(trabajo.iterdir()):
        f.unlink()
    trabajo.rmdir()
    archivos = sorted(f for f in carpeta.rglob("*") if f.is_file() and f.name != "manifiesto.json")
    _json(carpeta / "manifiesto.json", {
        "corrida": carpeta.name, "fecha": datetime.now().isoformat(timespec="seconds"),
        "modo": "simulado" if simulado else "real",
        "modelo": "simulado" if simulado else os.getenv("LLM_MODEL", "claude-haiku-5-5"), "commit": commit_actual(),
        "costo_usd": costo, "archivos": {str(f.relative_to(carpeta)).replace("\\", "/"): sha256(f) for f in archivos}})
    print("\n".join(L))
    return carpeta


def main() -> int:
    load_dotenv(RAIZ / ".env")
    p = argparse.ArgumentParser(description="Corrida única de la PE5 (integración).")
    p.add_argument("--simulado", action="store_true", help="decisiones de un guion fijo, sin clave")
    correr(p.parse_args().simulado)
    return 0


if __name__ == "__main__":
    sys.exit(main())
