# Disponibilidad, continuidad y recuperación — Carmencita

## Alcance y evidencia

Los anexos `E7_Anexo_*` recibidos describen Smart Inspect, no Carmencita.
Sus proveedores, volúmenes, porcentajes, costos, RTO/RPO y resultados no son
evidencia transferible a este sistema.

RNF-15 exige respaldar información crítica, verificar su recuperación y registrar
el resultado. Este repositorio implementa y prueba ese procedimiento **localmente
con datos sintéticos**. No certifica un SLA contractual, uptime productivo ni
recuperación de Cloud SQL/legacy.

## Sondas y consumo

- `GET /health` y `HEAD /health`: liveness del proceso, sin PostgreSQL, Redis,
  modelos o proveedores. Sin caché; HEAD no devuelve cuerpo.
- `GET /ready`: comprueba `SELECT 1` y `PING` con límites de conexión/consulta y
  plazo global por componente. Responde 200 si ambos están disponibles, 503 en
  caso contrario, sin devolver DSNs, excepciones ni secretos.
- Un proceso vivo no demuestra disponibilidad de negocio. Readiness tampoco
  demuestra que Mercado Pago, SUNAT o almacenamiento externo estén disponibles.
- No se ha activado un monitor externo. El operador debe acordar la frecuencia,
  alertas y horario de servicio; una sonda keep-alive puede impedir suspensión
  e incrementar energía/costo. No consultar la base con un keep-alive de alta frecuencia.

## Respaldo nativo verificable

`python -m scripts.recovery backup` es **dry-run**. El procedimiento actual
rechaza producción, Cloud SQL, el puerto 5432 y bases arbitrarias.

```powershell
python -m scripts.recovery backup --execute
```

Solo admite la base local de desarrollo en 55432 o una fixture aleatoria
`carmencita_test_*`. La salida queda en el directorio privado de recuperación de
la cuenta (`%LOCALAPPDATA%/Carmencita/recovery`, o su equivalente Linux), nunca en
Git, Descargas ni Obsidian.

El bundle contiene:

1. `database.dump`: `pg_dump --format=custom`, sin convertir Decimal a float ni
   omitir secuencias, restricciones, triggers o tablas SQL no registradas en ORM.
2. `objects/`: todos los archivos referenciados por comprobantes vigentes,
   versiones fiscales y evidencias de reclamos, con sus claves opacas y SHA-256.
3. `manifest.json`: snapshot/fechas, versión SQL, cantidades por tabla y hashes.

El dump y las referencias usan el mismo snapshot exportado de una transacción
REPEATABLE READ/READ ONLY. Solo el manifiesto final marca el bundle como completo.
Un fallo o una evidencia ausente no produce un respaldo certificado. Se debe
coordinar una ventana sin purgas de objetos: si una purga elimina una referencia
durante el respaldo, este falla de forma segura y debe repetirse.

Las contraseñas no viajan en argv ni se imprimen; los errores de utilidades nativas
se resumen sin DSNs. Se requieren `pg_dump`/`pg_restore` compatibles con el servidor.
Las ACL restringidas son protección de acceso, **no cifrado en reposo**. Para datos
reales se necesita destino cifrado, custodia externa, retención y autorización
específicas; no ejecutar esta herramienta local contra producción.

## Restauración sin sobrescribir datos

El operador debe crear explícitamente una base **vacía** y aislada con nombre
`carmencita_recovery_<12-32 hex>`, en el mismo clúster local de pruebas.

```powershell
python -m scripts.recovery restore --bundle "<bundle privado>" --target-db "<base vacía>"
# Solo tras revisar destino, origen y autorización:
python -m scripts.recovery restore --bundle "<bundle privado>" --target-db "<base vacía>" --execute
```

- Solo restaurar bundles propios/de confianza: un hash comprueba integridad, no
  autenticidad; un dump PostgreSQL contiene SQL ejecutable.
- Verificar el hash del dump y de cada objeto **antes** de modificar el destino.
- Rechazar un destino con tablas/vistas; no hay `DROP`, `--clean` ni overwrite.
- `pg_restore` usa una única transacción, deteniéndose ante errores.
- Restaurar objetos en un directorio privado nuevo, conservando claves opacas.
- Comparar todas las tablas, cantidades, versión SQL, referencias y hashes.
  Las pruebas verifican además importes exactos y continuidad de secuencias.
- Registrar éxito o fallo en `reports/` privado. Un fallo no promueve el destino
  ni elimina automáticamente sus restos para ocultarlo; el operador lo investiga.

La recuperación del conjunto es deliberadamente fuera de línea: la aplicación no
se conecta al destino mientras se restauran DB y objetos. No se autoriza un cambio
de conexión o un cutover con este comando.

Los secretos de firma, cuentas externas, cifrado/bucket y configuración deben
custodiarse por separado. No van al manifiesto. Al promover una recuperación real,
invalidar sesiones antiguas/Redis y rotar la clave de firma según el procedimiento
autorizado; restaurar un `auth_version` anterior nunca debe revivir tokens revocados.
No restaurar sesiones de Redis como sustituto de la reautenticación.

## Cinco escenarios de continuidad

| Escenario Carmencita | Respuesta segura | Recuperación / evidencia |
|---|---|---|
| PostgreSQL o Redis no disponible / arranque en frío | Readiness 503; no saltarse permisos, cuotas ni validación de pagos | Restablecer dependencia, comprobar readiness y operación sintética autorizada; registrar intervalo |
| Corrupción lógica, pérdida de objetos o secretos | Aislar escrituras, preservar evidencia y elegir snapshot íntegro | Restaurar DB **y** objetos en destino nuevo; verificar; reinyección privada de secretos e invalidación de sesiones |
| Timeout/cuota de RENIEC, Groq o proveedor financiero | RENIEC manual y ayuda determinista; pagos/emisión inciertos permanecen pendientes | Consultar el mismo intento/documento; no simular aprobación ni repetir cobro/emisión a ciegas |
| Regresión de versión o agotamiento de cuota cloud | Detener promoción; volver a artefactos compatibles si hay autorización | Usar release/commit conocido, backup previo y revisión de compatibilidad SQL; no ejecutar down migrations ni reset destructivo |
| Agencia sin red / falla regional | No afirmar que una operación no confirmada ocurrió; no guardar PIN/PII en un caché offline improvisado | Recuperar conexión y reconciliar claves idempotentes; procedimiento manual de contingencia solo aprobado por el negocio |

## SLO, SLA, RTO, RPO y escalamiento

- **SLA contractual:** pendiente de proveedor/plan y contrato autorizados. No se
  presume por usar Google Cloud ni por tener un endpoint de salud.
- **SLO interno y ventana de servicio:** pendientes de aprobación del negocio.
  Definir si mide tiempo, solicitudes o transacciones, ventana, exclusiones,
  latencia, punto de observación y alertas. No copiar el 99.80% de Smart Inspect.
- Disponibilidad temporal = `(tiempo observado - indisponibilidad) / tiempo observado`.
  Una respuesta 200 aislada no demuestra disponibilidad mensual.
- **RTO de simulacro:** `restoreAndVerificationSeconds` mide restaurar y verificar
  el bundle local, no detección, provisión, aprobación ni cutover productivo.
- **RPO:** `snapshotAgeSecondsNotGuaranteedRpo` es edad del snapshot en el ensayo,
  no una garantía de pérdida máxima. No hay RPO productivo demostrado sin
  frecuencia efectiva, custodia, cobertura de objetos y simulacros sostenidos.
- **Escalamiento propuesto:** revisar pool/latencia/error de dependencias,
  antigüedad del último respaldo verificado, capacidad/retención, errores 429 y
  carga real de usuarios. Acordar umbrales después de medir una línea base
  representativa; actualizar planes solo con autorización de costos.

No hay backup programado, PITR, monitor o plan pago activado por esta implementación.
El respaldo del legacy sigue siendo una tarea independiente y urgente.
