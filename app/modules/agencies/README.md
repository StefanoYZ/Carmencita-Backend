# Agencias

- Alta `INACTIVA`, código `AG_*` estable y único (serialización transaccional en PostgreSQL).
- Un administrador por agencia; la activación exige un administrador activo asignado.
- El reemplazo desactiva la cuenta anterior e invalida access/refresh.
- La desactivación invalida sesiones operativas; reactivar no restaura tokens anteriores.
- `AGENCY_ADMIN` configura su agencia incluso inactiva; nunca administra otra.
- Usuarios operativos se crean en `/agencies/{id}/users`; `DRIVER` no tiene credenciales.
- Los defaults del primer administrador no sobrescriben permisos configurados explícitamente.

Aplicar SQL con `python -m scripts.apply_schema` y sincronizar el catálogo con
`python -m scripts.sync_authorization_catalog`. Ninguna operación ocurre en startup.

Pruebas nativas: `CARMENCITA_LOCAL_INTEGRATION=1 python -m pytest tests/integration`.
Usan exclusivamente bases sintéticas aisladas; nunca una base legacy.
