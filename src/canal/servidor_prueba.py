"""Servidor de PRUEBA que imita la API de envío de WhatsApp (PE5). No hace falta una cuenta real.

    python -m src.canal.servidor_prueba        # http://127.0.0.1:8703

Recibe POST /{version}/{phone_number_id}/messages con el formato de la Cloud API, lo guarda en
WHATSAPP_PRUEBA_LOG (por defecto logs/whatsapp_enviados.jsonl) y contesta como contestaría Meta.
"""
from __future__ import annotations

import json
import os
import secrets
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

RAIZ = Path(__file__).resolve().parent.parent.parent
app = FastAPI(title="WhatsApp Cloud API (servidor de prueba)")
enviados: list[dict] = []


def _log() -> Path:
    return Path(os.getenv("WHATSAPP_PRUEBA_LOG", str(RAIZ / "logs" / "whatsapp_enviados.jsonl")))


@app.post("/{version}/{phone_number_id}/messages")
async def mensajes(version: str, phone_number_id: str, request: Request) -> JSONResponse:
    crudo = await request.body()
    cuerpo = json.loads(crudo)
    if cuerpo.get("messaging_product") != "whatsapp" or not cuerpo.get("to") or cuerpo.get("type") != "text":
        return JSONResponse({"error": {"message": "(#100) Invalid parameter", "code": 100}}, status_code=400)
    wamid = "wamid.PRUEBA" + secrets.token_hex(8).upper()
    fila = {"recibido_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "version": version,
            "phone_number_id": phone_number_id, "autorizacion_presente": bool(request.headers.get("authorization")),
            "metodo": request.method, "ruta": request.url.path,
            # encabezados tal cual llegaron; el token de acceso NO se guarda (solo si vino o no)
            "encabezados": {k: ("Bearer ***" if k == "authorization" else v) for k, v in request.headers.items()},
            "cuerpo_crudo": crudo.decode("utf-8"), "cuerpo": cuerpo, "wamid": wamid}
    enviados.append(fila)
    _log().parent.mkdir(parents=True, exist_ok=True)
    with _log().open("a", encoding="utf-8") as f:
        f.write(json.dumps(fila, ensure_ascii=False) + "\n")
    return JSONResponse({"messaging_product": "whatsapp", "contacts": [{"input": cuerpo["to"], "wa_id": cuerpo["to"]}],
                         "messages": [{"id": wamid}]})


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.getenv("WHATSAPP_PRUEBA_PUERTO", "8703")), log_level="warning")
