"""La corrida de la PE3 completa, sin clave ni descargas (embeddings y modelo simulados)."""
import hashlib
import json

from scripts.corrida_pe3 import correr


def test_corrida_pe3_simulada_deja_evidencia_completa(tmp_path):
    carpeta = correr("rag_valido", embeddings_simulados=True, pausa=0, destino=tmp_path / "corrida_pe3")
    for nombre in ("recuperacion.json", "permisos.json", "medicion.json", "medicion.md", "manifiesto.json",
                   "ingesta_A.json", "ingesta_B.json"):
        assert (carpeta / nombre).exists(), nombre
    assert len(list((carpeta / "preguntas").glob("P*.json"))) == 10
    assert len(list((carpeta / "ccam").glob("caso_*.json"))) == 15

    permisos = json.loads((carpeta / "permisos.json").read_text(encoding="utf-8"))
    # Sin permiso: el testigo no llega ni a resultados ni al prompt, en el 100 % de los casos (es el control).
    sin_permiso = [t for t in permisos["testigos"] if not t["tiene_permiso"]]
    assert len(sin_permiso) == 7 and all(t["correcto"] for t in sin_permiso)
    # Con permiso: siempre aparece en los resultados. Si además entra en el top-k del prompt depende del ranking,
    # que con embeddings SIMULADOS (hash, sin semántica) no significa nada: desde el SOP-CC-001 v5 (PE6) el del
    # analista quedó 6.º con k=5. El control positivo real lo miden la corrida PE3 con embeddings reales y el P04 del golden.
    con_permiso = [t for t in permisos["testigos"] if t["tiene_permiso"]]
    assert con_permiso and all(t["en_resultados"] for t in con_permiso)
    assert permisos["usuario_desconocido_recibe"] == 0

    manifiesto = json.loads((carpeta / "manifiesto.json").read_text(encoding="utf-8"))
    assert manifiesto["modo"] == "simulado:rag_valido"
    for nombre, huella in manifiesto["archivos"].items():
        assert hashlib.sha256((carpeta / nombre).read_bytes()).hexdigest() == huella
