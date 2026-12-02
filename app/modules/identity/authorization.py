"""Approved Identity roles, permissions, and assignment policy."""

ROLE_CATALOG = {
    "ADMIN": "Administrador global del sistema.",
    "AGENCY_ADMIN": "Administrador limitado a una agencia.",
    "SECRETARY": "Operaciones de agencia y atencion al cliente.",
    "LOADER": "Operaciones de carga y acomodo.",
    "DRIVER": "Identidad asignable a órdenes; sin acceso a la aplicación.",
}

OPERATIONAL_ROLE_NAMES = frozenset({"SECRETARY", "LOADER"})

PERMISSION_CATALOG = {
    "USERS_READ": "Consultar usuarios internos.",
    "USERS_CREATE": "Crear usuarios internos.",
    "USERS_UPDATE": "Actualizar y desactivar usuarios internos.",
    "USERS_ASSIGN_ROLE": "Asignar o cambiar roles operativos aprobados.",
    "ROLES_READ": "Consultar roles aprobados.",
    "ROLES_PERMISSIONS_MANAGE": "Asignar o retirar permisos aprobados de roles.",
    "PERMISSIONS_READ": "Consultar permisos aprobados.",
    "AGENCIES_READ": "Consultar agencias autorizadas.",
    "AGENCIES_CREATE": "Crear agencias inactivas.",
    "AGENCIES_UPDATE": "Modificar datos de agencias.",
    "AGENCIES_ASSIGN_ADMIN": "Asignar o reemplazar administrador de agencia.",
    "AGENCIES_CHANGE_STATUS": "Activar o desactivar agencias.",
    "CLIENTS_READ": "Buscar clientes por documento exacto.",
    "CLIENTS_CREATE": "Registrar clientes y consultar RENIEC.",
    "CLIENTS_UPDATE": "Actualizar contactos de clientes.",
    "DESTINATIONS_READ": "Consultar agencias activas para rutas.",
    "QUOTES_CREATE": "Calcular cotizaciones de envíos.",
    "TARIFFS_MANAGE": "Configurar versiones de tarifas e impuestos por ruta.",
    "SHIPMENTS_READ": "Consultar envíos de agencias autorizadas.",
    "SHIPMENTS_CREATE": "Admitir envíos presenciales y pre-registros.",
    "SHIPMENTS_UPDATE": "Corregir envíos modificables.",
    "SHIPMENTS_CANCEL": "Anular pre-registros elegibles.",
    "PAYMENTS_READ": "Consultar intentos de pago autorizados.",
    "PAYMENTS_CREATE": "Registrar cobros y conciliar intentos online.",
    "RECEIPTS_READ": "Consultar y descargar comprobantes autorizados.",
    "RECEIPTS_ISSUE": "Emitir y reintentar comprobantes de pagos aprobados.",
    "DELIVERIES_CREATE": "Recibir envíos y validar entregas en agencia de destino.",
    "TRUCKS_MANAGE": "Registrar vehículos y capacidades de carga.",
    "LOAD_ORDERS_READ": "Consultar órdenes de carga de la agencia.",
    "LOAD_ORDERS_MANAGE": "Planificar, confirmar y despachar carga de la agencia.",
    "LOAD_TRAIN": "Corregir posiciones durante entrenamiento.",
    "ML_READ": "Consultar versiones y evaluaciones del modelo.",
    "ML_MANAGE": "Preparar, entrenar, evaluar y activar modelos aceptados.",
    "REPORTS_EXPORT": "Exportar reportes operativos por filtros autorizados.",
    "PICKUPS_READ": "Consultar solicitudes de recojo de la agencia.",
    "PICKUPS_MANAGE": "Registrar y actualizar recojos de la agencia.",
    "CLAIMS_READ": "Consultar reclamos y evidencias del alcance autorizado.",
    "CLAIMS_MANAGE": "Atender reclamos y registrar resoluciones de agencia.",
    "CLAIMS_VERIFY": "Verificar compensaciones de forma independiente.",
}

PERMISSION_ASSIGNABLE_ROLES = {
    permission_name: frozenset({"ADMIN"})
    for permission_name in PERMISSION_CATALOG
}

AGENCY_ADMIN_DEFAULT_PERMISSIONS = frozenset({
    "AGENCIES_READ", "USERS_READ", "USERS_CREATE", "USERS_UPDATE",
    "USERS_ASSIGN_ROLE", "ROLES_READ",
    "LOAD_ORDERS_READ",
    "CLAIMS_READ", "CLAIMS_VERIFY",
})
for permission in AGENCY_ADMIN_DEFAULT_PERMISSIONS:
    PERMISSION_ASSIGNABLE_ROLES[permission] = frozenset({"ADMIN", "AGENCY_ADMIN"})

for permission in ("CLIENTS_READ", "CLIENTS_CREATE", "CLIENTS_UPDATE", "DESTINATIONS_READ", "QUOTES_CREATE"):
    PERMISSION_ASSIGNABLE_ROLES[permission] = frozenset({"ADMIN", "SECRETARY"})

for permission in ("SHIPMENTS_READ", "SHIPMENTS_CREATE", "SHIPMENTS_UPDATE", "SHIPMENTS_CANCEL"):
    PERMISSION_ASSIGNABLE_ROLES[permission] = frozenset({"ADMIN", "SECRETARY"})

for permission in ("PAYMENTS_READ", "PAYMENTS_CREATE"):
    PERMISSION_ASSIGNABLE_ROLES[permission] = frozenset({"ADMIN", "SECRETARY"})

for permission in ("RECEIPTS_READ", "RECEIPTS_ISSUE"):
    PERMISSION_ASSIGNABLE_ROLES[permission] = frozenset({"ADMIN", "SECRETARY"})

PERMISSION_ASSIGNABLE_ROLES["DELIVERIES_CREATE"] = frozenset({"ADMIN", "SECRETARY"})
PERMISSION_ASSIGNABLE_ROLES["LOAD_ORDERS_READ"] = frozenset({"ADMIN", "AGENCY_ADMIN", "SECRETARY", "LOADER"})
for permission in ("LOAD_ORDERS_MANAGE", "LOAD_TRAIN"):
    PERMISSION_ASSIGNABLE_ROLES[permission] = frozenset({"ADMIN", "LOADER"})
PERMISSION_ASSIGNABLE_ROLES["ML_READ"] = frozenset({"ADMIN", "LOADER"})
for permission in ("PICKUPS_READ","PICKUPS_MANAGE"):
    PERMISSION_ASSIGNABLE_ROLES[permission] = frozenset({"ADMIN","SECRETARY"})
PERMISSION_ASSIGNABLE_ROLES["CLAIMS_READ"] = frozenset({"ADMIN","AGENCY_ADMIN","SECRETARY"})
PERMISSION_ASSIGNABLE_ROLES["CLAIMS_MANAGE"] = frozenset({"ADMIN","SECRETARY"})
PERMISSION_ASSIGNABLE_ROLES["CLAIMS_VERIFY"] = frozenset({"ADMIN","AGENCY_ADMIN"})
