# Pagos

## Cobros en agencia

- El personal registra únicamente un cobro ya recibido (`collected=true`).
  Esta operación no llama ni simula un terminal de tarjeta o Yape.
- Medio `CASH`, `CARD` o `YAPE`; tarjeta/Yape requieren referencia de operación.
- Importe calculado por servidor desde el snapshot de cotización.
- Pago en origen: remitente como pagador, formalización atómica de pre-registro
  o admisión presencial con cobro en `/shipments/prepaid`.
- Contraentrega: únicamente en `EN_DESTINO`, agencia de destino y destinatario como pagador.
- UUID idempotente, referencia externa única y un solo pago aprobado/pendiente por envío.
- Checks/triggers PostgreSQL verifican pagador, importe, terminalidad y bloqueo de precio.

## Online

- **Deshabilitado por defecto. Sin simulador de aprobaciones.**
- Adaptador Payments API reutiliza el contrato válido del legacy, no sus
  importes del navegador, idempotencia aleatoria ni nombres de prueba como resultado.
- Configurar fuera de Git: `MERCADOPAGO_SANDBOX_ENABLED`,
  `MERCADOPAGO_ACCESS_TOKEN`, `MERCADOPAGO_WEBHOOK_SECRET`,
  `MERCADOPAGO_TEST_ACCOUNT_ID`, clave pública y URL HTTPS de notificación.
- Antes de enviar un cobro, `/users/me` debe identificar la cuenta de pruebas
  configurada y contener `test_user`. No se infiere sandbox por prefijo del token.
- Solo se aceptan respuestas `live_mode=false`, moneda PEN y monto/referencia/medio
  coincidentes. No existe un interruptor para habilitar cobros productivos.
- El backend recibe tokens del SDK; nunca PAN/CVV, claves Yape ni OTP.
- La pantalla pública usa el SDK oficial para tokenizar tarjetas/Yape, solo
  cuando el entorno lo habilita. En el entorno actual no se carga el SDK ni se cobra.
- El intento PENDING se conserva antes de red. Timeout no significa rechazo:
  queda pendiente y bloquea edición, anulación y nuevos cobros hasta conciliar.
- Conciliación consulta al proveedor por ID o referencia mercantil UUID sin
  reenviar tarjetas/tokens ni generar otro cobro.
- Webhook: firma HMAC, timestamp configurable, consulta autenticada al proveedor;
  el estado declarado por el cuerpo de la notificación no autoriza una aprobación.
- Consultas públicas requieren código aleatorio de pre-registro más documento del
  remitente; DTO sin datos personales. Cuota compartida configurable con Redis.

## Evidencia y límites

Los tests del adaptador/webhook/checkout usan `httpx.MockTransport` y SDK simulado
exclusivamente en tests. No equivalen a validación real de Mercado Pago/Yape.
No se suministraron credenciales externas ni se realizaron cobros. La API
Payments es legacy en la documentación actual: revisar compatibilidad de la
cuenta autorizada antes de promover; no migrar a Orders silenciosamente.

Referencias:
- https://www.mercadopago.com.pe/developers/es/docs/checkout-api-payments/integration-configuration/yape
- https://www.mercadopago.com.pe/developers/es/docs/your-integrations/notifications/webhooks
