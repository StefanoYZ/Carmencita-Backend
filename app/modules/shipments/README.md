# Envíos y pre-registros

- `/public/pre-registrations`: participantes, ruta, carga, clave de entrega de cuatro
  dígitos, modalidad de cobro y consentimiento versionado. DTO de respuesta mínimo:
  código temporal, vencimiento y total. Sin documentos, claves ni IDs internos.
- Los clientes públicos existentes no se actualizan; el envío conserva los
  teléfonos declarados como fotografía histórica.
- `/shipments/cash-on-delivery`: admisión presencial con clientes registrados.
  Contraentrega genera código definitivo al admitir, **sin aprobar un pago**.
  Decisión expresamente confirmada por el usuario el 2026-12-02.
- El precio se recalcula en servidor con la tarifa vigente. Se conserva un
  snapshot separado; pagos posteriores bloquearán sus importes.
- Claves de solicitud UUID más fingerprint HMAC impiden duplicar el envío al
  reintentar, incluyendo concurrencia; reutilizar clave con otro payload da conflicto.
- PIN guardado con Argon2, nunca devuelto por los DTOs ni incorporado a URLs.
- Lectura limitada a origen/destino; edición/admisión/anulación al origen.
  Permisos operativos elegibles para SECRETARY y ADMIN, con agencia activa.
- Correcciones solo en PRE_REGISTRADA/REGISTRADA y sin precio bloqueado.
- Anulación manual requiere más de tres días. Agencia inactiva permite anular
  inmediatamente si el cliente rechaza cambiarla. Registro definitivo nunca se anula.
- Vencimiento de quince días aplicado al abrir/listar y mediante tarea explícita
  `python -m scripts.expire_pre_registrations`, apta para programar fuera del startup.
- Triggers y checks PostgreSQL protegen secuencia de estados, códigos, fechas,
  volumen generado y datos bloqueados por pago.

**Dependencias todavía en construcción:** admisión con cobro en origen, proveedor
online, cobro contraentrega en destino, preparación/transporte y entrega se
completarán en pagos/carga/tracking. Esta base no simula esos resultados.
