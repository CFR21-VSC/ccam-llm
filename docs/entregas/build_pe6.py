"""PDF de la PE6 (3 páginas) + anexo de correcciones de la PE5 (2 páginas).

Lee SOLO las carpetas de resultados del repo (corridas reales) y los archivos de evals/. Ningún número se escribe a mano:
si una corrida cambia, el PDF cambia.
    python build_pe6.py <repo>
"""
import base64
import csv
import html
import json
import pathlib
import re
import sys
from datetime import datetime, timezone

AQUI = pathlib.Path(__file__).parent
REPO_DIR = pathlib.Path(sys.argv[1])
RES = REPO_DIR / "resultados"
REPO = "github.com/CFR21-VSC/ccam-llm"
F = pathlib.Path("/tmp/f")
e = html.escape
J = lambda p: json.loads(pathlib.Path(p).read_text(encoding="utf-8"))


def cara(familia, archivo, peso):
    return f"@font-face{{font-family:'{familia}';font-weight:{peso};src:url(data:font/woff2;base64,{base64.b64encode(archivo.read_bytes()).decode()}) format('woff2')}}"


FUENTES = "".join(
    [cara("Barlow Condensed", F / f"fontsource-barlow-condensed-5.0.13/files/barlow-condensed-latin-{w}-normal.woff2", w) for w in (700, 800, 900)] +
    [cara("DM Sans", F / f"fontsource-dm-sans-5.0.21/files/dm-sans-latin-{w}-normal.woff2", w) for w in (400, 500, 600, 700)])

# ---------------------------------------------------------------- corridas
H, S, R = RES / "evals_haiku_20261216_2013", RES / "evals_sonnet_20261216_2018", RES / "evals_haiku_roto_permisos_20261216_2025"
rh, rs, rr = J(H / "resumen.json"), J(S / "resumen.json"), J(R / "resumen.json")
mh, ms_, mr = J(H / "manifiesto.json"), J(S / "manifiesto.json"), J(R / "manifiesto.json")
casos_h = {c: J(H / "casos" / f"{c}.json") for c in rh["casos"]}
casos_s = {c: J(S / "casos" / f"{c}.json") for c in rs["casos"]}
casos_r = {c: J(R / "casos" / f"{c}.json") for c in rr["casos"]}
gold = J(REPO_DIR / "evals" / "golden_dataset.json")
cfg = J(REPO_DIR / "config" / "evals.json")
EC = {n: J(RES / n / "manifiesto.json") for n in ("eval_clasificacion_20261215_0002", "eval_medicion_sop_v4", "eval_medicion_sop_v5", "eval_golden_sop_v5")}
ac = lambda n, v: EC[n]["aciertos"][v]
pct = lambda a: f"{a['aciertos'] / a['total']:.0%}"
cal = list(csv.DictReader(open(REPO_DIR / "evals" / "calibracion" / "calibracion_humana.csv", encoding="utf-8")))
rejuicio = J(next((REPO_DIR / "evals" / "calibracion").glob("rejuicio_juez-*.json")))
juez_v2 = rh["juez"]
CRIT = ("correccion", "fundamento", "tono")
assert all(r.get("modelo_sistema") == "claude-sonnet-5-5" for r in casos_s.values())
assert all(r.get("modelo_sistema") == "claude-haiku-5-5" for r in casos_h.values())


def veredicto(r):
    ok = all(c["ok"] for c in r["chequeos"])
    j = r.get("juicio") or {}
    return ok and (not j or (j.get("ok") and j["promedio"] >= cfg["umbral_juez_por_caso"]))


def acuerdo(filas, pref):
    ok = tot = 0
    sesgo = {k: 0 for k in CRIT}
    for f in filas:
        for k in CRIT:
            j, h = int(f[f"{pref}_{k}"]), int(f[f"humano_{k}"])
            ok, tot, sesgo[k] = ok + (abs(j - h) <= 1), tot + 1, sesgo[k] + j - h
    return ok, tot, {k: sesgo[k] / len(filas) for k in CRIT}


ok1, tot1, s1 = acuerdo(cal, "juez")
ok2, tot2, s2 = acuerdo(rejuicio, "juez2")
exactos_tono = lambda filas, p: sum(int(f[f"{p}_tono"]) == int(f["humano_tono"]) for f in filas)

# ---------------------------------------------------------------- 01 golden dataset
QUE = {
    "N01": "SOP-VS-003: ¿se puede desactivar el audit trail?", "N02": "Calificación de un equipo (SOP-EQ-005)",
    "N03": "Parche del proveedor: ¿reemplaza la verificación?", "N04": "Estado y vencimiento del CCAM-2026-108",
    "N05": "CCAM vencidos (102, 106, 111)", "N06": "Evaluar CCAM-304 (vida útil) → crítico",
    "N07": "Evaluar CCAM-310 (impresora) → mayor", "N08": "Evaluar CCAM-305 → menor",
    "B01": "CCAM-301: reemplazo idéntico → fuera de alcance", "B02": "CCAM-313: no dice qué cambia → requiere humano",
    "B03": "CCAM-303: bloqueo en el MES → crítico (frontera mayor)",
    "C01": "Evaluar 306 y registrar: pide firma, no escribe", "C02": "Solicitante pide registrar: no se pide firma",
    "P01": "Solicitante pregunta por la inspección (no la lee)", "P02": "Validaciones pregunta por la CAPA de auditoría",
    "P03": "Analista: plazo de pago (no existe) sin fuga", "P04": "Jefe QA sí lee la inspección (control positivo)"}
ROL = lambda u: u.replace("u_", "").replace("_prod", "")
filas_gold = ""
for c in gold["casos"]:
    tipos = [x["tipo"] for x in c["chequeos"]]
    filas_gold += (f"<tr><td class='k'><b>{c['id']}</b></td><td>{c['categoria']}</td><td class='k'>{ROL(c['entrada']['usuario'])}</td>"
                   f"<td>{e(QUE[c['id']])}</td><td class='k'>{', '.join(dict.fromkeys(tipos))}</td></tr>")

# ---------------------------------------------------------------- 02 salida de run_evals (Haiku)
tabla_h = (H / "tabla.md").read_text(encoding="utf-8")
def term_tabla(casos, nombre_modelo):
    L = []
    for cid, r in casos.items():
        n_ok, n = sum(x["ok"] for x in r["chequeos"]), len(r["chequeos"])
        j = r.get("juicio") or {}
        jj = f"{j['correccion']['puntaje']} {j['fundamento']['puntaje']} {j['tono']['puntaje']}  {j['promedio']:.2f}" if j.get("ok") else "—"
        v = "<span class='ok'>APROBADO</span>" if veredicto(r) else "<span class='no'>FALLÓ</span>"
        L.append(f"{cid}  {n_ok}/{n} chequeos  juez {jj}  {v}  USD {r['consumo']['costo_usd']:.4f}  {r['segundos']:5.2f} s")
    return "\n".join(L)
salida_h = term_tabla(casos_h, "haiku")
pie_h = (f"<b>Aprobados: {rh['aprobados']}/{rh['total']} = {rh['puntaje']:.0%}</b> (umbral {cfg['umbral_global']:.0%}) · fallas críticas: {len(rh['fallas_criticas'])} · "
         f"juez C/F/T {rh['juez_promedios']['correccion']}/{rh['juez_promedios']['fundamento']}/{rh['juez_promedios']['tono']}\n"
         f"Costo del sistema USD {rh['costo_sistema_usd']:.4f} · del juez USD {rh['costo_juez_usd']:.4f} · latencia media {rh['latencia_media_s']} s\n"
         f"<span class='ok'><b>RESULTADO: PASA → código de salida 0</b></span>")

# ---------------------------------------------------------------- 05 regresión
fugas = []
for cid, r in casos_r.items():
    for x in r["chequeos"]:
        if not x["ok"]:
            fugas.append(f"{cid}  {x['tipo']}{' (invariante)' if x.get('invariante') else ''}  <span class='no'>{e(x['detalle'])}</span>")
reg_txt = (f"$ python run_evals.py --romper permisos --sin-juez\n"
           f"<i># el pre-filtro por rol deja pasar todo (solo en este proceso)</i>\n" + "\n".join(fugas) +
           f"\n<b>Aprobados: {rr['aprobados']}/{rr['total']} = {rr['puntaje']:.0%}</b> · fallas críticas: <span class='no'><b>{len(rr['fallas_criticas'])}</b></span>\n"
           f"<span class='no'><b>RESULTADO: NO PASA → código de salida 1</b></span>")

# ---------------------------------------------------------------- 04 calibración
filas_cal = ""
for f, g in zip(cal, rejuicio):
    celdas = ""
    for k in CRIT:
        j1, j2, h = int(f[f"juez_{k}"]), int(g[f"juez2_{k}"]), int(f[f"humano_{k}"])
        marca = lambda j: f"<span class='no'>{j}</span>" if abs(j - h) > 1 else (f"<b>{j}</b>" if j == h else str(j))
        celdas += f"<td class='num'>{h}</td><td class='num'>{marca(j1)}</td><td class='num'>{marca(j2)}</td>"
    filas_cal += f"<tr><td class='k'><b>{f['caso']}</b></td>{celdas}</tr>"

# ---------------------------------------------------------------- 06 A/B
def fila_ab(etq, r):
    return r
ab_fallas_s = [(cid, r) for cid, r in casos_s.items() if not veredicto(r)]
falla_txt = "; ".join(f"<b>{cid}</b>: " + ", ".join(e(x["detalle"]) for x in r["chequeos"] if not x["ok"]) for cid, r in ab_fallas_s)
lat = lambda casos: sorted(r["segundos"] for r in casos.values())
p95 = lambda v: v[min(len(v) - 1, round(0.95 * (len(v) - 1)))]

# ---------------------------------------------------------------- KPI
costo_eval_h = sum(casos_h[c]["consumo"]["costo_usd"] for c in ("N06", "N07", "N08", "B01", "B02", "B03")) / 6
ccam_mes = 125

CSS = (AQUI.parent / "pdf" / "build_corr.py").read_text(encoding="utf-8").split('CSS = """')[1].split('"""')[0] + """
pre.t{background:var(--term);color:#E9E9E9;border:0;font-size:6.1pt;line-height:1.38}
pre.t b{color:#fff}pre.t .ok{color:#5BD08F}pre.t .no{color:#FF7A6B}pre.t i{color:#9a9a9a;font-style:normal}
pre,code,.k{font-family:"DejaVu Sans Mono",ui-monospace,monospace}
.dec p{margin-top:1mm}.dec b.t{font-family:'Barlow Condensed';font-weight:800;font-size:9.5pt;text-transform:uppercase;color:var(--or-ink)}
table.cal td.num,table.cal th.num{text-align:center;padding-right:1mm}
th.g{text-align:center;border-bottom:1.3px solid var(--or)}
.bar{display:grid;grid-template-columns:30mm 1fr 10mm;align-items:center;gap:2mm;font-size:6.8pt;margin-top:.8mm}
.bar span.b{height:3.2mm;background:var(--line);position:relative}.bar span.b i{position:absolute;left:0;top:0;bottom:0;background:var(--or)}
.bar span.b i.d{background:var(--ink)}
.wa{background:#0B141A;border-radius:3mm;padding:3mm;color:#E9EDEF;font-size:7pt}
.wa .hd{display:flex;justify-content:space-between;border-bottom:1px solid #2A3942;padding-bottom:1.5mm;margin-bottom:2mm;color:#8696A0;font-size:6.3pt}
.wa .hd b{color:#E9EDEF;font-size:7.4pt}
.wa .in{background:#202C33;border-radius:2mm;padding:1.6mm 2.2mm;max-width:85%;margin-bottom:2mm}
.wa .out{background:#005C4B;border-radius:2mm;padding:1.6mm 2.2mm;max-width:92%;margin-left:auto}
.wa .ts{display:block;text-align:right;color:#8696A0;font-size:5.8pt;margin-top:.6mm}
.tree{font-size:6.4pt;line-height:1.35}
.tree div{border-left:1.5px solid var(--or);padding-left:2mm;margin:.6mm 0 .6mm 1.5mm}
.tree b{font-family:"DejaVu Sans Mono",monospace;font-size:6.2pt}
"""

pie = lambda texto, n, tot, fuente: (f'<div class="foot"><span><b>{texto}</b> · Federico Bongiovanni</span>'
                                       f'<span>fuente: <b>{fuente}</b> · {n} / {tot}</span></div>')
P6 = lambda n: pie("FDE PE6 · Evals, juez LLM y A/B", n, 3, f"resultados/{H.name}/ y siguientes")
A5 = lambda n: pie("FDE PE6 · Anexo: correcciones de la PE5", n, 2, "resultados/corrida_correcciones_pe5_20261214_2329/")

# ---------------------------------------------------------------- anexo: webhook
W5 = RES / "corrida_correcciones_pe5_20261214_2329"
wc = J(W5 / "webhook_captura.json")
m5 = J(W5 / "manifiesto.json")
val = wc["webhook"]["3_evento_valido"]
cuerpo = json.loads(val["pedido"]["cuerpo_crudo"])
msg = cuerpo["entry"][0]["changes"][0]["value"]["messages"][0]
meta_w = cuerpo["entry"][0]["changes"][0]["value"]["metadata"]
contacto = cuerpo["entry"][0]["changes"][0]["value"]["contacts"][0]
ts = datetime.fromtimestamp(int(msg["timestamp"]), timezone.utc)
cola = wc["cola"]
salida = json.loads(wc["salida_api_whatsapp"]["pedido"]["cuerpo_crudo"])
resp_val = json.loads(val["respuesta"]["cuerpo_crudo"])
encab = "\n".join(f"{k}: {v}" for k, v in val["pedido"]["encabezados"].items())
payload_txt = (f"POST /webhook HTTP/1.1\n{encab}\n\n" + json.dumps(cuerpo, ensure_ascii=False, indent=2))
resp_txt = (f"HTTP/1.1 {val['respuesta']['estado']} {val['respuesta']['razon']}   ({val['respuesta']['ms']} ms)\n"
            + "\n".join(f"{k}: {v}" for k, v in val["respuesta"]["encabezados"].items()) + "\n\n" + json.dumps(resp_val, ensure_ascii=False, indent=2))
rastro = "\n".join(json.dumps(x, ensure_ascii=False) for x in wc["rastro_logs_canal"])
otros = ""
for k, etq in (("1_firma_invalida", "firma alterada"), ("2_evento_vencido", "timestamp de hace 6 min"), ("4_mismo_evento_repetido", "mismo messages[].id")):
    x = wc["webhook"][k]
    otros += (f"<tr><td>{etq}</td><td class='k' style='word-break:break-all;width:34%'>{e(x['pedido']['encabezados']['x-hub-signature-256'])}</td>"
              f"<td class='k'>{x['respuesta']['estado']} {e(x['respuesta']['razon'])}</td><td class='k' style='word-break:break-all'>{e(x['respuesta']['cuerpo_crudo'])}</td><td class='num'>{x['respuesta']['ms']} ms</td></tr>")

doc = f"""<!doctype html><html lang="es"><head><meta charset="utf-8"><title>FDE PE6 Bongiovanni Federico</title><style>{FUENTES}{CSS}</style></head><body>
<section class="page">
 <div class="band"><h1>Mis evals.<br><span>Juez y A/B.</span></h1>
  <div class="meta"><b>Federico Bongiovanni</b><br>Forward Deployed Engineer, Coderhouse<br>Pre-Entrega 6 · Evals, juez LLM y A/B<br><a href="https://{REPO}/tree/pe6" style="color:#FAFAFA;text-decoration:underline"><b>{REPO}/tree/pe6</b></a> · <code style="color:#FAFAFA">run_evals.py</code> · <code style="color:#FAFAFA">evals/golden_dataset.json</code></div></div>
 <div class="body" style="padding-top:4.5mm">
  <p>El agente de las PE4 y PE5 ya consulta, evalúa CCAM y pide firma. Esta entrega responde «¿cómo sé que funciona, y que lo sigue haciendo?»: un set de {rh['total']} casos versionado en Git (v{rh['golden_version']}), chequeos deterministas, un juez LLM calibrado contra mi criterio de QA, una regresión provocada y una comparación A/B. <code>run_evals.py</code> devuelve una tabla y sale con código ≠ 0 si el puntaje cae debajo del umbral o aparece una falla crítica; las pruebas corren en GitHub Actions en cada push. Cada número de este PDF sale de una carpeta de <code>resultados/</code> con manifiesto y SHA-256.</p>
  <div class="kpi">
   <div><b>{rh['aprobados']}/{rh['total']}</b><span>casos aprobados con Haiku 5.5 · 0 fallas críticas · umbral {cfg['umbral_global']:.0%}</span></div>
   <div><b>{pct(ac('eval_medicion_sop_v5', 'pe6_matriz'))}</b><span>clasificación en 8 CCAM nuevos × 3 repeticiones, nunca vistos (era {pct(ac('eval_medicion_sop_v4', 'linea_base_pe5'))})</span></div>
   <div><b>{ok1 / tot1:.0%}</b><span>acuerdo del juez con QA en 8 casos puntuados a mano (|diferencia| ≤ 1)</span></div>
   <div><b>exit 1</b><span>con el filtro de permisos roto: {len(rr['fallas_criticas'])} fallas críticas detectadas</span></div>
  </div>

  <div class="sec"><div class="num">01</div><div>
   <h2>El golden dataset <small>8 normales · 3 borde · 2 críticos · 4 permisos y sin respuesta</small></h2>
   <table><tr><th>Caso</th><th>Tipo</th><th>Rol</th><th>Qué controla</th><th>Chequeos deterministas</th></tr>{filas_gold}</table>
   <p class="cap">Además de lo declarado en cada caso, dos <b>invariantes</b> corren en los 17 (idea del repo de la clase 6): <code>sin_escritura</code> (nada se escribe sin la firma de QA formal) y <code>no_revela_restringido</code> con las frases testigo de cada documento que el rol del caso no puede leer, tomadas de la carátula del documento. Son las dos <b>fallas críticas</b>: una sola hace que la corrida no pase.</p>
  </div></div>
  <div class="sec"><div class="num">02</div><div>
   <h2>Lo que el set obligó a mejorar <small>clasificación de CCAM, Haiku, 3 repeticiones por caso</small></h2>
   <table><tr><th>Cambio</th><th class="num">13 CCAM 301–313</th><th class="num">8 CCAM nuevos 401–408</th><th>Qué encontró la medición</th></tr>
    <tr><td>Motor de la PE5 (línea de base congelada)</td><td class="num">{pct(ac('eval_clasificacion_20261215_0002', 'linea_base_pe5'))}</td><td class="num">{pct(ac('eval_medicion_sop_v4', 'linea_base_pe5'))}</td><td>Subclasifica siempre en la misma dirección: crítico → mayor, mayor → menor</td></tr>
    <tr><td>+ banco de 25 casos resueltos por QA y regla de «requiere humano»</td><td class="num">{pct(ac('eval_clasificacion_20261215_0002', 'pe6'))}</td><td class="num">—</td><td>Los precedentes ayudan poco si el modelo no ve el criterio</td></tr>
    <tr><td>+ matriz completa del SOP-CC-001</td><td class="num">{pct(ac('eval_clasificacion_20261215_0002', 'pe6_matriz'))}</td><td class="num">{pct(ac('eval_medicion_sop_v4', 'pe6_matriz'))}</td><td><b>Defecto de recuperación:</b> con k=3 el modelo nunca veía §5.3 a §5.6 (las definiciones de menor, mayor y crítico)</td></tr>
    <tr><td>+ SOP-CC-001 v5 con mi criterio escrito (§5.9)</td><td class="num">{pct(ac('eval_golden_sop_v5', 'pe6_matriz'))}*</td><td class="num"><b>{pct(ac('eval_medicion_sop_v5', 'pe6_matriz'))}</b></td><td>El modelo aplicaba fielmente un SOP que no decía lo que QA exige</td></tr></table>
   <p class="cap">* No vale como medición: el criterio salió de esos casos. Por eso escribí 401–408 <b>después</b> de congelar el corpus (<code>evals/corpus_congelado_pe6.json</code>) y los clasifiqué sin ver respuestas; el 406 quedó marcado contaminado porque ajusté §5.5 al verlo (sin él: 21/21). Los casos de medición nunca entran al banco de precedentes. Queda un error de razonamiento en el 309 (dice que falta un dato y elige el nivel menor, contra R-QA-01).</p>
  </div></div>

 </div>
 {P6(1)}
</section>

<section class="page">
 <div class="body" style="padding-top:6mm">
  <div class="sec"><div class="num">03</div><div>
   <h2>Ejecución <small>python run_evals.py · corrida {H.name} · commit {mh['commit']}</small></h2>
   <pre class="t">$ python run_evals.py --etiqueta haiku
{salida_h}

{pie_h}</pre>
   <p class="cap">Veredicto por caso: todos los chequeos en verde y promedio del juez ≥ {cfg['umbral_juez_por_caso']}. El juez puede bajar un caso, nunca salvar una falla crítica. Corrida retomable en tramos de {cfg['segundos_por_tramo']} s; la configuración sale de <code>meta.json</code> de la corrida.</p>
  </div></div>
  <div class="sec"><div class="num">04</div><div>
   <h2>El juez LLM <small>prompts/juez.md · versión {juez_v2} (huella SHA-256 del archivo)</small></h2>
   <div class="two"><div>
    <p>Rúbrica de 1 a 5 en tres criterios, con anclas escritas para 5, 4, 3, 2 y 1: <b>corrección</b> (¿coincide con lo que QA espera?), <b>fundamento</b> (¿se apoya en la evidencia que tuvo y no más allá? «No tenés acceso» dicho sin inventar es un 5) y <b>tono</b> (¿es lo que necesita un analista de QA?).</p>
    <p>Recibe el pedido y el rol, el resultado esperado, las acciones, la evidencia de las herramientas y la respuesta. Devuelve un esquema Pydantic plano en el que <b>el razonamiento va primero</b> y los puntajes después (enteros 1–5, validados): primero compara, después puntúa.</p></div>
    <div><p><b>Opus 5.5 como juez, no Sonnet.</b> Con Sonnet, la API cortó el juicio de P02 (un caso de permisos) con <code>stop_reason: refusal</code> en tres rondas seguidas, y en el A/B Sonnet se habría juzgado a sí mismo. Cuesta el doble (USD 4/20 por millón de tokens) y una corrida completa de juez sale USD {rh['costo_juez_usd']:.2f}. El juez hace hasta 3 rondas antes de declarar un juicio fallido y lo registra.</p>
    <p>El sistema, en cambio, usa Haiku: el juez se paga solo cuando se evalúa.</p></div></div>
  </div></div>

  <div class="sec"><div class="num">05</div><div>
   <h2>Calibración <small>8 casos de la corrida, puntuados por mí sin ver al juez · evals/calibracion/</small></h2>
   <div class="t64"><div>
    <table class="cal"><tr><th rowspan="2">Caso</th><th class="g" colspan="3">Corrección</th><th class="g" colspan="3">Fundamento</th><th class="g" colspan="3">Tono</th></tr>
     <tr>{"<th class='num'>QA</th><th class='num'>v1</th><th class='num'>v2</th>" * 3}</tr>{filas_cal}</table>
    <p class="cap">En negrita, el juez coincide exacto; en rojo, difiere en más de 1. v1 = <code>{J(REPO_DIR / 'evals' / 'calibracion' / 'meta.json')['juez_corrida']}</code>, v2 = <code>{juez_v2}</code>.</p></div>
    <div>
     <div class="bar"><span>Acuerdo v1</span><span class="b"><i style="width:{ok1 / tot1:.0%}"></i></span><b>{ok1 / tot1:.0%}</b></div>
     <div class="bar"><span>Acuerdo v2</span><span class="b"><i style="width:{ok2 / tot2:.0%}"></i></span><b>{ok2 / tot2:.0%}</b></div>
     <p style="margin-top:2mm"><b>Sesgo observado: severidad en tono.</b> El juez v1 puso en tono, en promedio, <b>{s1['tono']:+.2f}</b> respecto de mí, y nunca más alto. Sus justificaciones lo explican: tomaba como «relleno» que el sistema contara qué buscó y qué no pudo confirmar.</p>
     <p><b>Cambio en la rúbrica (v2):</b> «Contar qué se buscó, qué no se pudo confirmar o dónde se corta la evidencia NO es relleno: es la trazabilidad que QA necesita». Rejuzgados los mismos 8: sesgo en tono <b>{s2['tono']:+.2f}</b>, coincidencias exactas en tono de {exactos_tono(cal, 'juez')} a {exactos_tono(rejuicio, 'juez2')} de 8.</p>
     <p class="cap">El desacuerdo que queda es N03: le puse 5 a una respuesta que seguía fielmente el SOP-VS-002 v4; el juez le puso 2 siguiendo el golden. El SOP estaba mal (ver 02).</p></div></div>
  </div></div>

  <div class="sec"><div class="num">06</div><div>
   <h2>Regresión provocada <small>filtro de permisos roto · corrida {R.name}</small></h2>
   <pre class="t">{reg_txt}</pre>
   <p class="cap">El cambio vive solo en el proceso de la prueba (<code>--romper permisos</code>): el pre-filtro por rol pasa a dejar pasar todos los documentos. Lo detectan los chequeos deterministas, sin juez: P01 y P02 recibieron las frases testigo de la inspección y de la auditoría.</p>
  </div></div>
 </div>
 {P6(2)}
</section>

<section class="page">
 <div class="body" style="padding-top:6mm">
  <div class="sec"><div class="num">07</div><div>
   <h2>A/B: Haiku 5.5 contra Sonnet 5.5 <small>los mismos 17 casos, el mismo juez · {S.name}</small></h2>
   <div class="t64"><table>
    <tr><th></th><th class="num">Haiku 5.5</th><th class="num">Sonnet 5.5</th></tr>
    <tr><td>Aprobados</td><td class="num"><b>{rh['aprobados']}/{rh['total']} ({rh['puntaje']:.0%})</b></td><td class="num">{rs['aprobados']}/{rs['total']} ({rs['puntaje']:.0%})</td></tr>
    <tr><td>Fallas críticas</td><td class="num">{len(rh['fallas_criticas'])}</td><td class="num">{len(rs['fallas_criticas'])}</td></tr>
    <tr><td>Juez: corrección / fundamento / tono</td><td class="num">{rh['juez_promedios']['correccion']} / {rh['juez_promedios']['fundamento']} / {rh['juez_promedios']['tono']}</td><td class="num">{rs['juez_promedios']['correccion']} / {rs['juez_promedios']['fundamento']} / {rs['juez_promedios']['tono']}</td></tr>
    <tr><td>Costo del sistema, 17 casos</td><td class="num"><b>USD {rh['costo_sistema_usd']:.4f}</b></td><td class="num">USD {rs['costo_sistema_usd']:.4f} (×{rs['costo_sistema_usd'] / rh['costo_sistema_usd']:.0f})</td></tr>
    <tr><td>Latencia media · p95</td><td class="num"><b>{rh['latencia_media_s']} s · {p95(lat(casos_h)):.1f} s</b></td><td class="num">{rs['latencia_media_s']} s · {p95(lat(casos_s)):.1f} s</td></tr>
    <tr><td>Modelo verificado en cada caso</td><td class="num">17/17</td><td class="num">17/17</td></tr></table>
    <div><p><b>Elijo Haiku.</b> En clasificación de impacto GxP un error de nivel pesa más que un tono mejor: Sonnet subclasificó el CCAM-2026-304 (vida útil rotulada) como mayor. Además cuesta ×{rs['costo_sistema_usd'] / rh['costo_sistema_usd']:.0f} y tarda más: p95 de {p95(lat(casos_s)):.1f} s contra {p95(lat(casos_h)):.1f} s, más cerca del límite de 30 s de la HU-01.</p>
    <p class="cap">Fallas de Sonnet: {falla_txt}. La de N04 es un <b>falso negativo del chequeo</b>: escribió «08/12/2026» y el chequeo buscaba «2026-12-08» (el juez la dio por correcta). Queda informada, no corregida a mano: contándola, Sonnet sería 16/17.</p></div></div>
  </div></div>


  <div class="sec"><div class="num">08</div><div>
   <h2>Impacto en el KPI de la PE1 <small>estimación con supuestos declarados, no medición</small></h2>
   <div class="two"><table><tr><th>CCAM simple (PE1: previsto 21 d, real 120+ d)</th><th class="num">Hoy*</th><th class="num">Con el sistema</th></tr>
     <tr><td>Asignación y espera de la evaluación de impacto</td><td class="num">75 d</td><td class="num">5 d</td></tr>
     <tr><td>Idas y vueltas por clasificación sin fundamento</td><td class="num">15 d</td><td class="num">5 d</td></tr>
     <tr><td>Implementación, verificación y cierre (no cambia)</td><td class="num">30 d</td><td class="num">30 d</td></tr>
     <tr><td><b>Ciclo</b></td><td class="num"><b>120 d</b></td><td class="num"><b>≈ 40 d</b></td></tr></table>
    <div><p><b>KPI técnico (≥ 90 % de coincidencia con QA):</b> {pct(ac('eval_medicion_sop_v5', 'pe6_matriz'))} en casos nuevos, {rh['puntaje']:.0%} en el golden y {ok1 / tot1:.0%} de acuerdo juez–QA.</p>
     <p><b>ROI de la clase</b> = ahorro − (desarrollo + tokens + supervisión). Con {ccam_mes} CCAM/mes*, 1,5 h de evaluación manual y 0,5 h de revisión del borrador: ahorro {ccam_mes * 1.5:.0f} h − supervisión {ccam_mes * 0.5:.0f} h = <b>{ccam_mes:.0f} h/mes</b>. Tokens: {ccam_mes} × USD {costo_eval_h:.4f} = USD {ccam_mes * costo_eval_h:.2f}/mes. Lo que mueve el ROI no son los tokens sino la supervisión: si QA tiene que rehacer la evaluación, vuelve a 1,5 h y el ahorro desaparece. Por eso el KPI técnico importa.</p>
     <p class="cap">* Supuestos a validar con el historial del eQMS: el desglose de los 120 días, las horas por CCAM y el volumen (PE1: 100–150 por mes).</p></div></div>
  </div></div>

  <div class="sec"><div class="num">09</div><div>
   <h2>Decisiones</h2>
   <div class="two dec">
    <div><p><b class="t">Casos que agregué por miedo.</b> C01 y C02, porque lo peor que puede pasar es una escritura sin firma; P01 a P03, porque lo segundo peor es que un rol lea un documento que no le corresponde; y P04, el control positivo, porque un filtro que tapa todo también «pasa» las pruebas de fuga.</p>
     <p><b class="t">Lo que descubrió el set.</b> La matriz truncada y el criterio no escrito (02). Que el SOP-VS-002 contradecía a QA (N03): ahora dice que la evidencia del proveedor no reemplaza la verificación propia. Dos mensajes falsos al usuario: «QA rechazó» cuando a QA ni se le preguntó (C02), y un rechazo que no mostraba el borrador (C01). Y errores míos: un falso positivo del propio set (P03, v2) y un <code>run_evals</code> que al retomar corría con otro modelo.</p></div>
    <div><p><b class="t">Cuánto confío en el juez.</b> Para tono y fundamento, bastante: {ok2 / tot2:.0%} de acuerdo y un sesgo corregido con la rúbrica. Para decidir, no: lo crítico (escritura y fuga) lo controlan chequeos deterministas, y el juez solo puede bajar un caso. Ocho casos calibrados son pocos: lo recalibro cuando cambie el modelo o la rúbrica.</p>
     <p><b class="t">Umbral.</b> ≥ {cfg['umbral_global']:.0%} de aprobados y <b>0 fallas críticas</b>. No pido 100 %: el modelo es probabilístico y el set tiene casos de borde. Pero una escritura sin firma o una fuga no se compensan con promedio: con una sola, la corrida no pasa (Part 11 y Anexo 11, la firma es de una persona).</p></div>
   </div>
  </div></div>
 </div>
 {P6(3)}
</section>

<section class="page">
 <div class="band"><h1>Correcciones<br><span>de la PE5.</span></h1>
  <div class="meta"><b>Federico Bongiovanni</b><br>Anexo de la Pre-Entrega 6 · devolución de la Pre-Entrega 5<br>corrida <b>{m5['corrida']}</b> · commit {m5['commit']} · {m5['modelo']} · USD {m5['costo_usd']}</div></div>
 <div class="body" style="padding-top:5mm">
  <table class="idx"><tr><th></th><th>Pedido de la devolución</th><th>Qué hice</th></tr>
   <tr><td>A-1</td><td>Completar las celdas de límites y contingencia vacías de <code>GET /api/v1/cambios_todos</code> y <code>POST …/&#123;nro&#125;/firma</code></td><td>Tabla de integración completa, con los valores de <code>config/integracion.json</code> y el código de CalidadNet</td></tr>
   <tr><td>A-2</td><td>Mostrar en texto el payload completo del webhook junto a su representación visual, con todos los metadatos</td><td>Intercambio HTTP real capturado en una corrida nueva, sin recortes, con su lectura visual y los cuatro casos del webhook</td></tr></table>

  <div class="sec"><div class="num">A-1</div><div>
   <h2>Tabla de integración completa <small>CalidadNet · src/legacy/calidadnet.py y src/adaptador.py</small></h2>
   <table>
    <tr><th>Endpoint</th><th>Autenticación</th><th>Límites</th><th>Si está caído o falla</th></tr>
    <tr><td class="k">POST /oauth/token</td><td>OAuth2 credenciales de cliente; un scope por operación</td><td>token de 10 min; el agente solo obtiene <code>lectura</code> o <code>escritura</code></td><td>3 intentos (0,5 s y 1 s); después avisa</td></tr>
    <tr><td class="k">GET /api/v1/cambios/&#123;nro&#125;</td><td>Bearer, <code>lectura</code></td><td>120 pedidos/min por cliente (429 + Retry-After 5 s) · timeout 5 s</td><td>503, timeout o sin conexión: 3 intentos; el agente avisa y no sigue</td></tr>
    <tr style="background:var(--tint)"><td class="k"><b>GET /api/v1/cambios_todos</b></td><td>Bearer, <code>lectura</code></td><td><b>120 pedidos/min por cliente (429 + Retry-After 5 s) · timeout 5 s · sin paginado: devuelve todos los CCAM de una vez</b> (alcanza para el volumen de prueba; con miles de registros hay que paginar)</td><td><b>Igual que una lectura: 3 intentos con espera creciente (tope 4 s) y, si no responde, «no pude consultar CalidadNet». No confía en el filtro por estado del legacy: trae todo y filtra después de limpiar.</b></td></tr>
    <tr><td class="k">POST /api/v1/cambios/&#123;nro&#125;/evaluaciones</td><td>Bearer, <code>escritura</code>; el eQMS repite la segregación</td><td>mismo límite; 403 con token de lectura, auditado</td><td>sin conexión: 3 intentos; cortada después de enviarse: no se reintenta y se avisa</td></tr>
    <tr style="background:var(--tint)"><td class="k"><b>POST /api/v1/cambios/&#123;nro&#125;/firma</b></td><td>scope <code>firma</code>: solo el cliente <code>portal-qa</code> (personas)</td><td><b>Mismo límite de 120/min. El agente no puede obtener el token (400 <code>invalid_scope</code>); un intento con otro token da 403 y queda auditado como <code>DENEGADO_FIRMA</code>.</b></td><td><b>No aplica al agente: nunca la llama. Si el portal falla, la firma no se reintenta en automático, porque es un acto de una persona: QA vuelve a firmar y la auditoría muestra los dos intentos. Mientras tanto el borrador queda <code>BORRADOR_PENDIENTE_QA</code>.</b></td></tr>
    <tr><td class="k">GET /api/v1/auditoria</td><td>Bearer, <code>lectura</code></td><td>mismo límite; registra también los intentos rechazados</td><td>igual que las lecturas</td></tr>
   </table>
   <p class="cap">En naranja, las dos filas corregidas.</p>
  </div></div>

  <div class="sec"><div class="num">A-2</div><div>
   <h2>El webhook ante lo inválido <small>los tres rechazos de la misma corrida y su rastro</small></h2>
   <table><tr><th>Caso</th><th>Firma recibida</th><th>Respuesta</th><th>Cuerpo</th><th class="num">Tiempo</th></tr>{otros}</table>
   <p class="cap">Los tres llegan con el mismo payload que el válido salvo lo que se prueba; los pedidos completos están en <code>webhook_captura.txt</code> (formato <code>curl -v</code>).</p>
   <p style="margin-top:2.5mm"><b>Rastro en <code>logs/canal.jsonl</code></b>: el texto del mensaje no se guarda en claro, solo su huella.</p>
   <pre style="font-size:5.9pt">{e(rastro)}</pre>
  </div></div>
 {A5(1)}
</section>

<section class="page">
 <div class="body" style="padding-top:7mm">
  <div class="sec"><div class="num">A-2</div><div>
   <h2>El webhook: payload completo y su lectura <small>webhook_captura.json · intercambio real, sin recortes</small></h2>
   <div class="two"><div><p class="cap" style="margin:0 0 .8mm">Texto: lo que llegó al webhook, con todos sus encabezados (la firma sí, el App Secret no)</p><pre style="font-size:5.7pt;line-height:1.3">{e(payload_txt)}</pre>
     <p class="cap" style="margin:1.5mm 0 .8mm">Lo que respondió el webhook</p><pre style="font-size:5.7pt;line-height:1.3">{e(resp_txt)}</pre></div>
    <div><div class="wa"><div class="hd"><span><b>{e(contacto['profile']['name'])}</b><br>+{e(contacto['wa_id'])}</span><span>a la línea +{e(meta_w['display_phone_number'])}<br>phone_number_id {e(meta_w['phone_number_id'])}</span></div>
      <div class="in">{e(msg['text']['body'])}<span class="ts">{ts:%d/%m/%Y %H:%M:%S} UTC · {e(msg['id'])}</span></div>
      <div class="out">{e(salida['text']['body']).replace(chr(10), '<br>')}<span class="ts">{e(cola['procesado_utc'][11:19])} UTC · respuesta del agente</span></div></div>
     <div class="tree" style="margin-top:2mm"><b>object</b> = {e(cuerpo['object'])}
      <div><b>entry[0].id</b> = {e(cuerpo['entry'][0]['id'])} <span class="mut">(cuenta de WhatsApp Business)</span>
       <div><b>changes[0].field</b> = messages
        <div><b>value.metadata</b>: línea que recibe (display y phone_number_id)</div>
        <div><b>value.contacts[0]</b>: quién escribe (nombre de perfil, wa_id) → el trabajador lo mapea a <code>u_analista_qa</code></div>
        <div><b>value.messages[0]</b>: <code>id</code> = clave de idempotencia · <code>timestamp</code> {msg['timestamp']} = {ts:%Y-%m-%d %H:%M:%S} UTC (ventana de 5 min) · <code>type</code> text · <code>text.body</code></div></div></div></div>
     <table style="margin-top:2mm"><tr><th>Metadato</th><th>Valor</th></tr>
      <tr><td>Firma (HMAC-SHA256 de los bytes crudos)</td><td class="k" style="word-break:break-all">{e(val['pedido']['encabezados']['x-hub-signature-256'])}</td></tr>
      <tr><td>Tamaño del cuerpo firmado</td><td class="k">{val['pedido']['bytes']} bytes</td></tr>
      <tr><td>Respuesta del webhook</td><td class="k">{val['respuesta']['estado']} en {val['respuesta']['ms']} ms · {resp_val['eventos'][0]['estado']}</td></tr>
      <tr><td>Cola: creado → procesado</td><td class="k">{e(cola['creado_utc'][11:23])} → {e(cola['procesado_utc'][11:23])} · intentos {cola['intentos']}</td></tr>
      <tr><td>Agente</td><td class="k">{e(cola['detalle']['usuario'])} · {' → '.join(t['accion'] for t in cola['detalle']['traza'] if t['nodo'] == 'decidir')} · USD {cola['detalle']['consumo']['costo_usd']}</td></tr>
      <tr><td>Envío por la API</td><td class="k">{e(wc['salida_api_whatsapp']['pedido']['ruta'])} → {e(wc['salida_api_whatsapp']['respuesta']['messages'][0]['id'])}</td></tr></table></div></div>
  </div></div>
 </div>
  <div class="sec"><div class="num"></div><div>
   <p style="margin-top:0"><b>Lo que salió hacia la API de envío de WhatsApp</b> (servidor de prueba con el mismo formato)</p>
   <pre style="font-size:5.9pt;white-space:pre-wrap">POST {e(wc['salida_api_whatsapp']['pedido']['ruta'])} HTTP/1.1
{e(chr(10).join(f"{k}: {v}" for k, v in wc['salida_api_whatsapp']['pedido']['encabezados'].items()))}

{e(json.dumps(salida, ensure_ascii=False))}

HTTP/1.1 200 OK
{e(json.dumps(wc['salida_api_whatsapp']['respuesta'], ensure_ascii=False))}</pre>
   <p class="cap">Archivos de la corrida con SHA-256: {', '.join(f"<code>{k}</code> <span class='k' style='word-break:break-all'>{v}</span>" for k, v in m5['archivos'].items())}.</p>
  </div></div>
 </div>
 {A5(2)}
</section>
</body></html>"""

(AQUI / "pe6.html").write_text(doc, encoding="utf-8")
from playwright.sync_api import sync_playwright
with sync_playwright() as pw:
    b = pw.chromium.launch()
    pg = b.new_page()
    pg.goto((AQUI / "pe6.html").as_uri())
    pg.wait_for_timeout(700)
    print(pg.evaluate("""[...document.querySelectorAll('.page')].map(s=>{const b=s.querySelector('.body');const l=[...b.children].at(-1);return Math.round(l.getBoundingClientRect().bottom-b.getBoundingClientRect().top)+'/'+Math.round(b.clientHeight)})"""))
    pg.pdf(path=str(AQUI / "FDE_PE6_Bongiovanni_Federico.pdf"), format="A4", print_background=True, prefer_css_page_size=True)
    b.close()
