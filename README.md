# Carmencita — Backend nuevo

Migración incremental de CarmencitaExpress. La base de `dev` ya contiene Identity/Auth;
se revisa y amplía, no se vuelve a implementar desde cero. Los módulos operativos
del legacy no están todavía migrados.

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

## Límites actuales

- No desplegar esta versión ni ejecutar scripts contra cloud.
- Agencias, `DRIVER` sin credenciales, revocación de access tokens al reactivar
  cuentas, rate limiting RNF-21 y flujos comerciales siguen pendientes de completar
  o verificar; Identity no se presenta como módulo terminado.
- La futura importación legacy necesita mapeo y validación separados. No restaurar
  su esquema sobre la base nueva.
- Ver `AGENTS.md` para el contexto de Obsidian y las reglas de Git Flow.
