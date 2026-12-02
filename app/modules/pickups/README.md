# Recojos externos (RF-45/46)

La secretaría de origen registra la solicitud del remitente, referenciando un
cliente existente y conservando dirección/teléfono históricos de contacto.
No se inventa una integración de courier ni se confirma un recojo desde la web.

- REQUESTED -> ACCEPTED|CANCELED.
- ACCEPTED -> EN_ROUTE|CANCELED.
- EN_ROUTE -> COLLECTED|CANCELED.
- COLLECTED y CANCELED son terminales.
- Estado esperado, bloqueo por fila, historial de eventos e idempotencia.
- Listado y escritura limitados a la agencia de origen; ADMIN global autorizado.
- Datos de contacto solo en operaciones internas; no hay listado público.
- Recojo externo no es entrega de encomienda y no cambia automáticamente su
  estado, pago, código o evidencia.
