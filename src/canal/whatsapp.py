"""El formato de WhatsApp Business (Cloud API): mensajes que entran, firma y envío de la respuesta (PE5).

ENTRADA (lo que Meta manda al webhook, formato de la documentación oficial)
    {"object": "whatsapp_business_account",
     "entry": [{"id": "<WABA_ID>", "changes": [{"field": "messages", "value": {
         "messaging_product": "whatsapp",
         "metadata": {"display_phone_number": "...", "phone_number_id": "..."},
         "contacts": [{"profile": {"name": "..."}, "wa_id": "549..."}],
         "messages": [{"from": "549...", "id": "wamid....", "timestamp": "1764547200",
                       "type": "text", "text": {"body": "¿Cómo está el CCAM-2026-108?"}}]}}]}]}

FIRMA
    Meta firma el cuerpo crudo con HMAC-SHA256 y el App Secret, y la manda en el encabezado
    X-Hub-Signature-256: sha256=<hex>. Se verifica sobre los BYTES recibidos, antes de leer el JSON.

SALIDA (lo que enviamos)
    POST {api_url}/{version}/{phone_number_id}/messages  con Bearer WHATSAPP_TOKEN
    {"messaging_product": "whatsapp", "to": "549...", "type": "text", "text": {"body": "..."}}
    En desarrollo, api_url apunta al servidor de prueba local (src/canal/servidor_prueba.py).

Todos los números y datos son ficticios.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from pathlib import Path
from typing import Optional

import httpx
from pydantic import BaseModel, ConfigDict

RAIZ = Path(__file__).resolve().parent.parent.parent
CONFIG = json.loads((RAIZ / "config" / "canal.json").read_text(encoding="utf-8"))


# ------------------------------------------------------------ modelos del formato de entrada
class _Libre(BaseModel):
    model_config = ConfigDict(extra="allow")


class Texto(_Libre):
    body: str


class Mensaje(_Libre):
    from_: str
    id: str
    timestamp: str
    type: str
    text: Optional[Texto] = None

    model_config = ConfigDict(extra="allow", populate_by_name=True,
                              alias_generator=lambda campo: "from" if campo == "from_" else campo)


class Valor(_Libre):
    messaging_product: str
    metadata: dict
    messages: list[Mensaje] = []


class Cambio(_Libre):
    field: str
    value: Valor


class Entrada(_Libre):
    id: str
    changes: list[Cambio]


class Notificacion(_Libre):
    object: str
    entry: list[Entrada]

    def mensajes(self) -> list[Mensaje]:
        return [m for e in self.entry for c in e.changes if c.field == "messages" for m in c.value.messages]


# ------------------------------------------------------------ firma
def firmar(cuerpo: bytes, secreto: str) -> str:
    return "sha256=" + hmac.new(secreto.encode("utf-8"), cuerpo, hashlib.sha256).hexdigest()


def firma_valida(cuerpo: bytes, encabezado: Optional[str], secreto: str) -> bool:
    if not secreto or not encabezado:
        return False
    return hmac.compare_digest(firmar(cuerpo, secreto), encabezado.strip())


def secreto_app() -> str:
    return os.getenv("WHATSAPP_APP_SECRET", "")


# ------------------------------------------------------------ ejemplo (para pruebas, corrida y PDF)
def mensaje_ejemplo(texto: str, telefono: str, id_mensaje: str, timestamp: Optional[int] = None,
                    nombre: str = "Analista QA (ficticio)") -> dict:
    """Una notificación de mensaje de texto, con la forma exacta de la documentación de WhatsApp Business."""
    return {"object": "whatsapp_business_account",
            "entry": [{"id": "100000000000099", "changes": [{"field": "messages", "value": {
                "messaging_product": "whatsapp",
                "metadata": {"display_phone_number": "5491100009999", "phone_number_id": CONFIG["phone_number_id"]},
                "contacts": [{"profile": {"name": nombre}, "wa_id": telefono}],
                "messages": [{"from": telefono, "id": id_mensaje,
                              "timestamp": str(int(timestamp if timestamp is not None else time.time())),
                              "type": "text", "text": {"body": texto}}]}}]}]}


# ------------------------------------------------------------ envío
def enviar(telefono: str, texto: str, transporte: Optional[httpx.BaseTransport] = None) -> dict:
    """Manda la respuesta por la API de WhatsApp (en desarrollo, al servidor de prueba). Reintenta con tope."""
    url = os.getenv("WHATSAPP_API_URL", CONFIG["api_url"]).rstrip("/")
    ruta = f"{url}/{CONFIG['api_version']}/{CONFIG['phone_number_id']}/messages"
    cuerpo = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": telefono, "type": "text",
              "text": {"preview_url": False, "body": texto[: CONFIG["max_caracteres_respuesta"]]}}
    ultimo = ""
    token = os.getenv("WHATSAPP_TOKEN", "").strip()
    encabezados = {"Authorization": f"Bearer {token}"} if token else {}
    with httpx.Client(timeout=10, transport=transporte) as http:
        for intento in range(1, CONFIG["reintentos_envio"] + 1):
            try:
                r = http.post(ruta, json=cuerpo, headers=encabezados)
                if r.status_code == 200:
                    return {"enviado": True, "intentos": intento, "respuesta_api": r.json(), "cuerpo": cuerpo}
                ultimo = f"HTTP {r.status_code}"
            except httpx.TransportError as exc:
                ultimo = type(exc).__name__
            time.sleep(0.5 * intento)
    return {"enviado": False, "intentos": CONFIG["reintentos_envio"], "error": ultimo, "cuerpo": cuerpo}
