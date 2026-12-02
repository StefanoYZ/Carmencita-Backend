# Reclamos (RF-55–60/62–66)

Módulo nuevo conforme al BD ER, no migración de tablas/estados obsoletos del legacy.

- Web/presencial validan documento del remitente o destinatario vinculado al envío.
  Privacidad aceptada, versión/fecha del servidor, código aleatorio e idempotencia.
  Remitente preseleccionado; destinatario exige su propio vínculo documental.
- WEB se asigna al origen; presencial a la agencia de la SECRETARY autenticada.
  ADMIN consulta globalmente, no suplanta SECRETARY ni AGENCY_ADMIN.
- Consulta pública por caso o documento: solo código, fecha y estado general.
  Nunca eventos, descripción, adjuntos, documentos, contactos o importes.
- Primera atención única y fechada. Alerta derivada de 24 h para Secretaría y
  administración de agencia; no hace falta cron para verla. Atención tardía
  conserva el hito SLA_EXPIRED. Historial interno, no público.
- RECIBIDO -> EN_ATENCION -> ESPERA_EVIDENCIA -> EN_ATENCION -> RESUELTO -> CERRADO.
  Sin saltos o cierres sin resolución.
- MONETARY exige PEN/importe/medio/referencia, inicia PENDING y requiere prueba
  del pago. Solo AGENCY_ADMIN activo de la agencia, distinto del registrador,
  verifica/rechaza. Se comprueba también la integridad/disponibilidad del archivo.
  El banco no se simula: es una verificación humana explícita, no un cobro.
- NON_MONETARY no admite importe/medio/referencia y usa NOT_REQUIRED.
  Compensaciones no modifican payments ni receipts de encomiendas.

## Archivos y autorización

- JPEG/PNG/WebP <=10 MiB, MIME/extensión/decodificación coincidentes, <=20 Mpx,
  una sola imagen; se reconstruyen píxeles a PNG sin EXIF/GPS/texto/ICC/nombre.
- GCS privado opcional o almacén local solo en desarrollo/test. Objetos opacos,
  hash y metadata en PostgreSQL; sin URLs públicas permanentes.
- El titular obtiene una capacidad aleatoria de carga por 15 minutos, guardada
  solo como SHA-256; rotación revoca la anterior. Es **solo de carga**, no lectura,
  y está ligada al caso. Puede aportar evidencia general o de su resolución
  pendiente si la agencia le comunica su identificador.
- La validación documental no es prueba fuerte de identidad (no hay OTP externo
  configurado). No se presenta como tal ni se usa para exponer el expediente.
- Capacidad en cabecera, nunca URL/cookie/localStorage. Cuotas públicas Redis,
  50 imágenes máximo por caso y deduplicación. Respuestas no cacheables.
- Lectura de imágenes únicamente a identidades internas autorizadas por agencia.

## Retención explícita

- `delete_after` es nulo mientras no existe cierre: no se inventa una fecha de
  cierre futura. Al cerrar se calcula exactamente `closed_at + 24 meses`.
- `python -m scripts.purge_expired_claims` muestra solo conteos (dry-run).
  `--execute` elimina hasta 100 casos cerrados vencidos y sus objetos privados.
  No se ejecuta durante startup ni se programó/ejecutó contra datos reales.
- Casos monetarios conservan legal_hold por obligaciones financieras superiores;
  el plazo legal y su liberación requieren revisión autorizada, no se deducen
  automáticamente. Pagos/comprobantes de envíos no se purgan.
- Tests de retención eliminan exclusivamente expedientes sintéticos en bases
  aleatorias `carmencita_test_*` y almacenamiento temporal de la fixture.
