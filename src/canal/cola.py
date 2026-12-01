"""Cola de eventos del canal (PE5): SQLite, con control de duplicados por event_id.

POR QUÉ UNA COLA
    El webhook tiene que contestar 200 en milisegundos (Meta reintenta si tarda o falla), y el agente
    tarda segundos: consulta el eQMS, busca en los SOPs y llama al modelo. Entonces el webhook solo
    verifica, ANOTA el evento y contesta; un trabajador aparte lo procesa. Si el trabajador se cae,
    el evento queda en la cola y se retoma; nada se pierde ni se procesa dos veces.

TABLAS
    eventos   un registro por event_id recibido (clave primaria): el segundo intento choca y se descarta
    cola      el trabajo: pendiente → procesando → respondido | error (con intentos y respuesta)

EQUIVALENTE GxP
    El libro de entrada de un sector: cada pedido se registra con número único al llegar, se atiende
    por orden y queda constancia de cómo se resolvió. Un duplicado se reconoce por su número.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

RAIZ = Path(__file__).resolve().parent.parent.parent
_candado = threading.Lock()


def ruta() -> Path:
    return Path(os.getenv("CANAL_DB", str(RAIZ / "datos" / "canal.db")))


def ahora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def conectar() -> sqlite3.Connection:
    r = ruta()
    r.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(r, check_same_thread=False, timeout=10)
    con.row_factory = sqlite3.Row
    con.executescript("""
        CREATE TABLE IF NOT EXISTS eventos (event_id TEXT PRIMARY KEY, recibido_utc TEXT);
        CREATE TABLE IF NOT EXISTS cola (
            id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT UNIQUE, telefono TEXT, texto TEXT,
            estado TEXT, intentos INTEGER DEFAULT 0, creado_utc TEXT, procesado_utc TEXT,
            respuesta TEXT, detalle TEXT);
    """)
    return con


def encolar(event_id: str, telefono: str, texto: str) -> bool:
    """Anota el evento y lo deja pendiente. Devuelve False si el event_id ya había llegado (duplicado)."""
    with _candado:
        con = conectar()
        try:
            with con:
                con.execute("INSERT INTO eventos VALUES (?, ?)", (event_id, ahora()))
                con.execute("INSERT INTO cola (event_id, telefono, texto, estado, creado_utc) VALUES (?,?,?,?,?)",
                            (event_id, telefono, texto, "pendiente", ahora()))
        except sqlite3.IntegrityError:
            return False
        finally:
            con.close()
    return True


def tomar() -> Optional[dict]:
    """Toma el pendiente más viejo y lo marca procesando (un solo trabajador lo agarra)."""
    with _candado:
        con = conectar()
        try:
            fila = con.execute("SELECT * FROM cola WHERE estado = 'pendiente' ORDER BY id LIMIT 1").fetchone()
            if not fila:
                return None
            with con:
                con.execute("UPDATE cola SET estado = 'procesando', intentos = intentos + 1 WHERE id = ?", (fila["id"],))
            return {**dict(fila), "intentos": fila["intentos"] + 1}
        finally:
            con.close()


def cerrar(id_cola: int, estado: str, respuesta: Optional[str] = None, detalle: Optional[dict] = None) -> None:
    with _candado:
        con = conectar()
        with con:
            con.execute("UPDATE cola SET estado = ?, procesado_utc = ?, respuesta = ?, detalle = ? WHERE id = ?",
                        (estado, ahora(), respuesta, json.dumps(detalle or {}, ensure_ascii=False), id_cola))
        con.close()


def filas() -> list[dict]:
    con = conectar()
    try:
        return [dict(f) for f in con.execute("SELECT * FROM cola ORDER BY id")]
    finally:
        con.close()


def huella(texto: str) -> str:
    """Para los logs: el texto del mensaje no se guarda en claro (regla 6 del proyecto)."""
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()[:16]
