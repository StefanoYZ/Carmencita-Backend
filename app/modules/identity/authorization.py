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
}

PERMISSION_ASSIGNABLE_ROLES = {
    permission_name: frozenset({"ADMIN"})
    for permission_name in PERMISSION_CATALOG
}

AGENCY_ADMIN_DEFAULT_PERMISSIONS = frozenset({
    "AGENCIES_READ", "USERS_READ", "USERS_CREATE", "USERS_UPDATE",
    "USERS_ASSIGN_ROLE", "ROLES_READ",
})
for permission in AGENCY_ADMIN_DEFAULT_PERMISSIONS:
    PERMISSION_ASSIGNABLE_ROLES[permission] = frozenset({"ADMIN", "AGENCY_ADMIN"})
