"""Webhook de entrada del canal WhatsApp y su trabajador (PE5).

    python -m src.canal.webhook          # http://127.0.0.1:8702/webhook  (con el trabajador en un hilo)

EL RECORRIDO DE UN MENSAJE
    1. POST /webhook llega con el cuerpo crudo y X-Hub-Signature-256.
    2. Se verifica la FIRMA HMAC sobre los bytes recibidos.          → 401 si no coincide
    3. Se valida el formato (Pydantic, modelos de WhatsApp).           → 400 si no es una notificación
    4. Se verifica la ANTIGÜEDAD del evento (timestamp del mensaje).   → 401 si tiene más de 5 minutos
    5. Se anota el event_id (id del mensaje, "wamid...") en la cola.   → si ya estaba: 200 y no se repite
    6. Se responde 200 enseguida. Nada de lo anterior llama al modelo.
    7. El TRABAJADOR (un hilo aparte, que arranca con la app) toma el evento de la cola,
       identifica a la persona por su número (config/usuarios.json), corre el agente y envía la
       respuesta por la API de WhatsApp (en desarrollo, al servidor de prueba).

    Por WhatsApp NUNCA se aprueba una escritura: si el agente prepara un registro, la respuesta
    dice que quedó pendiente de la firma de QA formal en el sistema (D-40).

EQUIVALENTE GxP
    La mesa de entradas: se verifica el remitente y la fecha del documento antes de recibirlo,
    se le da número, se registra una sola vez y se deriva. La firma del remitente se controla
    antes de abrir el sobre.
"""
from __future__ import annotations

import json
import os
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import ValidationError

from src.canal import cola, whatsapp

RAIZ = Path(__file__).resolve().parent.parent.parent
LOG = RAIZ / "logs" / "canal.jsonl"
USUARIOS = json.loads((RAIZ / "config" / "usuarios.json").read_text(encoding="utf-8"))["usuarios"]
POR_TELEFONO = {d["whatsapp"]: u for u, d in USUARIOS.items() if d.get("whatsapp")}


def registrar(evento: str, **datos) -> None:
    """Rastro del canal en logs/canal.jsonl: sin el texto del mensaje (solo su huella)."""
    LOG.parent.mkdir(exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"timestamp_utc": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                            "evento": evento, **datos}, ensure_ascii=False) + "\n")


# ------------------------------------------------------------ el trabajador
class Trabajador:
    """Procesa la cola. El agente y la función de envío se inyectan (las pruebas usan un guion y un falso envío)."""

    def __init__(self, crear_agente: Optional[Callable] = None, enviar: Callable = whatsapp.enviar):
        self._crear_agente = crear_agente
        self._agente = None
        self.enviar = enviar

    def agente(self):
        if self._agente is None:
            if self._crear_agente:
                self._agente = self._crear_agente()
            else:
                from src.agente.grafo import construir_agente, memoria
                self._agente = construir_agente(None, memoria())
        return self._agente

    def responder(self, trabajo: dict) -> tuple[str, dict]:
        """Corre el agente para un mensaje y arma el texto de respuesta. Nunca levanta excepción."""
        usuario = POR_TELEFONO.get(trabajo["telefono"])
        if not usuario:
            return ("Este número no está registrado para consultar el sistema de calidad. "
                    "Pedí el alta a Garantía de Calidad."), {"motivo": "numero_no_registrado"}
        thread = f"wa-{trabajo['event_id']}"
        config = {"configurable": {"thread_id": thread}}
        try:
            r = self.agente().invoke({"mensajes": [{"rol": "usuario", "texto": trabajo["texto"]}],
                                      "usuario": usuario, "pasos": 0}, config)
        except Exception as exc:  # el canal no se cae por un error del agente: avisa y deja rastro
            return ("No pude completar tu pedido por un error interno. Quedó registrado para revisión."), \
                   {"motivo": "error_agente", "usuario": usuario, "thread_id": thread, "error": type(exc).__name__}
        pausa = r.get("__interrupt__")
        if pausa:
            p = pausa[0].value
            texto = (f"Preparé el borrador de evaluación del {p['id_ccam']} (impacto {p['impacto']}; "
                     f"fundamento {', '.join(p['fundamento'])}). Para registrarlo en el sistema hace falta la firma "
                     f"de QA formal; por WhatsApp no se aprueban registros. Referencia para QA: {thread}.")
            return texto, {"motivo": "pendiente_firma_qa", "usuario": usuario, "thread_id": thread,
                           "traza": r.get("traza", []), "consumo": r.get("consumo", {})}
        final = r.get("final") or {}
        return final.get("respuesta", "No pude completar tu pedido."), {
            "motivo": final.get("motivo"), "usuario": usuario, "thread_id": thread,
            "traza": r.get("traza", []), "consumo": r.get("consumo", {})}

    def procesar_pendientes(self, maximo: int = 50) -> int:
        hechos = 0
        while hechos < maximo and (trabajo := cola.tomar()):
            texto, detalle = self.responder(trabajo)
            envio = self.enviar(trabajo["telefono"], texto)
            estado = "respondido" if envio.get("enviado") else "error"
            if estado == "error" and trabajo["intentos"] < whatsapp.CONFIG["intentos_por_mensaje"]:
                estado = "pendiente"  # vuelve a la cola: se reintenta el envío una vez más
            cola.cerrar(trabajo["id"], estado, texto, {**detalle, "envio": {k: v for k, v in envio.items() if k != "cuerpo"}})
            registrar("procesado", event_id=trabajo["event_id"], estado=estado, motivo=detalle.get("motivo"),
                      usuario=detalle.get("usuario"), respuesta_sha256=cola.huella(texto))
            hechos += 1
        return hechos

    def correr_en_hilo(self, pausa_s: float = 0.3) -> threading.Event:
        parar = threading.Event()

        def bucle():
            while not parar.is_set():
                try:
                    if not self.procesar_pendientes():
                        parar.wait(pausa_s)
                except Exception as exc:  # el hilo no muere por un error puntual
                    registrar("error_trabajador", error=type(exc).__name__)
                    parar.wait(pausa_s)
        threading.Thread(target=bucle, name="trabajador-canal", daemon=True).start()
        return parar


# ------------------------------------------------------------ la app
def crear_app(trabajador: Optional[Trabajador] = None, con_trabajador: bool = True,
              reloj: Callable[[], float] = time.time) -> FastAPI:
    trabajador = trabajador or Trabajador()

    @asynccontextmanager
    async def ciclo(_app):
        parar = trabajador.correr_en_hilo() if con_trabajador else None
        yield
        if parar:
            parar.set()

    app = FastAPI(title="Webhook WhatsApp del agente CCAM", lifespan=ciclo)
    app.state.trabajador = trabajador

    @app.get("/webhook")
    def verificar(request: Request):
        """Verificación de la suscripción (hub.challenge) que hace Meta al configurar el webhook."""
        q = request.query_params
        esperado = os.getenv("WHATSAPP_VERIFY_TOKEN", "")
        if q.get("hub.mode") == "subscribe" and esperado and q.get("hub.verify_token") == esperado:
            return PlainTextResponse(q.get("hub.challenge", ""))
        return JSONResponse({"error": "verificacion_invalida"}, status_code=403)

    @app.post("/webhook")
    async def recibir(request: Request):
        inicio = time.perf_counter()
        cuerpo = await request.body()
        if not whatsapp.firma_valida(cuerpo, request.headers.get("x-hub-signature-256"), whatsapp.secreto_app()):
            registrar("rechazado_firma")
            return JSONResponse({"error": "firma_invalida"}, status_code=401)
        try:
            notif = whatsapp.Notificacion.model_validate(json.loads(cuerpo))
        except (ValueError, ValidationError):
            registrar("rechazado_formato")
            return JSONResponse({"error": "formato_invalido"}, status_code=400)
        resultado = []
        for m in notif.mensajes():
            edad = reloj() - int(m.timestamp)
            if abs(edad) > whatsapp.CONFIG["max_antiguedad_s"]:
                registrar("rechazado_vencido", event_id=m.id, antiguedad_s=round(edad))
                return JSONResponse({"error": "evento_vencido", "antiguedad_s": round(edad)}, status_code=401)
            texto = m.text.body if m.type == "text" and m.text else ""
            if not texto:
                texto = "[mensaje que no es de texto]"
            nuevo = cola.encolar(m.id, m.from_, texto)
            registrar("encolado" if nuevo else "duplicado", event_id=m.id, texto_sha256=cola.huella(texto))
            resultado.append({"event_id": m.id, "estado": "encolado" if nuevo else "duplicado"})
        ms = round((time.perf_counter() - inicio) * 1000, 1)
        return JSONResponse({"recibido": True, "eventos": resultado, "ms": ms})

    return app


if __name__ == "__main__":
    import uvicorn
    from dotenv import load_dotenv
    load_dotenv(RAIZ / ".env")
    uvicorn.run(crear_app(), host="127.0.0.1", port=int(os.getenv("WEBHOOK_PUERTO", "8702")), log_level="warning")
