"""Pruebas de la PE5 sin clave de IA: eQMS legacy, adaptador, OAuth2, webhook con cola y canal.

Los servidores son reales (CalidadNet y el servidor de prueba de WhatsApp corren con uvicorn en un
hilo, en puertos libres) y el servidor MCP corre por stdio como en producción. El modelo se reemplaza
por un guion de decisiones. Las seis pruebas que pide la consigna están marcadas con [CONSIGNA].
"""
import json
import os
import socket
import threading
import time

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from src import adaptador, cliente_mcp
from src.canal import cola, servidor_prueba, whatsapp
from src.canal.webhook import Trabajador, crear_app
from src.legacy import calidadnet

SECRETO_CN = "secreto-de-prueba-calidadnet"
SECRETO_WA = "secreto-de-prueba-whatsapp"
ANALISTA = "5491100000002"
RAIZ = calidadnet.RAIZ


def _puerto() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _levantar(app) -> tuple[str, uvicorn.Server]:
    puerto = _puerto()
    servidor = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=puerto, log_level="warning"))
    threading.Thread(target=servidor.run, daemon=True).start()
    while not servidor.started:
        time.sleep(0.02)
    return f"http://127.0.0.1:{puerto}", servidor


@pytest.fixture(scope="module")
def entorno(tmp_path_factory):
    """CalidadNet y el servidor de prueba de WhatsApp levantados; variables de entorno de la PE5."""
    base = tmp_path_factory.mktemp("pe5")
    previo = dict(os.environ)
    os.environ.update(CALIDADNET_DB=str(base / "calidadnet.db"), CALIDADNET_CLIENT_SECRET=SECRETO_CN,
                      CALIDADNET_PORTAL_SECRET="secreto-portal", SISTEMA_BACKEND="calidadnet",
                      WHATSAPP_APP_SECRET=SECRETO_WA, WHATSAPP_PRUEBA_LOG=str(base / "enviados.jsonl"))
    url_cn, s1 = _levantar(calidadnet.app)
    url_wa, s2 = _levantar(servidor_prueba.app)
    os.environ.update(CALIDADNET_URL=url_cn, WHATSAPP_API_URL=url_wa)
    adaptador._cliente = None
    yield {"calidadnet": url_cn, "whatsapp": url_wa, "base": base}
    s1.should_exit = s2.should_exit = True
    os.environ.clear()
    os.environ.update(previo)
    adaptador._cliente = None


@pytest.fixture
def canal_db(tmp_path, monkeypatch):
    monkeypatch.setenv("CANAL_DB", str(tmp_path / "canal.db"))


def token(url: str, scope: str, cliente: str = "agente-ccam", secreto: str = SECRETO_CN) -> httpx.Response:
    return httpx.post(f"{url}/oauth/token", data={"grant_type": "client_credentials", "client_id": cliente,
                                                   "client_secret": secreto, "scope": scope})


# ============================================================ 1. DATO SUCIO (una prueba por tipo de suciedad)
@pytest.mark.parametrize("crudo,limpio", [("08/10/2026", "2026-10-08"), ("2026-10-08", "2026-10-08"),
                                          ("08/10/2026 00:00", "2026-10-08"), ("2026-10-08 00:00:00", "2026-10-08")])
def test_suciedad_1_fechas_en_dos_formatos(crudo, limpio):
    """[CONSIGNA: dato sucio]"""
    assert adaptador.normalizar_fecha(crudo).isoformat() == limpio


@pytest.mark.parametrize("crudo", ["", "N/A", "-", "null", "  n/a ", None])
def test_suciedad_2_nulos_disfrazados(crudo):
    assert adaptador.normalizar_nulo(crudo) is None
    assert adaptador.normalizar_monto(crudo) is None and adaptador.normalizar_fecha(crudo) is None


@pytest.mark.parametrize("crudo,limpio", [("1.234,50", "1234.50"), ("$ 12.000", "12000"), ("850", "850"),
                                          ("$ 3.400,75", "3400.75"), ("15.000,00", "15000.00")])
def test_suciedad_3_montos_como_texto(crudo, limpio):
    assert str(adaptador.normalizar_monto(crudo)) == limpio


def test_suciedad_3_monto_ambiguo_no_pasa():
    with pytest.raises(adaptador.DatoSucio):
        adaptador.normalizar_monto("12,345.67")  # formato anglosajón: no se adivina


@pytest.mark.parametrize("crudo", ["VERSION_SOFTWARE", "Version Software", "version_software", " version-software "])
def test_suciedad_4_mayusculas_inconsistentes(crudo):
    assert adaptador.normalizar_enum(crudo) == "version_software"


@pytest.mark.parametrize("crudo,limpio", [("AB", "abierto"), ("EV", "en_evaluacion"), ("Abierto", "abierto"),
                                          ("VENCIDO", "vencido"), ("EN EVALUACION", "en_evaluacion"), ("ce", "cerrado")])
def test_suciedad_5_estados_en_codigo_o_palabra(crudo, limpio):
    assert adaptador.normalizar_estado(crudo) == limpio


@pytest.mark.parametrize("crudo,limpio", [("S", True), ("SI", True), ("1", True), ("N", False), ("no", False), ("0", False)])
def test_suciedad_6_booleanos_como_texto(crudo, limpio):
    assert adaptador.normalizar_booleano(crudo) is limpio


def test_suciedad_7_texto_mal_codificado():
    assert adaptador.normalizar_texto("Software cromatogrÃ¡fico") == "Software cromatográfico"
    assert adaptador.normalizar_texto("CÃ¡mara de estabilidad 25 Â°C") == "Cámara de estabilidad 25 °C"


@pytest.mark.parametrize("crudo", ["ccam-2026-101 ", "CCAM 2026 101", "CCAM-2026-101"])
def test_suciedad_8_numero_con_espacios_o_minusculas(crudo):
    assert adaptador.normalizar_id(crudo) == "CCAM-2026-101"


def test_suciedad_9_listas_como_texto_con_separador():
    assert adaptador.normalizar_lista("SOP-VS-003 §3.2|SOP-CC-001 §5.4") == ["SOP-VS-003 §3.2", "SOP-CC-001 §5.4"]


def test_los_15_registros_sucios_quedan_iguales_a_la_fuente_limpia():
    """El adaptador reconstruye exactamente los datos limpios de la PE4 a partir de los sucios del legacy."""
    sucios = json.loads((RAIZ / "datos" / "calidadnet_semilla.json").read_text(encoding="utf-8"))["CC"]
    limpios = json.loads((RAIZ / "datos" / "ccam_semilla.json").read_text(encoding="utf-8"))["ccam"]
    for crudo, fuente in zip(sucios, limpios):
        mcp = adaptador.limpiar_ccam(crudo).contrato_mcp()
        assert {k: mcp[k] for k in fuente} == fuente, crudo["NRO_CC"]


def test_dato_irrecuperable_falla_fuerte():
    with pytest.raises(adaptador.DatoSucio):
        adaptador.limpiar_ccam({"NRO_CC": "CCAM-2026-101", "TIPO": "otro", "AREA": "produccion", "SIST_AFECT": "x y",
                                "DESCRIP": "Descripción suficiente.", "EST": "ZZ", "FEC_APERT": "2026-10-01"})


# ============================================================ 2. PERMISOS MÍNIMOS (OAuth2 con scopes)
def test_escritura_con_token_de_solo_lectura_recibe_403(entorno):
    """[CONSIGNA: scope insuficiente]"""
    url = entorno["calidadnet"]
    t = token(url, "lectura").json()["access_token"]
    r = httpx.post(f"{url}/api/v1/cambios/CCAM-2026-110/evaluaciones", headers={"Authorization": f"Bearer {t}"},
                   json={"IMPACTO": "MENOR", "SOLIC": "u_analista_qa", "APROB": "u_jefe_qa"})
    assert r.status_code == 403 and r.json()["error"] == "insufficient_scope"
    assert "insufficient_scope" in r.headers["www-authenticate"]
    denegados = [a for a in adaptador.auditoria() if a["accion"] == "denegado_escritura"]
    assert denegados, "el intento denegado queda en la auditoría del eQMS (H-32)"


def test_lectura_con_token_de_lectura_funciona_y_sin_token_401(entorno):
    url = entorno["calidadnet"]
    t = token(url, "lectura").json()["access_token"]
    assert httpx.get(f"{url}/api/v1/cambios/CCAM-2026-110", headers={"Authorization": f"Bearer {t}"}).json()["RESULT"] == "OK"
    assert httpx.get(f"{url}/api/v1/cambios/CCAM-2026-110").status_code == 401


def test_el_agente_no_puede_pedir_el_scope_firma(entorno):
    """El permiso negado a propósito: la firma electrónica es solo de personas (D-39)."""
    r = token(entorno["calidadnet"], "firma")
    assert r.status_code == 400 and r.json()["error"] == "invalid_scope"
    t = token(entorno["calidadnet"], "escritura").json()["access_token"]
    assert httpx.post(f"{entorno['calidadnet']}/api/v1/cambios/CCAM-2026-110/firma",
                      headers={"Authorization": f"Bearer {t}"}).status_code == 403


def test_credenciales_invalidas_401(entorno):
    assert token(entorno["calidadnet"], "lectura", secreto="otro").status_code == 401


def test_la_herramienta_mcp_usa_el_scope_justo(entorno):
    """Por la puerta del servidor MCP: lectura y escritura funcionan contra el legacy con su scope."""
    assert cliente_mcp.llamar("consultar_ccam", {"id_ccam": "CCAM-2026-113"})["estado"] == "abierto"
    r = cliente_mcp.llamar("registrar_evaluacion", {
        "id_ccam": "CCAM-2026-113", "impacto": "mayor", "requiere_revalidacion": True,
        "fundamento": ["SOP-CC-001 §5.4"], "justificacion": "Prueba de integración con aprobación válida.",
        "solicitado_por": "u_analista_qa", "aprobado_por": "u_jefe_qa"})
    assert r["registrado"] is True and r["estado_borrador"] == "BORRADOR_PENDIENTE_QA"
    ccam = cliente_mcp.llamar("consultar_ccam", {"id_ccam": "CCAM-2026-113"})
    assert ccam["estado"] == "borrador_registrado" and ccam["evaluaciones_registradas"][0]["aprobado_por"] == "u_jefe_qa"


def test_segregacion_tambien_en_el_legacy_y_queda_auditada(entorno):
    with pytest.raises(cliente_mcp.ErrorMCP, match="MISMA PERSONA"):
        cliente_mcp.llamar("registrar_evaluacion", {
            "id_ccam": "CCAM-2026-110", "impacto": "menor", "requiere_revalidacion": False,
            "fundamento": ["SOP-EQ-005 §5.2"], "justificacion": "Prueba de segregación en el sistema legacy.",
            "solicitado_por": "u_jefe_qa", "aprobado_por": "u_jefe_qa"})
    assert any(a["resultado"] == "RECHAZADO" and a["id_ccam"] == "CCAM-2026-110" for a in adaptador.auditoria())


# ============================================================ 3. SISTEMA CAÍDO
def test_sistema_caido_reintenta_con_tope_y_avisa():
    """[CONSIGNA: sistema caído] Puerto sin nadie escuchando: 3 intentos y un error claro, sin colgarse."""
    esperas = []
    c = adaptador.ClienteCalidadNet(url=f"http://127.0.0.1:{_puerto()}", espera=esperas.append)
    with pytest.raises(adaptador.SistemaCaido, match="no respondió después de 3 intentos"):
        c._pedido("GET", "/api/v1/cambios/CCAM-2026-101")
    assert c.intentos_ultimo_pedido == 3 and esperas == [0.5, 1.0], "espera creciente entre intentos, con tope"


def test_sistema_en_mantenimiento_503_tambien_cuenta_como_caido():
    llamadas = []

    def responder(pedido):
        llamadas.append(pedido.url.path)
        return httpx.Response(503, headers={"Retry-After": "60"}, json={"RESULT": "ERROR", "MSG": "mantenimiento"})
    c = adaptador.ClienteCalidadNet(url="http://calidadnet.local", transporte=httpx.MockTransport(responder),
                                    espera=lambda s: None)
    with pytest.raises(adaptador.SistemaCaido, match="HTTP 503"):
        c._pedido("GET", "/api/v1/cambios/CCAM-2026-101")
    assert len(llamadas) == 3


def test_escritura_cortada_despues_de_enviarse_no_se_reintenta():
    llamadas = []

    def responder(pedido):
        llamadas.append(pedido.method)
        raise httpx.ReadTimeout("sin respuesta", request=pedido)
    c = adaptador.ClienteCalidadNet(url="http://calidadnet.local", transporte=httpx.MockTransport(responder),
                                    espera=lambda s: None)
    with pytest.raises(adaptador.SistemaCaido, match="no se sabe si se registró"):
        c._pedido("POST", "/api/v1/cambios/CCAM-2026-101/evaluaciones", json={})
    assert llamadas == ["POST"], "una sola vez: reintentar podría duplicar el registro"
    llamadas.clear()
    with pytest.raises(adaptador.SistemaCaido):
        c._pedido("GET", "/api/v1/cambios/CCAM-2026-101")
    assert len(llamadas) == 3, "una lectura sí se reintenta"


def test_el_agente_avisa_que_no_pudo_sin_romperse(entorno, monkeypatch, buscador_simulado):
    """El agente recibe el error del MCP, no insiste contra el sistema caído y le dice al usuario que no pudo."""
    from src.agente.grafo import construir_agente
    from src.proveedores import ProveedorSimulado
    monkeypatch.setenv("CALIDADNET_URL", f"http://127.0.0.1:{_puerto()}")
    guion = [{"accion": "consultar_ccam", "razon": "Preguntan por un CCAM.", "id_ccam": "CCAM-2026-108"}]
    agente = construir_agente(ProveedorSimulado("guion", guion=guion), InMemorySaver(), buscador=buscador_simulado,
                              herramientas_mcp=cliente_mcp.listar_herramientas())
    r = agente.invoke({"mensajes": [{"rol": "usuario", "texto": "¿Cómo está el CCAM-2026-108?"}],
                       "usuario": "u_analista_qa", "pasos": 0}, {"configurable": {"thread_id": "caido"}})
    assert r["final"]["motivo"] == "error"
    assert "no respondió después de 3 intentos" in r["final"]["respuesta"]
    assert "No pude completar" in r["final"]["respuesta"]
    assert [t["nodo"] for t in r["traza"]] == ["decidir", "ejecutar", "decidir", "responder"]


@pytest.fixture(scope="module")
def buscador_simulado(tmp_path_factory):
    from src.rag.buscar import Buscador
    from src.rag.embeddings import EmbedderSimulado
    from src.rag.ingestar import ingestar
    col = ingestar(RAIZ / "documentos", "A", destino=tmp_path_factory.mktemp("chroma"), embedder=EmbedderSimulado())
    return Buscador("A", coleccion=col, embedder=EmbedderSimulado())


# ============================================================ 4. WEBHOOK SEGURO
def _post(cliente: TestClient, notif: dict, secreto: str = SECRETO_WA):
    cuerpo = json.dumps(notif).encode("utf-8")
    return cliente.post("/webhook", content=cuerpo, headers={"Content-Type": "application/json",
                                                             "X-Hub-Signature-256": whatsapp.firmar(cuerpo, secreto)})


class AgenteQueNoSeDebeLlamar:
    llamadas = 0

    def invoke(self, *a, **k):
        AgenteQueNoSeDebeLlamar.llamadas += 1
        return {"final": {"motivo": "resuelto", "respuesta": "ok"}}


def _app(entorno, agente=None, enviados=None):
    enviados = enviados if enviados is not None else []
    trabajador = Trabajador(crear_agente=lambda: agente or AgenteQueNoSeDebeLlamar(),
                            enviar=lambda tel, txt: enviados.append((tel, txt)) or {"enviado": True})
    return TestClient(crear_app(trabajador, con_trabajador=False)), trabajador, enviados


def test_firma_hmac_invalida_401(entorno, canal_db):
    """[CONSIGNA: firma inválida]"""
    cliente, _, _ = _app(entorno)
    r = _post(cliente, whatsapp.mensaje_ejemplo("hola", ANALISTA, "wamid.FIRMA1"), secreto="otro-secreto")
    assert r.status_code == 401 and r.json()["error"] == "firma_invalida"
    sin_firma = cliente.post("/webhook", content=b"{}", headers={"Content-Type": "application/json"})
    assert sin_firma.status_code == 401
    assert cola.filas() == []


def test_cuerpo_alterado_despues_de_firmar_401(entorno, canal_db):
    cliente, _, _ = _app(entorno)
    cuerpo = json.dumps(whatsapp.mensaje_ejemplo("hola", ANALISTA, "wamid.ALTER1")).encode()
    firma = whatsapp.firmar(cuerpo, SECRETO_WA)
    r = cliente.post("/webhook", content=cuerpo.replace(b"hola", b"chau"), headers={"X-Hub-Signature-256": firma})
    assert r.status_code == 401


def test_evento_de_mas_de_5_minutos_401(entorno, canal_db):
    """[CONSIGNA: evento vencido]"""
    cliente, _, _ = _app(entorno)
    viejo = whatsapp.mensaje_ejemplo("hola", ANALISTA, "wamid.VIEJO1", timestamp=int(time.time()) - 301)
    r = _post(cliente, viejo)
    assert r.status_code == 401 and r.json()["error"] == "evento_vencido"
    assert cola.filas() == []
    al_limite = whatsapp.mensaje_ejemplo("hola", ANALISTA, "wamid.LIMITE1", timestamp=int(time.time()) - 290)
    assert _post(cliente, al_limite).status_code == 200


def test_mismo_event_id_dos_veces_se_procesa_una_sola_vez(entorno, canal_db):
    """[CONSIGNA: evento repetido]"""
    cliente, trabajador, enviados = _app(entorno)
    notif = whatsapp.mensaje_ejemplo("¿Cómo está el CCAM-2026-108?", ANALISTA, "wamid.REPETIDO1")
    r1, r2 = _post(cliente, notif), _post(cliente, notif)
    assert r1.status_code == r2.status_code == 200
    assert r1.json()["eventos"][0]["estado"] == "encolado" and r2.json()["eventos"][0]["estado"] == "duplicado"
    assert trabajador.procesar_pendientes() == 1 and trabajador.procesar_pendientes() == 0
    assert len(enviados) == 1 and len(cola.filas()) == 1


def test_responde_200_rapido_y_procesa_despues_por_la_cola(entorno, canal_db):
    AgenteQueNoSeDebeLlamar.llamadas = 0
    cliente, trabajador, enviados = _app(entorno)
    r = _post(cliente, whatsapp.mensaje_ejemplo("¿Cómo está el CCAM-2026-108?", ANALISTA, "wamid.RAPIDO1"))
    assert r.status_code == 200 and r.json()["ms"] < 500
    assert AgenteQueNoSeDebeLlamar.llamadas == 0, "el webhook no llama al agente dentro del pedido"
    assert cola.filas()[0]["estado"] == "pendiente"
    trabajador.procesar_pendientes()
    assert AgenteQueNoSeDebeLlamar.llamadas == 1 and cola.filas()[0]["estado"] == "respondido"


def test_verificacion_de_suscripcion(entorno, monkeypatch, canal_db):
    monkeypatch.setenv("WHATSAPP_VERIFY_TOKEN", "token-verificacion")
    cliente, _, _ = _app(entorno)
    ok = cliente.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "token-verificacion",
                                         "hub.challenge": "1158201444"})
    assert ok.status_code == 200 and ok.text == "1158201444"
    assert cliente.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "x"}).status_code == 403


def test_numero_no_registrado_no_llega_al_agente(entorno, canal_db):
    AgenteQueNoSeDebeLlamar.llamadas = 0
    cliente, trabajador, enviados = _app(entorno)
    _post(cliente, whatsapp.mensaje_ejemplo("hola", "5491199999999", "wamid.DESCONOCIDO1"))
    trabajador.procesar_pendientes()
    assert AgenteQueNoSeDebeLlamar.llamadas == 0 and "no está registrado" in enviados[0][1]


# ============================================================ 5. CANAL DE PUNTA A PUNTA
def test_mensaje_whatsapp_pasa_por_el_agente_y_vuelve_por_la_api(entorno, canal_db, buscador_simulado):
    """Webhook → cola → trabajador → agente (MCP → adaptador → CalidadNet) → envío al servidor de prueba."""
    from src.agente.grafo import construir_agente
    from src.proveedores import ProveedorSimulado
    guion = [{"accion": "consultar_ccam", "razon": "Preguntan por un CCAM.", "id_ccam": "CCAM-2026-108"},
             {"accion": "responder", "razon": "Ya tengo el estado.",
              "respuesta": "El CCAM-2026-108 está abierto y vence el 2026-12-08."}]
    agente = construir_agente(ProveedorSimulado("guion", guion=guion), InMemorySaver(), buscador=buscador_simulado,
                              herramientas_mcp=cliente_mcp.listar_herramientas())
    trabajador = Trabajador(crear_agente=lambda: agente)  # envío REAL por HTTP al servidor de prueba
    cliente = TestClient(crear_app(trabajador, con_trabajador=False))
    antes = len(servidor_prueba.enviados)
    r = _post(cliente, whatsapp.mensaje_ejemplo("¿Cómo está el CCAM-2026-108?", ANALISTA, "wamid.PUNTA1"))
    assert r.status_code == 200
    assert trabajador.procesar_pendientes() == 1
    enviado = servidor_prueba.enviados[antes]
    assert enviado["cuerpo"]["to"] == ANALISTA and "abierto" in enviado["cuerpo"]["text"]["body"]
    fila = cola.filas()[0]
    assert fila["estado"] == "respondido" and json.loads(fila["detalle"])["usuario"] == "u_analista_qa"
