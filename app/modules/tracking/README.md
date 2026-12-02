# Tracking y entrega

- Tracking público RF-50: solo código, distritos de origen/destino, estado y
  nombre del destinatario. Sin DNI, teléfono, pagos ni eventos internos.
- QR autorizado contiene solo código operativo, nunca PIN o datos personales.
- Recepción: EN_TRANSITO -> EN_DESTINO, en agencia de destino.
  La preparación y salida pertenecen al módulo de carga, no a una API libre.
- Entrega: exige EN_DESTINO, pago APPROVED, código y PIN Argon2.
  DNI coincidente con el destinatario: valida teléfono de su ficha y registra
  nombre/teléfono desde clients, como especifica el BD ER.
  DNI distinto: registra tercero autorizado con nombre/teléfono declarado y PIN,
  sin crear ni editar el directorio maestro. La autorización se acredita por
  posesión de la clave; no se declara al tercero al registrar la encomienda.
- Cuota Redis: 5 validaciones por envío cada 15 minutos, compartida entre cuentas
  e IP; evita fuerza bruta del PIN de cuatro dígitos. Fallo de Redis bloquea.
- Evidencia inmutable y UNIQUE(shipment_id); confirmación concurrente serializada
  con bloqueo del envío. Reintento exige misma identidad, teléfono y PIN.
- PostgreSQL exige pago/arribo y consistencia diferida entre evidencia/ENTREGADA.
  No se migran firma base64 ni clave plana del legado.
