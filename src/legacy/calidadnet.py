"""«CalidadNet»: eQMS legacy SIMULADO (PE5). Se comporta como el sistema de calidad viejo de una planta.

    python -m src.legacy.calidadnet            # http://127.0.0.1:8701  (docs en /docs)

QUÉ SIMULA
    Un eQMS on-premise de hace 15 años al que alguien le puso una API JSON encima:
    - Nombres de campo de época (NRO_CC, FEC_APERT, EST...) y datos SUCIOS (ver
      scripts/generar_semilla_calidadnet.py): fechas en dos formatos, nulos disfrazados,
      montos como texto, mayúsculas mezcladas, estados en código, mojibake.
    - Los errores de negocio vuelven con HTTP 200 y {"RESULT": "ERROR", "MSG": ...}
      (típico de los sistemas viejos): el adaptador tiene que mirar el cuerpo, no solo el código.
    - OAuth2, flujo de credenciales de cliente (POST /oauth/token) con tres scopes:
        lectura    consultar CCAM y la auditoría
        escritura  registrar un borrador de evaluación
        firma      aprobar o cerrar un CCAM: SOLO personas (portal-qa); el agente no puede pedirlo
    - Límite de pedidos por minuto por cliente (429 con Retry-After).
    - Ventana de mantenimiento: con CALIDADNET_FUERA_DE_SERVICIO=1 todo /api responde 503.
    - Auditoría de TODOS los intentos de escritura y firma, también los rechazados (corrige H-32).

ENDPOINTS
    POST /oauth/token                         client_credentials → access_token (Bearer, 10 min)
    GET  /api/v1/cambios/{nro}                lectura
    GET  /api/v1/cambios?est=AB               lectura
    POST /api/v1/cambios/{nro}/evaluaciones   escritura
    POST /api/v1/cambios/{nro}/firma          firma
    GET  /api/v1/auditoria                    lectura

EQUIVALENTE GxP
    El sistema validado del cliente: no se modifica para integrarlo. La integración se adapta a él.
"""
from __future__ import annotations

import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse

RAIZ = Path(__file__).resolve().parent.parent.parent
CONFIG = json.loads((RAIZ / "config" / "integracion.json").read_text(encoding="utf-8"))
USUARIOS = json.loads((RAIZ / "config" / "usuarios.json").read_text(encoding="utf-8"))["usuarios"]
SEMILLA = RAIZ / "datos" / "calidadnet_semilla.json"
ESTADOS_CODIGO = ("AB", "EV", "BR", "VE", "CE")

app = FastAPI(title="CalidadNet (eQMS legacy simulado)", version="7.2-sim")
_tokens: dict[str, dict] = {}          # access_token → {cliente, scopes, vence}
_pedidos: dict[str, list[float]] = {}  # cliente → momentos de sus pedidos (último minuto)
_candado = threading.Lock()


class Rechazo(Exception):
    def __init__(self, codigo: int, cuerpo: dict, encabezados: dict | None = None):
        self.codigo, self.cuerpo, self.encabezados = codigo, cuerpo, encabezados or {}


@app.exception_handler(Rechazo)
async def _rechazo(_: Request, exc: Rechazo) -> JSONResponse:
    return JSONResponse(exc.cuerpo, status_code=exc.codigo, headers=exc.encabezados)


# ------------------------------------------------------------ base de datos
def _ruta() -> Path:
    return Path(os.getenv("CALIDADNET_DB", str(RAIZ / "datos" / "calidadnet.db")))


def _ahora_legacy() -> str:
    """El sistema viejo guarda la hora local con formato dd/mm/aaaa hh:mm:ss (otra suciedad)."""
    return datetime.now().strftime("%d/%m/%Y %H:%M:%S")


def _conectar() -> sqlite3.Connection:
    ruta = _ruta()
    nueva = not ruta.exists()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(ruta)
    con.row_factory = sqlite3.Row
    if nueva:
        con.executescript("""
            CREATE TABLE CC (NRO_CC TEXT, DATOS TEXT);
            CREATE TABLE EVAL (ID_EVAL INTEGER PRIMARY KEY AUTOINCREMENT, NRO TEXT, IMPACTO TEXT, REQ_REVAL TEXT,
                               FUNDAM TEXT, JUSTIF TEXT, SOLIC TEXT, APROB TEXT, FEC TEXT, EST_BORR TEXT);
            CREATE TABLE AUDIT (ID INTEGER PRIMARY KEY AUTOINCREMENT, FEC TEXT, CLIENTE TEXT, USR TEXT,
                                OPER TEXT, NRO TEXT, RESULT TEXT, DET TEXT);
        """)
        for fila in json.loads(SEMILLA.read_text(encoding="utf-8"))["CC"]:
            con.execute("INSERT INTO CC VALUES (?, ?)", (fila["NRO_CC"], json.dumps(fila, ensure_ascii=False)))
        con.execute("INSERT INTO AUDIT (FEC, CLIENTE, USR, OPER, NRO, RESULT, DET) VALUES (?,?,?,?,?,?,?)",
                    (_ahora_legacy(), "sistema", "SISTEMA", "CARGA_INICIAL", None, "OK", SEMILLA.name))
        con.commit()
    return con


def _clave(nro: str) -> str:
    """CalidadNet sí sabe encontrar su propio registro aunque el número esté sucio."""
    return nro.strip().upper().replace(" ", "-")


def _buscar(con: sqlite3.Connection, nro: str) -> dict | None:
    for fila in con.execute("SELECT DATOS FROM CC"):
        datos = json.loads(fila["DATOS"])
        if _clave(datos["NRO_CC"]) == _clave(nro):
            return datos
    return None


def _auditar(con, cliente: str, usuario: str | None, operacion: str, nro: str | None, resultado: str, detalle) -> None:
    con.execute("INSERT INTO AUDIT (FEC, CLIENTE, USR, OPER, NRO, RESULT, DET) VALUES (?,?,?,?,?,?,?)",
                (_ahora_legacy(), cliente, (usuario or "").upper(), operacion, nro, resultado,
                 detalle if isinstance(detalle, str) else json.dumps(detalle, ensure_ascii=False)))
    con.commit()


# ------------------------------------------------------------ OAuth2: credenciales de cliente
@app.post("/oauth/token")
async def token(request: Request) -> JSONResponse:
    """RFC 6749 §4.4. Acepta client_id/client_secret en el cuerpo (form) o en Basic auth."""
    form = {k: v[0] for k, v in parse_qs((await request.body()).decode("utf-8")).items()}
    if form.get("grant_type") != "client_credentials":
        raise Rechazo(400, {"error": "unsupported_grant_type"})
    cliente, secreto = form.get("client_id", ""), form.get("client_secret", "")
    datos = CONFIG["clientes_oauth"].get(cliente)
    esperado = os.getenv(datos["secreto_env"], "") if isinstance(datos, dict) else ""
    if not datos or not esperado or not hmac.compare_digest(secreto, esperado):
        raise Rechazo(401, {"error": "invalid_client"})
    pedidos = form.get("scope", "").split()
    if not pedidos or any(s not in datos["scopes_permitidos"] for s in pedidos):
        raise Rechazo(400, {"error": "invalid_scope",
                            "error_description": f"el cliente {cliente} puede pedir: {' '.join(datos['scopes_permitidos'])}"})
    valor = secrets.token_urlsafe(32)
    with _candado:
        _tokens[valor] = {"cliente": cliente, "scopes": set(pedidos), "vence": time.time() + CONFIG["token_vida_s"]}
    return JSONResponse({"access_token": valor, "token_type": "Bearer", "expires_in": CONFIG["token_vida_s"],
                         "scope": " ".join(pedidos)})


def _servicio_activo() -> None:
    if os.getenv("CALIDADNET_FUERA_DE_SERVICIO", "").strip() in ("1", "true", "si"):
        raise Rechazo(503, {"RESULT": "ERROR", "MSG": "CalidadNet en mantenimiento"}, {"Retry-After": "60"})


def requiere(scope: str):
    """Dependencia: token Bearer válido, vigente, con el scope pedido, y dentro del límite por minuto."""
    def _control(request: Request) -> dict:
        _servicio_activo()
        encabezado = request.headers.get("authorization", "")
        datos = _tokens.get(encabezado[7:]) if encabezado.lower().startswith("bearer ") else None
        if not datos or datos["vence"] < time.time():
            raise Rechazo(401, {"error": "invalid_token"}, {"WWW-Authenticate": 'Bearer error="invalid_token"'})
        if scope not in datos["scopes"]:
            if scope in ("escritura", "firma"):
                con = _conectar()
                _auditar(con, datos["cliente"], None, f"DENEGADO_{scope.upper()}",
                         request.path_params.get("nro"), "403", f"token con scope {' '.join(sorted(datos['scopes']))}")
            raise Rechazo(403, {"error": "insufficient_scope", "scope_requerido": scope},
                          {"WWW-Authenticate": f'Bearer error="insufficient_scope", scope="{scope}"'})
        ahora = time.time()
        with _candado:
            recientes = [t for t in _pedidos.get(datos["cliente"], []) if ahora - t < 60]
            if len(recientes) >= CONFIG["limite_pedidos_por_minuto"]:
                raise Rechazo(429, {"error": "too_many_requests"}, {"Retry-After": "5"})
            _pedidos[datos["cliente"]] = recientes + [ahora]
        return datos
    return _control


# ------------------------------------------------------------ lectura
@app.get("/api/v1/cambios/{nro}")
def consultar(nro: str, cred: dict = Depends(requiere("lectura"))) -> JSONResponse:
    con = _conectar()
    datos = _buscar(con, nro)
    if not datos:
        return JSONResponse({"RESULT": "ERROR", "MSG": f"NRO_CC {nro} INEXISTENTE"})  # 200 con error: legacy
    evals = [dict(e) for e in con.execute(
        "SELECT IMPACTO, REQ_REVAL, FUNDAM, SOLIC, APROB, FEC, EST_BORR FROM EVAL WHERE NRO = ? ORDER BY ID_EVAL",
        (_clave(nro),))]
    return JSONResponse({"RESULT": "OK", "CC": {**datos, "EVALS": evals}})


@app.get("/api/v1/cambios")
def listar(est: str, cred: dict = Depends(requiere("lectura"))) -> JSONResponse:
    if est.upper() not in ESTADOS_CODIGO:
        return JSONResponse({"RESULT": "ERROR", "MSG": f"EST {est} INVALIDO"})
    con = _conectar()
    filas = [json.loads(f["DATOS"]) for f in con.execute("SELECT DATOS FROM CC")]
    # el filtro del legacy compara solo el código: los registros con el estado escrito en palabras
    # quedan afuera. Por eso el adaptador NO confía en este filtro (ver adaptador.listar).
    return JSONResponse({"RESULT": "OK", "CANT": None, "CC": [f for f in filas if f["EST"] == est.upper()]})


@app.get("/api/v1/cambios_todos")
def listar_todos(cred: dict = Depends(requiere("lectura"))) -> JSONResponse:
    con = _conectar()
    return JSONResponse({"RESULT": "OK", "CC": [json.loads(f["DATOS"]) for f in con.execute("SELECT DATOS FROM CC")]})


@app.get("/api/v1/auditoria")
def auditoria(cred: dict = Depends(requiere("lectura"))) -> JSONResponse:
    con = _conectar()
    return JSONResponse({"RESULT": "OK", "AUDIT": [dict(f) for f in con.execute("SELECT * FROM AUDIT ORDER BY ID")]})


# ------------------------------------------------------------ escritura
@app.post("/api/v1/cambios/{nro}/evaluaciones")
async def registrar(nro: str, request: Request, cred: dict = Depends(requiere("escritura"))) -> JSONResponse:
    cuerpo = await request.json()
    con = _conectar()
    solic, aprob = str(cuerpo.get("SOLIC", "")).lower(), str(cuerpo.get("APROB", "")).lower()

    def error(msg: str) -> JSONResponse:
        _auditar(con, cred["cliente"], solic, "REG_EVAL", _clave(nro), "RECHAZADO", msg)
        return JSONResponse({"RESULT": "ERROR", "MSG": msg})

    datos = _buscar(con, nro)
    if not datos:
        return error(f"NRO_CC {nro} INEXISTENTE")
    if USUARIOS.get(solic, {}).get("rol") not in ("analista_qa", "jefe_qa"):
        return error(f"USR {solic} SIN PERFIL PARA SOLICITAR REGISTRO")
    if USUARIOS.get(aprob, {}).get("rol") != "jefe_qa":
        return error(f"USR {aprob} NO ES QA FORMAL (PERFIL JEFE_QA)")
    if solic == aprob:
        return error("SOLICITANTE Y APROBADOR NO PUEDEN SER LA MISMA PERSONA")
    fecha = _ahora_legacy()
    cur = con.execute("INSERT INTO EVAL (NRO, IMPACTO, REQ_REVAL, FUNDAM, JUSTIF, SOLIC, APROB, FEC, EST_BORR) "
                      "VALUES (?,?,?,?,?,?,?,?,?)",
                      (_clave(nro), str(cuerpo.get("IMPACTO", "")).upper(), cuerpo.get("REQ_REVAL"),
                       cuerpo.get("FUNDAM"), cuerpo.get("JUSTIF"), solic.upper(), aprob, fecha, "BPQ"))
    datos["EST"] = "BR"
    con.execute("UPDATE CC SET DATOS = ? WHERE NRO_CC = ?", (json.dumps(datos, ensure_ascii=False), datos["NRO_CC"]))
    _auditar(con, cred["cliente"], solic, "REG_EVAL", _clave(nro), "OK",
             {"IMPACTO": str(cuerpo.get("IMPACTO", "")).upper(), "FUNDAM": cuerpo.get("FUNDAM"), "APROB": aprob})
    return JSONResponse({"RESULT": "OK", "ID_EVAL": cur.lastrowid, "FEC": fecha, "EST_BORR": "BPQ"})


@app.post("/api/v1/cambios/{nro}/firma")
async def firmar(nro: str, cred: dict = Depends(requiere("firma"))) -> JSONResponse:
    """Aprobación o cierre de un CCAM con firma electrónica. Existe para el portal de QA (personas)."""
    con = _conectar()
    _auditar(con, cred["cliente"], None, "FIRMA", _clave(nro), "OK", "firma registrada desde el portal")
    return JSONResponse({"RESULT": "OK", "MSG": "FIRMA REGISTRADA"})


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.getenv("CALIDADNET_PUERTO", "8701")), log_level="warning")
