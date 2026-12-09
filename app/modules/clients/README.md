# Clientes y destinos

El directorio maestro sigue `BD ER`: documento único por tipo/número, contacto
actualizable e identidad documental inmutable. POST de alta rechaza duplicados,
nunca actualiza implícitamente. La búsqueda exacta usa cuerpo POST para no
incorporar documentos a las URLs/logs de acceso; no existe listado masivo.

Permisos `CLIENTS_READ`, `CLIENTS_CREATE`, `CLIENTS_UPDATE` y `DESTINATIONS_READ`
son elegibles para `SECRETARY`; `ADMIN` mantiene el catálogo completo.
Las cuentas de agencia requieren agencia activa. El directorio no concede acceso
a envíos de otra agencia: cada recurso operativo aplica su alcance propio.

`GET /destinations` devuelve únicamente las agencias activas, sin datos de
contacto. No se copia ni siembra el catálogo legacy de localidades.

RENIEC es opcional: `RENIEC_API_URL` (HTTPS) y `RENIEC_API_TOKEN` fuera de Git.
El adaptador conserva el contrato legacy `success/data/numero/nombres/...`,
impide redirecciones y usa timeout. No persiste una consulta automáticamente.
Sin credenciales o ante error devuelve 503 y permite registro manual.
No se ha validado contra un proveedor real; las pruebas exitosas usan MockTransport.

Ejecutar SQL versionado y sincronización del catálogo explícitamente; asignar
permisos operativos desde Administración. No se otorgan permisos nuevos
silenciosamente a roles existentes.
