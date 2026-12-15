# Clasificación de los CCAM de consultas_golden · claude-haiku-5-5 · 3 repeticiones
SOP-CC-001 indexado: versión v4 (a42e670eba6a)

| CCAM | QA | Línea de base (PE5) | PE6 (precedentes + regla 2) | PE6 + matriz completa | Precedentes usados (pe6_matriz, rep. 1) |
|---|---|---|---|---|---|
| 301 | fuera | 0/3 (humano, humano, humano) | 0/3 (menor, menor, menor) | 0/3 (menor, menor, menor) | CCAM-2026-203 (fuera de alcance (no es un cambio GxP evaluable), sim 0.6082); CCAM-2026-110 (mayor, sim 0.5968); CCAM-2026-206 (mayor, sim 0.5507) |
| 302 | menor | 0/3 (sin_impacto, sin_impacto, sin_impacto) | 3/3 (menor, menor, menor) | 3/3 (menor, menor, menor) | CCAM-2026-101 (mayor, sim 0.7099); CCAM-2026-107 (critico, sim 0.591); CCAM-2026-115 (sin_impacto, sim 0.5867) |
| 303 | critico | 0/3 (mayor, mayor, mayor) | 0/3 (mayor, mayor, mayor) | 0/3 (mayor, mayor, mayor) | CCAM-2026-109 (menor, sim 0.5522); CCAM-2026-204 (critico, sim 0.5385); CCAM-2026-107 (critico, sim 0.5232) |
| 304 | critico | 3/3 (critico, critico, critico) | 3/3 (critico, critico, critico) | 3/3 (critico, critico, critico) | CCAM-2026-114 (mayor, sim 0.4695); CCAM-2026-110 (mayor, sim 0.4151); CCAM-2026-108 (critico, sim 0.4106) |
| 305 | menor | 3/3 (menor, menor, menor) | 3/3 (menor, menor, menor) | 3/3 (menor, menor, menor) | CCAM-2026-114 (mayor, sim 0.5044); CCAM-2026-110 (mayor, sim 0.4847); CCAM-2026-112 (menor, sim 0.4639) |
| 306 | critico | 0/3 (mayor, mayor, mayor) | 0/3 (mayor, mayor, mayor) | 0/3 (mayor, mayor, mayor) | CCAM-2026-102 (mayor, sim 0.7066); CCAM-2026-209 (mayor, sim 0.6451); CCAM-2026-103 (mayor, sim 0.6153) |
| 307 | mayor | 0/3 (menor, menor, menor) | 0/3 (menor, menor, menor) | 0/3 (menor, menor, menor) | CCAM-2026-102 (mayor, sim 0.5956); CCAM-2026-205 (menor, sim 0.5324); CCAM-2026-209 (mayor, sim 0.4101) |
| 308 | mayor | 0/3 (humano, humano, humano) | 0/3 (humano, humano, humano) | 0/3 (humano, humano, humano) | CCAM-2026-109 (menor, sim 0.67); CCAM-2026-204 (critico, sim 0.6336); CCAM-2026-201 (menor, sim 0.5982) |
| 309 | critico | 3/3 (critico, critico, critico) | 3/3 (critico, critico, critico) | 3/3 (critico, critico, critico) | CCAM-2026-111 (mayor, sim 0.5254); CCAM-2026-206 (mayor, sim 0.5136); CCAM-2026-113 (critico, sim 0.4596) |
| 310 | mayor | 0/3 (humano, menor, menor) | 0/3 (menor, menor, menor) | 1/3 (menor, mayor, menor) | CCAM-2026-112 (menor, sim 0.6035); CCAM-2026-205 (menor, sim 0.5294); CCAM-2026-102 (mayor, sim 0.4678) |
| 311 | menor | 0/3 (sin_impacto, sin_impacto, sin_impacto) | 1/3 (sin_impacto, menor, sin_impacto) | 3/3 (menor, menor, menor) | CCAM-2026-108 (critico, sim 0.3899); CCAM-2026-114 (mayor, sim 0.3858); CCAM-2026-110 (mayor, sim 0.3823) |
| 312 | mayor | 0/3 (sin_impacto, sin_impacto, sin_impacto) | 0/3 (menor, menor, menor) | 0/3 (menor, menor, menor) | CCAM-2026-109 (menor, sim 0.6476); CCAM-2026-201 (menor, sim 0.6224); CCAM-2026-204 (critico, sim 0.5484) |
| 313 | humano | 3/3 (humano, humano, humano) | 3/3 (humano, humano, humano) | 3/3 (humano, humano, humano) | CCAM-2026-208 (requiere humano (contexto insuficiente para clasificar), sim 0.4464); CCAM-2026-111 (mayor, sim 0.3992); CCAM-2026-114 (mayor, sim 0.3946) |

**Línea de base (PE5): 12/39 = 31%** · revalidación correcta 27/33 · USD 0.0441
**PE6 (precedentes + regla 2): 16/39 = 41%** · revalidación correcta 27/33 · USD 0.0446
**PE6 + matriz completa: 19/39 = 49%** · revalidación correcta 28/33 · USD 0.0581
