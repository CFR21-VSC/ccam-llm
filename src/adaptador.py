"""Adaptador de CalidadNet (PE5): convierte las respuestas sucias del eQMS legacy en modelos Pydantic limpios.

QUÉ HACE ESTE ARCHIVO
    El servidor MCP de la PE4 hablaba con src/sistema.py (SQLite simulado). Desde la PE5 habla con
    este módulo, que tiene LAS MISMAS funciones (consultar, listar, registrar_evaluacion, auditoria)
    y devuelve LOS MISMOS diccionarios. El contrato MCP no cambia; lo que cambia está acá adentro:

    1. Pide un token OAuth2 (credenciales de cliente) con el scope JUSTO para cada operación:
       lectura para consultar, escritura para registrar. Nunca pide firma (no puede: D-39).
    2. Llama a la API del legacy con reintentos CON TOPE (conexión caída, timeout, 429, 5xx).
       Si después del tope no hay respuesta, levanta SistemaCaido con un mensaje para la persona.
    3. Normaliza la suciedad con funciones chicas, una por tipo (cada una tiene su prueba):
         normalizar_fecha     dd/mm/aaaa, aaaa-mm-dd, con hora o sin hora      → date
         normalizar_nulo      "", "N/A", "-", "null", ausente                   → None
         normalizar_monto     "1.234,50", "$ 12.000", "850"                     → Decimal
         normalizar_enum      "VERSION_SOFTWARE", "Version Software"            → version_software
         normalizar_estado    "AB", "EV", "Abierto", "VENCIDO"                  → abierto, vencido
         normalizar_booleano  "S", "SI", "1", "no", "0"                          → True / False
         normalizar_texto     "cromatogrÃ¡fico" (UTF-8 leído como Latin-1)      → cromatográfico
         normalizar_id        "ccam-2026-101 ", "CCAM 2026 103"                 → CCAM-2026-101
         normalizar_lista     "SOP-VS-003 §3.2|SOP-CC-001 §5.4"                 → [..., ...]
    4. Valida el resultado con Pydantic (CCAMLimpio). Si un dato no se puede limpiar, falla fuerte:
       un dato dudoso no pasa al agente disfrazado de dato limpio.

EQUIVALENTE GxP
    La interfaz entre dos sistemas validados: mapeo de campos documentado, verificación de cada
    transformación y tratamiento definido del dato que no cumple (no se "arregla" a mano).
"""
from __future__ import annotations

import json
import os
import re
import time
import unicodedata
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Literal, Optional

import httpx
from pydantic import BaseModel, ConfigDict, Field

from src.contrato import Area, TipoCambio
from src.sistema import ErrorSistema

RAIZ = Path(__file__).resolve().parent.parent
CONFIG = json.loads((RAIZ / "config" / "integracion.json").read_text(encoding="utf-8"))
NULOS = {"", "n/a", "na", "-", "--", "null", "none", "s/d"}
ESTADOS = {"ab": "abierto", "abierto": "abierto", "ev": "en_evaluacion", "en evaluacion": "en_evaluacion",
           "en_evaluacion": "en_evaluacion", "br": "borrador_registrado", "borrador registrado": "borrador_registrado",
           "ve": "vencido", "vencido": "vencido", "ce": "cerrado", "cerrado": "cerrado"}
ESTADOS_BORRADOR = {"bpq": "BORRADOR_PENDIENTE_QA"}
VERDADEROS, FALSOS = {"s", "si", "sí", "1", "true", "y", "yes"}, {"n", "no", "0", "false"}
ESTADO_A_CODIGO = {"abierto": "AB", "en_evaluacion": "EV", "borrador_registrado": "BR", "vencido": "VE", "cerrado": "CE"}


class SistemaCaido(ErrorSistema):
    """CalidadNet no respondió después del tope de reintentos."""


class DatoSucio(ErrorSistema):
    """Un dato del legacy que no se puede normalizar con seguridad."""


# ------------------------------------------------------------ normalización: una función por suciedad
def normalizar_nulo(valor):
    if valor is None:
        return None
    if isinstance(valor, str) and valor.strip().lower() in NULOS:
        return None
    return valor


def normalizar_texto(valor: Optional[str]) -> Optional[str]:
    """Repara el mojibake (UTF-8 leído como Latin-1) y los espacios de más."""
    valor = normalizar_nulo(valor)
    if valor is None:
        return None
    if any(m in valor for m in ("Ã", "Â")):
        try:
            valor = valor.encode("latin-1").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    return " ".join(valor.split())


def normalizar_fecha(valor: Optional[str]) -> Optional[date]:
    valor = normalizar_nulo(valor)
    if valor is None:
        return None
    texto = valor.strip()
    for formato in ("%d/%m/%Y", "%Y-%m-%d", "%d/%m/%Y %H:%M", "%d/%m/%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y%m%d"):
        try:
            return datetime.strptime(texto, formato).date()
        except ValueError:
            continue
    raise DatoSucio(f"fecha que no se puede interpretar: {valor!r}")


def normalizar_fecha_hora(valor: Optional[str]) -> Optional[str]:
    """La hora local del legacy (dd/mm/aaaa hh:mm:ss) → ISO 8601. Se informa sin zona: el legacy no la guarda."""
    valor = normalizar_nulo(valor)
    if valor is None:
        return None
    for formato in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(valor.strip(), formato).isoformat(timespec="seconds")
        except ValueError:
            continue
    raise DatoSucio(f"fecha y hora que no se puede interpretar: {valor!r}")


def normalizar_monto(valor) -> Optional[Decimal]:
    """Formato argentino: punto de miles, coma decimal, signo $ opcional."""
    valor = normalizar_nulo(valor)
    if valor is None:
        return None
    if isinstance(valor, (int, float)):
        return Decimal(str(valor))
    texto = valor.replace("$", "").replace(" ", "").strip()
    if not re.fullmatch(r"\d{1,3}(\.\d{3})*(,\d{1,2})?|\d+(,\d{1,2})?", texto):
        raise DatoSucio(f"monto que no se puede interpretar: {valor!r}")
    try:
        return Decimal(texto.replace(".", "").replace(",", "."))
    except InvalidOperation:
        raise DatoSucio(f"monto que no se puede interpretar: {valor!r}") from None


def _plano(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower().strip()


def normalizar_enum(valor: Optional[str]) -> Optional[str]:
    """'VERSION_SOFTWARE', 'Version Software', ' version-software ' → 'version_software'."""
    valor = normalizar_nulo(valor)
    if valor is None:
        return None
    return re.sub(r"[\s\-]+", "_", _plano(normalizar_texto(valor)))


def normalizar_estado(valor: Optional[str]) -> str:
    plano = _plano(normalizar_nulo(valor) or "")
    if plano not in ESTADOS:
        raise DatoSucio(f"estado desconocido: {valor!r}")
    return ESTADOS[plano]


def normalizar_booleano(valor) -> Optional[bool]:
    valor = normalizar_nulo(valor)
    if valor is None:
        return None
    if isinstance(valor, bool):
        return valor
    plano = _plano(str(valor))
    if plano in VERDADEROS:
        return True
    if plano in FALSOS:
        return False
    raise DatoSucio(f"booleano que no se puede interpretar: {valor!r}")


def normalizar_id(valor: str) -> str:
    plano = re.sub(r"[\s_]+", "-", valor.strip().upper())
    if not re.fullmatch(r"CCAM-\d{4}-\d{3,4}", plano):
        raise DatoSucio(f"número de CCAM que no se puede interpretar: {valor!r}")
    return plano


def normalizar_lista(valor) -> list[str]:
    valor = normalizar_nulo(valor)
    if valor is None:
        return []
    if isinstance(valor, list):
        return [normalizar_texto(v) for v in valor if normalizar_nulo(v) is not None]
    return [p.strip() for p in re.split(r"[|;]", valor) if p.strip()]


def normalizar_usuario(valor: Optional[str]) -> Optional[str]:
    valor = normalizar_nulo(valor)
    return valor.strip().lower() if valor else None


# ------------------------------------------------------------ modelos limpios
Estado = Literal["abierto", "en_evaluacion", "borrador_registrado", "vencido", "cerrado"]
Impacto = Literal["sin_impacto", "menor", "mayor", "critico"]


class EvaluacionLimpia(BaseModel):
    model_config = ConfigDict(extra="forbid")
    impacto: Impacto
    requiere_revalidacion: Optional[bool]
    fundamento: list[str]
    solicitado_por: str = Field(pattern=r"^u_[a-z_]+$")
    aprobado_por: str = Field(pattern=r"^u_[a-z_]+$")
    fecha_utc: Optional[str]
    estado: Literal["BORRADOR_PENDIENTE_QA"]


class CCAMLimpio(BaseModel):
    """Un CCAM de CalidadNet después del adaptador. Lo que no cumple, no pasa."""
    model_config = ConfigDict(extra="forbid")
    id_ccam: str = Field(pattern=r"^CCAM-\d{4}-\d{3,4}$")
    tipo_cambio: TipoCambio
    area_solicitante: Area
    sistema_afectado: str = Field(min_length=2)
    descripcion: str = Field(min_length=10)
    estado: Estado
    fecha_apertura: date
    fecha_limite: Optional[date]
    costo_estimado_ars: Optional[Decimal] = Field(None, ge=0)
    sistema_validado: Optional[bool] = None
    responsable_qa: Optional[str] = None
    evaluaciones_registradas: list[EvaluacionLimpia] = []

    def contrato_mcp(self) -> dict:
        """Lo que devuelve consultar_ccam: las mismas claves que en la PE4 (el contrato no cambia)."""
        return {"id_ccam": self.id_ccam, "tipo_cambio": self.tipo_cambio.value,
                "area_solicitante": self.area_solicitante.value, "sistema_afectado": self.sistema_afectado,
                "descripcion": self.descripcion, "estado": self.estado,
                "fecha_apertura": self.fecha_apertura.isoformat(),
                "fecha_limite": self.fecha_limite.isoformat() if self.fecha_limite else None,
                "evaluaciones_registradas": [e.model_dump(exclude={"requiere_revalidacion"})
                                             for e in self.evaluaciones_registradas]}


def limpiar_ccam(crudo: dict) -> CCAMLimpio:
    """Registro crudo de CalidadNet → CCAMLimpio."""
    evals = [EvaluacionLimpia(
        impacto=normalizar_enum(e.get("IMPACTO")), requiere_revalidacion=normalizar_booleano(e.get("REQ_REVAL")),
        fundamento=normalizar_lista(e.get("FUNDAM")), solicitado_por=normalizar_usuario(e.get("SOLIC")),
        aprobado_por=normalizar_usuario(e.get("APROB")), fecha_utc=normalizar_fecha_hora(e.get("FEC")),
        estado=ESTADOS_BORRADOR.get(_plano(e.get("EST_BORR") or ""), e.get("EST_BORR")))
        for e in crudo.get("EVALS", [])]
    return CCAMLimpio(
        id_ccam=normalizar_id(crudo["NRO_CC"]),
        tipo_cambio=normalizar_enum(crudo.get("TIPO")),
        area_solicitante=normalizar_enum(crudo.get("AREA")),
        sistema_afectado=normalizar_texto(crudo.get("SIST_AFECT")),
        descripcion=normalizar_texto(crudo.get("DESCRIP")),
        estado=normalizar_estado(crudo.get("EST")),
        fecha_apertura=normalizar_fecha(crudo.get("FEC_APERT")),
        fecha_limite=normalizar_fecha(crudo.get("FEC_LIM")),
        costo_estimado_ars=normalizar_monto(crudo.get("COSTO_EST")),
        sistema_validado=normalizar_booleano(crudo.get("SIST_VALIDADO")),
        responsable_qa=normalizar_usuario(crudo.get("RESP_QA")),
        evaluaciones_registradas=evals)


# ------------------------------------------------------------ cliente HTTP con OAuth2 y reintentos
class ClienteCalidadNet:
    def __init__(self, url: Optional[str] = None, transporte: Optional[httpx.BaseTransport] = None,
                 espera=time.sleep):
        cfg = CONFIG["calidadnet"]
        self.url = (url or os.getenv("CALIDADNET_URL") or cfg["url"]).rstrip("/")
        self.client_id = cfg["client_id"]
        self.reintentos, self.espera_inicial, self.espera_maxima = cfg["reintentos"], cfg["espera_inicial_s"], cfg["espera_maxima_s"]
        self.http = httpx.Client(base_url=self.url, timeout=cfg["timeout_s"], transport=transporte)
        self._tokens: dict[str, tuple[str, float]] = {}
        self._dormir = espera
        self.intentos_ultimo_pedido = 0

    def _token(self, scope: str) -> str:
        """Un token por scope, reutilizado mientras esté vigente. El secreto sale del entorno, nunca del código."""
        valor, vence = self._tokens.get(scope, ("", 0.0))
        if valor and vence - 30 > time.time():
            return valor
        secreto = os.getenv("CALIDADNET_CLIENT_SECRET", "")
        if not secreto:
            raise ErrorSistema("Falta CALIDADNET_CLIENT_SECRET en el entorno (.env): no hay credenciales para CalidadNet.")
        r = self._pedido("POST", "/oauth/token", data={"grant_type": "client_credentials", "client_id": self.client_id,
                                                        "client_secret": secreto, "scope": scope})
        if r.status_code != 200:
            raise ErrorSistema(f"CalidadNet no entregó el token ({r.status_code}: {r.json().get('error')}).")
        datos = r.json()
        self._tokens[scope] = (datos["access_token"], time.time() + datos["expires_in"])
        return datos["access_token"]

    def _pedido(self, metodo: str, ruta: str, **kwargs) -> httpx.Response:
        """Un pedido con reintentos: conexión, timeout, 429 y 5xx se reintentan hasta el tope; 4xx no.

        Una escritura (POST) cortada DESPUÉS de enviarse (timeout de lectura) no se reintenta: el legacy
        no tiene clave de idempotencia y el reintento podría registrar dos veces el mismo borrador.
        """
        espera = self.espera_inicial
        ultimo = ""
        for intento in range(1, self.reintentos + 1):
            self.intentos_ultimo_pedido = intento
            try:
                r = self.http.request(metodo, ruta, **kwargs)
            except httpx.TransportError as exc:
                ultimo = type(exc).__name__
                if metodo != "GET" and not isinstance(exc, httpx.ConnectError):
                    # el pedido pudo haber llegado: reintentar una escritura podría duplicarla
                    raise SistemaCaido(f"CalidadNet no contestó a la escritura ({ultimo}) y no se sabe si se "
                                       "registró. No se reintenta: verificar en CalidadNet antes de volver a pedirla.") from None
            else:
                if r.status_code < 500 and r.status_code != 429:
                    return r
                ultimo = f"HTTP {r.status_code}"
                if r.headers.get("retry-after", "").isdigit():
                    espera = min(float(r.headers["retry-after"]), self.espera_maxima)
            if intento < self.reintentos:
                self._dormir(espera)
                espera = min(espera * 2, self.espera_maxima)
        raise SistemaCaido(f"El sistema de calidad (CalidadNet) no respondió después de {self.reintentos} intentos "
                           f"({ultimo}). No se completó la acción; reintentar más tarde.")

    def api(self, metodo: str, ruta: str, scope: str, **kwargs) -> dict:
        r = self._pedido(metodo, ruta, headers={"Authorization": f"Bearer {self._token(scope)}"}, **kwargs)
        if r.status_code == 401:  # token vencido o revocado: uno nuevo y un solo reintento
            self._tokens.pop(scope, None)
            r = self._pedido(metodo, ruta, headers={"Authorization": f"Bearer {self._token(scope)}"}, **kwargs)
        if r.status_code == 403:
            raise ErrorSistema(f"CalidadNet negó el permiso: la operación necesita el scope "
                               f"{r.json().get('scope_requerido', scope)}.")
        if r.status_code != 200:
            raise ErrorSistema(f"CalidadNet respondió {r.status_code}.")
        cuerpo = r.json()
        if cuerpo.get("RESULT") != "OK":  # el legacy informa errores de negocio con 200
            raise ErrorSistema(f"CalidadNet rechazó el pedido: {cuerpo.get('MSG', 'sin detalle')}.")
        return cuerpo


_cliente: Optional[ClienteCalidadNet] = None


def cliente() -> ClienteCalidadNet:
    global _cliente
    if _cliente is None:
        _cliente = ClienteCalidadNet()
    return _cliente


# ------------------------------------------------------------ las mismas funciones que src/sistema.py
def consultar(id_ccam: str) -> dict:
    cuerpo = cliente().api("GET", f"/api/v1/cambios/{id_ccam}", "lectura")
    return limpiar_ccam(cuerpo["CC"]).contrato_mcp()


def listar(estado: str) -> list[dict]:
    """No confía en el filtro del legacy (deja afuera los estados escritos en palabras): trae todo y filtra limpio."""
    if estado not in ESTADO_A_CODIGO:
        raise ErrorSistema(f"Estado desconocido: {estado}. Válidos: {', '.join(ESTADO_A_CODIGO)}.")
    cuerpo = cliente().api("GET", "/api/v1/cambios_todos", "lectura")
    limpios = sorted((limpiar_ccam(c) for c in cuerpo["CC"]), key=lambda c: c.id_ccam)
    return [{"id_ccam": c.id_ccam, "tipo_cambio": c.tipo_cambio.value, "sistema_afectado": c.sistema_afectado,
             "estado": c.estado, "fecha_limite": c.fecha_limite.isoformat() if c.fecha_limite else None}
            for c in limpios if c.estado == estado]


def registrar_evaluacion(id_ccam: str, impacto: str, requiere_revalidacion: bool, fundamento: list[str],
                         justificacion: str, solicitado_por: str, aprobado_por: str) -> dict:
    """Escritura con un token de scope escritura. El legacy repite los controles de segregación."""
    cuerpo = cliente().api("POST", f"/api/v1/cambios/{id_ccam}/evaluaciones", "escritura", json={
        "IMPACTO": impacto.upper(), "REQ_REVAL": "S" if requiere_revalidacion else "N", "FUNDAM": "|".join(fundamento),
        "JUSTIF": justificacion, "SOLIC": solicitado_por, "APROB": aprobado_por})
    return {"registrado": True, "id_evaluacion": cuerpo["ID_EVAL"], "id_ccam": id_ccam, "impacto": impacto,
            "estado_ccam": "borrador_registrado", "aprobado_por": aprobado_por,
            "fecha_utc": normalizar_fecha_hora(cuerpo["FEC"]), "estado_borrador": "BORRADOR_PENDIENTE_QA"}


def auditoria() -> list[dict]:
    cuerpo = cliente().api("GET", "/api/v1/auditoria", "lectura")
    return [{"id": a["ID"], "fecha_utc": normalizar_fecha_hora(a["FEC"]), "usuario": normalizar_usuario(a["USR"]) or a["CLIENTE"],
             "accion": {"REG_EVAL": "registrar_evaluacion", "CARGA_INICIAL": "carga_inicial"}.get(a["OPER"], a["OPER"].lower()),
             "resultado": a["RESULT"], "id_ccam": a["NRO"], "cliente": a["CLIENTE"], "detalle": a["DET"]}
            for a in cuerpo["AUDIT"]]
