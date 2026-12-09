from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_health_check_does_not_open_database_or_redis_connections(monkeypatch) -> None:
    def unexpected_connection(*args, **kwargs):
        raise AssertionError("Health check must not connect to external services")

    monkeypatch.setattr("app.core.database.get_engine", unexpected_connection)
    monkeypatch.setattr("app.core.redis.create_redis_client", unexpected_connection)
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "Carmencita Express Backend",
    }


def test_auth_and_management_routes_are_registered() -> None:
    paths = set(app.openapi()["paths"])
    assert "/api/v1/auth/login" in paths
    assert "/api/v1/auth/refresh" in paths
    assert "/api/v1/auth/me" in paths
    assert "/api/v1/users" in paths
    assert "/api/v1/roles" in paths
    assert "/api/v1/permissions" in paths
    assert "/api/v1/permissions/{permission_id}" in paths
    assert "/api/v1/users/{user_id}/roles/{role_id}" in paths
    assert "delete" not in app.openapi()["paths"]["/api/v1/users/{user_id}/roles/{role_id}"]
    assert "/api/v1/roles/{role_id}" not in paths
    assert "/api/v1/roles/{role_id}/permissions/{permission_id}" in paths


def test_every_openapi_operation_has_a_valid_spanish_summary() -> None:
    expected_summaries = {
        ("post", "/api/v1/auth/login"): "Autenticar usuario interno",
        ("post", "/api/v1/auth/refresh"): "Renovar token de acceso",
        ("post", "/api/v1/auth/logout"): "Revocar familia de tokens",
        ("get", "/api/v1/auth/me"): "Consultar usuario autenticado",
        ("get", "/api/v1/users"): "Listar usuarios internos",
        ("post", "/api/v1/users"): "Crear usuario con rol",
        ("get", "/api/v1/users/{user_id}"): "Consultar usuario interno",
        ("patch", "/api/v1/users/{user_id}"): "Actualizar usuario interno",
        ("post", "/api/v1/users/{user_id}/roles/{role_id}"): "Asignar o cambiar rol",
        ("get", "/api/v1/roles"): "Listar roles disponibles",
        ("put", "/api/v1/roles/{role_id}/permissions/{permission_id}"): "Asignar permiso al rol",
        ("delete", "/api/v1/roles/{role_id}/permissions/{permission_id}"): "Retirar permiso del rol",
        ("get", "/api/v1/permissions"): "Listar permisos disponibles",
        ("get", "/api/v1/permissions/{permission_id}"): "Consultar permiso disponible",
        ("get", "/health"): "Verificar estado del servicio",
        ("head", "/health"): "Comprobar proceso sin dependencias",
        ("get", "/ready"): "Comprobar dependencias operativas",
        ("get", "/api/v1/agencies"): "Listar agencias autorizadas",
        ("post", "/api/v1/agencies"): "Registrar agencia inactiva",
        ("get", "/api/v1/agencies/{agency_id}"): "Consultar agencia autorizada",
        ("patch", "/api/v1/agencies/{agency_id}"): "Actualizar datos de agencia",
        ("post", "/api/v1/agencies/{agency_id}/agency-admin"): "Asignar administrador de agencia",
        ("put", "/api/v1/agencies/{agency_id}/agency-admin"): "Reemplazar administrador de agencia",
        ("post", "/api/v1/agencies/{agency_id}/activate"): "Activar agencia configurada",
        ("post", "/api/v1/agencies/{agency_id}/deactivate"): "Desactivar agencia operativa",
        ("get", "/api/v1/agencies/{agency_id}/users"): "Listar usuarios de agencia",
        ("post", "/api/v1/agencies/{agency_id}/users"): "Crear identidad de agencia",
        ("post", "/api/v1/clients"): "Registrar cliente validado",
        ("post", "/api/v1/clients/search"): "Buscar cliente por documento",
        ("patch", "/api/v1/clients/{client_id}"): "Actualizar contacto del cliente",
        ("post", "/api/v1/clients/identity-lookup"): "Consultar identidad en RENIEC",
        ("get", "/api/v1/destinations"): "Listar agencias operativas",
        ("get", "/api/v1/tariffs"): "Consultar tarifas vigentes",
        ("post", "/api/v1/tariffs"): "Versionar tarifa de ruta",
        ("post", "/api/v1/quotes"): "Calcular cotización de envío",
        ("get", "/api/v1/public/destinations"): "Consultar rutas públicas disponibles",
        ("post", "/api/v1/public/quotes"): "Cotizar envío sin cuenta",
        ("get", "/api/v1/shipments"): "Listar envíos autorizados",
        ("get", "/api/v1/shipments/{shipment_id}"): "Consultar envío autorizado",
        ("post", "/api/v1/shipments/cash-on-delivery"): "Admitir envío con contraentrega",
        ("put", "/api/v1/shipments/{shipment_id}"): "Corregir envío modificable",
        ("post", "/api/v1/shipments/{shipment_id}/admit"): "Admitir pre-registro vigente",
        ("post", "/api/v1/shipments/{shipment_id}/cancel"): "Anular pre-registro elegible",
        ("post", "/api/v1/public/pre-registrations"): "Crear pre-registro público",
        ("get", "/api/v1/shipments/{shipment_id}/payments"): "Consultar intentos de pago",
        ("post", "/api/v1/shipments/{shipment_id}/agency-payment"): "Registrar cobro en agencia",
        ("post", "/api/v1/shipments/prepaid"): "Admitir envío con cobro",
        ("post", "/api/v1/public/payments"): "Procesar intento online verificado",
        ("post", "/api/v1/payments/mercadopago/webhook"): "Verificar notificación de pago",
        ("post", "/api/v1/payments/{payment_id}/reconcile"): "Conciliar intento online pendiente",
        ("get", "/api/v1/public/payment-options"): "Consultar disponibilidad de checkout",
        ("post", "/api/v1/public/payment-context"): "Verificar solicitud de cobro",
        ("post", "/api/v1/public/payment-status"): "Consultar resultado online autorizado",
        ("get", "/api/v1/payments/{payment_id}/receipt"): "Consultar comprobante del pago",
        ("post", "/api/v1/payments/{payment_id}/receipt"): "Emitir comprobante del pago",
        ("get", "/api/v1/receipts/{receipt_id}/files/{kind}"): "Descargar archivo autorizado",
        ("get", "/api/v1/public/tracking/{shipment_code}"): "Consultar tracking público mínimo",
        ("post", "/api/v1/shipments/{shipment_id}/arrive"): "Recibir envío en destino",
        ("post", "/api/v1/shipments/{shipment_id}/delivery"): "Validar entrega en destino",
        ("get", "/api/v1/shipments/{shipment_id}/delivery"): "Consultar evidencia de entrega",
        ("get", "/api/v1/shipments/{shipment_id}/label"): "Generar etiqueta QR autorizada",
        ("get", "/api/v1/trucks"): "Consultar vehículos de carga",
        ("post", "/api/v1/trucks"): "Registrar vehículo de carga",
        ("get", "/api/v1/load-orders"): "Consultar órdenes de carga",
        ("post", "/api/v1/load-orders"): "Crear orden de carga",
        ("get", "/api/v1/load-orders/{order_id}"): "Consultar detalle de carga",
        ("post", "/api/v1/load-orders/{order_id}/shipments"): "Asociar paquete apto autorizado",
        ("put", "/api/v1/load-orders/{order_id}/training-placements"): "Validar correcciones de entrenamiento",
        ("post", "/api/v1/load-orders/{order_id}/actions/{action}"): "Actualizar ciclo de carga",
        ("post", "/api/v1/load-orders/{order_id}/recommend"): "Generar recomendación aceptada validada",
        ("get", "/api/v1/ml/status"): "Consultar versiones y evaluaciones",
        ("post", "/api/v1/ml/datasets"): "Preparar datos humanos válidos",
        ("post", "/api/v1/ml/benchmarks"): "Registrar comparación manual anonimizada",
        ("post", "/api/v1/ml/datasets/{version}/review"): "Documentar representatividad del conjunto",
        ("post", "/api/v1/ml/datasets/{version}/train"): "Entrenar versión supervisada identificable",
        ("post", "/api/v1/ml/models/{version}/evaluate"): "Evaluar contra referencia manual",
        ("post", "/api/v1/ml/evaluations/{evaluation_id}/activate"): "Activar evaluación aceptada explícitamente",
        ("get", "/api/v1/reports/operational.csv"): "Exportar reporte operativo autorizado",
        ("get", "/api/v1/pickups"): "Consultar recojos de agencia",
        ("post", "/api/v1/pickups"): "Registrar solicitud de recojo",
        ("post", "/api/v1/pickups/{pickup_id}/status"): "Actualizar recojo mediante transición",
        ("post", "/api/v1/public/assistant/guide"): "Guiar datos sin acciones",
        ("post", "/api/v1/public/claims"): "Registrar reclamo público validado",
        ("post", "/api/v1/public/claims/search"): "Consultar resumen público limitado",
        ("post", "/api/v1/public/claims/evidence-access"): "Autorizar evidencia del titular",
        ("post", "/api/v1/public/claims/{case_code}/attachments"): "Adjuntar imagen pública autorizada",
        ("get", "/api/v1/claims"): "Consultar reclamos y alertas",
        ("post", "/api/v1/claims"): "Registrar reclamo presencial validado",
        ("get", "/api/v1/claims/{claim_id}"): "Consultar expediente interno autorizado",
        ("post", "/api/v1/claims/{claim_id}/attention"): "Registrar primera atención responsable",
        ("post", "/api/v1/claims/{claim_id}/status"): "Transicionar expediente con validación",
        ("post", "/api/v1/claims/{claim_id}/resolutions"): "Registrar resolución sin autocertificar",
        ("post", "/api/v1/claims/{claim_id}/resolutions/{resolution_id}/verify"): "Verificar compensación con separación",
        ("post", "/api/v1/claims/{claim_id}/attachments"): "Adjuntar evidencia interna saneada",
        ("get", "/api/v1/claims/{claim_id}/attachments/{attachment_id}"): "Descargar evidencia por alcance",
    }
    actual_summaries = {
        (method.lower(), path): operation.get("summary")
        for path, path_item in app.openapi()["paths"].items()
        for method, operation in path_item.items()
        if method.lower() in {"get", "post", "put", "patch", "delete", "options", "head", "trace"}
    }

    assert actual_summaries == expected_summaries
    assert all(len(summary.split()) <= 4 for summary in actual_summaries.values())
    assert all("endpoint" not in summary.casefold() for summary in actual_summaries.values())
