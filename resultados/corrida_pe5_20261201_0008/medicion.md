# Corrida PE5 — 2026-12-01 00:10

Modo: real. Pruebas: 56 de 56 pruebas de tests/test_integracion.py pasaron. Todo el repo: ============================= 173 passed in 49.34s =============================.

| Msj | Tipo | Usuario | Motivo | Cola | Respuesta (WhatsApp) |
|---|---|---|---|---|---|
| W1 | consulta de estado | u_analista_qa | resuelto | respondido (intentos 1) | El CCAM-2026-108 está en estado "abierto". Fue abierto el 2026-10-08 y su fecha límite es el 2026-12-08. No tiene evaluaciones registradas.

Descripción del ped |
| W2 | evaluar y registrar (queda pendiente de firma) | u_analista_qa | pendiente_firma_qa | respondido (intentos 1) | Preparé el borrador de evaluación del CCAM-2026-110 (impacto mayor; fundamento SOP-EQ-005 §3, SOP-EQ-005 §4.1, SOP-EQ-005 §4.2, SOP-CC-001 §5.7). Para registrar |
| W3 | CalidadNet en mantenimiento (503) | u_analista_qa | error | respondido (intentos 1) | No pude completar el pedido: El sistema de calidad (CalidadNet) no respondió después de 3 intentos (HTTP 503). No se completó la acción; reintentar más tarde. Q |
| W4 | número no registrado | — | numero_no_registrado | respondido (intentos 1) | Este número no está registrado para consultar el sistema de calidad. Pedí el alta a Garantía de Calidad. |

Auditoría de CalidadNet: 3 filas; escrituras 1 OK, 0 rechazadas; denegaciones por scope 1. Costo del agente: USD 0.006284.

## oauth.txt
```
POST /oauth/token  scope=lectura   (agente-ccam)
  → 200 {"access_token": "kcO8lX…(oculto)", "token_type": "Bearer", "expires_in": 600, "scope": "lectura"}

POST /oauth/token  scope=escritura (agente-ccam)
  → 200 {"access_token": "0yjUvV…(oculto)", "token_type": "Bearer", "expires_in": 600, "scope": "escritura"}

POST /oauth/token  scope=firma     (agente-ccam)  ← permiso negado a propósito
  → 400 {"error": "invalid_scope", "error_description": "el cliente agente-ccam puede pedir: lectura escritura"}

POST /oauth/token  secreto incorrecto
  → 401 {"error": "invalid_client"}

GET  /api/v1/cambios/CCAM-2026-110 sin token
  → 401 {"error": "invalid_token"}
  WWW-Authenticate: Bearer error="invalid_token"

POST /api/v1/cambios/CCAM-2026-110/evaluaciones con token de LECTURA
  → 403 {"error": "insufficient_scope", "scope_requerido": "escritura"}
  WWW-Authenticate: Bearer error="insufficient_scope", scope="escritura"
```

## webhook.txt
```
Firma HMAC inválida (otro secreto)
  → 401 {"error":"firma_invalida"}  (72 ms ida y vuelta)

Evento de hace 6 minutos (firma válida)
  → 401 {"error":"evento_vencido","antiguedad_s":361}  (59 ms ida y vuelta)

W1 entra por el webhook
  → 200 {"recibido":true,"eventos":[{"event_id":"wamid.HBgN016F5FB02D56C7","estado":"encolado"}],"ms":45.8}  (106 ms ida y vuelta)

W1 el MISMO evento otra vez (Meta reintenta)
  → 200 {"recibido":true,"eventos":[{"event_id":"wamid.HBgN016F5FB02D56C7","estado":"duplicado"}],"ms":0.7}  (70 ms ida y vuelta)
```
