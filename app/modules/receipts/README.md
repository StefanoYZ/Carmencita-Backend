# Comprobantes

La emisión parte de un pago APPROVED y del pagador real (no siempre el remitente).
Un pago tiene como máximo un comprobante. FACTURA exige RUC válido del pagador.

- El proveedor está deshabilitado por defecto. Sin configuración se conserva una
  solicitud OBSERVED/NOT_CONFIGURED y se devuelve 503, nunca ISSUED.
- Solo se implementa el adaptador beta de Lycet, reutilizando el payload fiscal
  útil del legacy sin emisor hardcodeado ni metadata innecesaria del destinatario.
- Configuración privada: `SUNAT_BETA_ENABLED`, `LYCET_API_URL` HTTPS,
  `LYCET_CLIENT_TOKEN`, `SUNAT_COMPANY_JSON`, `SUNAT_BOLETA_SERIES`,
  `SUNAT_FACTURA_SERIES`. No hay modo de emisión productiva.
- `LYCET_BETA_CONTRACT_VERIFIED` permanece falso hasta que el operador confirme
  por un canal autorizado que ese endpoint y esa cuenta envían exclusivamente
  a SUNAT beta. La URL HTTPS y el nombre del adaptador no prueban el entorno.
  El contrato legacy no ofrece un descubrimiento automático de entorno.
- Se conserva payload fiscal privado y correlativo reservado antes de red.
  Tras un timeout solo se consulta ese mismo documento: no se asigna otro número
  ni se vuelve a enviar a ciegas.
- Un resultado exitoso exige CDR ZIP limitado y XML sin DTD/entidades con código
  coincidente, emisor y serie/número del documento solicitado. XML firmado, si se
  proporciona, debe corresponder al mismo emisor/documento. HTTP 200 o un CDR
  aceptado de otro comprobante no bastan. Los resultados no exitosos se conservan.
- XML/CDR/PDF proporcionados se conservan como objetos privados opacos con SHA-256.
  La API descarga bytes solo después de autorizar el pago y comprobar el hash;
  no publica rutas ni URLs permanentes.
- SQL 015 añade versiones privadas e inmutables por intento/resultado. La descarga
  vigente cambia atómicamente al conjunto de archivos del último resultado
  verificado; un XML/PDF ausente no se sustituye por el de una observación anterior.
  Los objetos anteriores permanecen referenciados en `receipt_file_versions`.
  Si falla guardar un archivo, la transacción conserva el conjunto anterior y
  elimina solo los objetos nuevos del intento fallido.
- El backfill conserva los archivos preexistentes como `LEGACY_UNVERIFIED`, sin
  inventar un intento o resultado de origen. No repara ni certifica documentos
  emitidos antes de esta migración: requieren revisión autorizada si corresponde.
  No hay endpoint público para el historial ni nuevas URLs de almacenamiento.
- Desarrollo local usa archivos fuera de Git; producción rechaza este backend y
  requiere GCS privado con prevención de acceso público. No se crean buckets.
  Sus dependencias opcionales se instalan con `requirements-gcs.txt`, en un
  entorno compatible; no se desactivan controles de seguridad de Windows.
- Lycet legacy requiere token en query: su URL no se incorpora a mensajes de
  error y los logs HTTP de bajo nivel se deshabilitan. Revisar el log del proveedor
  y migrar su autenticación a cabecera cuando el contrato remoto lo permita.

Los tests usan respuestas de proveedor sintéticas y almacenamiento local aislado.
No constituyen emisión tributaria real ni certificación legal de boleta/factura;
configuración y revisión del contador/SUNAT siguen siendo necesarias.
