# Carmencita — Backend nuevo

Migración incremental de CarmencitaExpress. Se reutiliza y amplía la base válida de
`dev`, con SQL versionado explícito y pruebas aisladas/nativas por incremento.
El alcance funcional de módulos está construido para validación local; no equivale
a importación del legacy, aceptación de proveedores ni a una versión desplegable.

## Desarrollo local

Requisitos: Python 3.11 o superior (esta sesión utiliza 3.13), PostgreSQL y Redis.
Docker Compose es una opción para los dos servicios, no un requisito para las pruebas aisladas.

Desde este repositorio, en PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
```

Guardar el valor generado como `JWT_SECRET_KEY` **solo en `.env`**. Configurar
`DATABASE_URL` y `REDIS_URL` para los servicios propios de desarrollo. No usar
la base legacy, Cloud SQL ni una base con datos que deban conservarse.

Para los servicios del Compose incluido:

```powershell
docker compose up -d postgres redis
docker compose ps
```

Su base de desarrollo es `carmencita_db`; usuario y contraseña de ejemplo
están en `compose.yaml`. Son exclusivamente de desarrollo y deben coincidir con
`DATABASE_URL`. Los puertos de ambos servicios se exponen solo en loopback.
Si ya hay servicios usando esos puertos, no detenerlos ni borrar sus volúmenes:
usar servicios propios o acordar otros puertos.

Aplicar estructura vacía y provisionar explícitamente el único administrador:

```powershell
.\.venv\Scripts\python.exe -m scripts.apply_schema
.\.venv\Scripts\python.exe -m scripts.provision_admin --username <usuario> --phone <telefono> --full-name "<nombre>"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

El provisionamiento solicita la contraseña de forma interactiva (12–128 caracteres).
No se crean cuentas, datos ni tablas al iniciar FastAPI.

## Navegador y cookies

- Abrir el frontend en `http://localhost:5173` y apuntarlo a `http://localhost:8000/api/v1`.
- No mezclar `localhost` y `127.0.0.1` entre frontend y API: afecta a las cookies SameSite.
- Para HTTP local, `REFRESH_COOKIE_SECURE=false`; en producción se exige HTTPS y `true`.
- `CORS_ORIGINS` contiene los orígenes exactos autorizados, no un comodín.
- Access JWT de 10 minutos; refresh opaco de 7 días en cookie HttpOnly y Redis.
- Errores definitivos de refresh eliminan la cookie; una caída temporal de BD/Redis la conserva.

## Verificación

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m compileall -q app scripts tests
```

La suite usa SQLite aislado y un doble de Redis; no prueba por sí sola PostgreSQL,
Lua en Redis real, migraciones concurrentes ni la integración completa del navegador.
La configuración de firma de las pruebas es sintética y no habilita claves de
desarrollo por defecto en la aplicación.

Para Windows con PostgreSQL en PATH y Redis instalado en Ubuntu WSL:

```powershell
.\.venv\Scripts\python.exe -m scripts.local_services --initialize
$env:CARMENCITA_LOCAL_INTEGRATION = "1"
.\.venv\Scripts\python.exe -m pytest tests/integration -q
```

El helper usa un clúster separado en `127.0.0.1:55432`, Redis autenticado en
`127.0.0.1:56379` y credenciales privadas en
`%LOCALAPPDATA%\Carmencita\local-development\development-credentials.json`.
No modifica el PostgreSQL existente en 5432 ni sobrescribe un `.env` administrado
por el usuario. Las pruebas nativas crean y eliminan únicamente su propia BD
temporal `carmencita_test_*`; usan el DB lógico 14 del Redis aislado.

Identity aplica un límite configurable de intentos fallidos mediante Redis
(10 en 15 minutos, pausa de 5 minutos, `429` con `Retry-After`) y versiones de
autorización para que un access token antiguo no reviva al reactivar una cuenta.

## Límites actuales

- No desplegar esta versión ni ejecutar scripts contra cloud.
- Incluye Identity, agencias, clientes/destinos, cotización, envíos, pagos,
  comprobantes, tracking/entrega, carga, pipeline ML, reportes, recojos,
  asistente y reclamos, con pruebas locales por incremento.
- Pagos incorpora registro en agencia, admisión con cobro y un adaptador online
  deshabilitado por defecto. Sus pruebas externas usan dobles; no hubo cobros reales.
- SUNAT/Lycet, Mercado Pago/Yape, RENIEC, Groq y GCS requieren configuración y
  aceptación externas autorizadas. Un doble de test no acredita esa aceptación.
- No hay modelo ML aceptado: faltan órdenes representativas y un protocolo
  comparable contra la línea base manual. INCONCLUSIVE nunca habilita recomendación.
- Reclamos mantiene separación SECRETARY/AGENCY_ADMIN; ADMIN global consulta, no
  autocertifica compensaciones. La purga de expedientes es explícita y dry-run por defecto.
- La futura importación legacy necesita mapeo y validación separados. No restaurar
  su esquema sobre la base nueva.
- Ver `AGENTS.md` para el contexto de Obsidian y las reglas de Git Flow.

## Guías de módulos y administración

- [Agencias](app/modules/agencies/README.md).
- [Clientes y destinos](app/modules/clients/README.md).
- [Cotización y tarifas](app/modules/quotes/README.md).
- [Envíos](app/modules/shipments/README.md).
- [Pagos](app/modules/payments/README.md).
- [Comprobantes](app/modules/receipts/README.md).
- [Tracking y entrega](app/modules/tracking/README.md).
- [Carga y acomodo](app/modules/loading/README.md).
- [Entrenamiento y evaluación](app/modules/ml/README.md).
- [Modelo supervisado y protocolo de comparación/reemplazo](docs/ml-supervised.md).
- [Reportes](app/modules/reports/README.md).
- [Recojos](app/modules/pickups/README.md).
- [Asistente](app/modules/assistant/README.md).
- [Reclamos y retención](app/modules/claims/README.md).
- [Disponibilidad, recuperación y límites de SLA](docs/availability-recovery.md).
- [Green Software, perfiles e inventario](docs/green-software.md).
- [Benchmark Green local y reproducible](docs/green-local-benchmark.md).

Liveness `/health` no abre DB/Redis. Readiness `/ready` verifica ambos con plazos
acotados y responde 503 si no están disponibles. El respaldo/restauración nativo
incluye evidencias privadas e historial fiscal, es dry-run por defecto y se limita
al entorno local aislado: no equivale a backup del legacy ni a un SLA productivo.

SQL 001–016 se aplica solo mediante `scripts.apply_schema`. Las dependencias
opcionales de GCS están en `requirements-gcs.txt`; no desactivar protecciones de
Windows si una biblioteca nativa no es compatible. Desarrollo puede usar archivos
privados locales fuera de Git; producción rechaza ese backend.

`requirements-green.txt` es opcional. Los perfiles de recursos se habilitan
explícitamente y no identifican usuarios/envíos. Energía no medida o no disponible
queda nula, nunca cero ficticio; estimaciones del proceso no incluyen el proveedor remoto.

Después de actualizar código y aplicar SQL, ejecutar explícitamente
`python -m scripts.sync_authorization_catalog`, reiniciar la API y comprobar
OpenAPI. Los permisos operativos se asignan desde la interfaz administrativa;
sincronizar no sobrescribe asignaciones no-ADMIN. Recargar la sesión del navegador
para actualizar su menú. No depender del reloader como prueba de versión en Windows.
