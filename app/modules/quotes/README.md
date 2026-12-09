# Cotización

Reutiliza la fórmula aditiva válida del legacy:

`base de ruta + peso_kg * precio_kg + volumen_m3 * precio_m3 + recargo fragilidad`.

- Operaciones con `Decimal`, redondeo `ROUND_HALF_UP` por componente a céntimos;
  subtotal suma componentes, IGV se redondea sobre subtotal, total = subtotal + IGV.
- Peso y dimensiones respetan la precisión del modelo objetivo; el volumen no
  puede exceder `NUMERIC(10,2)` del envío.
- Rutas direccionales entre dos agencias activas diferentes. No se asume tarifa
  inversa ni tarifa por defecto para una ruta no configurada.
- `ADMIN` configura explícitamente base, kg, m³, recargos e impuesto.
  Cada cambio crea una versión inmutable; un índice parcial permite una sola
  tarifa activa por ruta y los cambios concurrentes se serializan.
- `/quotes` requiere permiso `QUOTES_CREATE`; `/tariffs` requiere
  `TARIFFS_MANAGE` (solo ADMIN elegible).
- `/public/quotes` y `/public/destinations` no exponen clientes ni información
  de administración. Comparten cuota móvil configurable con Lua/Redis.
  `PUBLIC_QUOTE_LIMIT=30`, `PUBLIC_QUOTE_WINDOW_SECONDS=60`; exceso: 429/Retry-After,
  indisponibilidad del control: 503. La clave almacena HMAC de IP, no IP en claro.
- Una cotización no registra un envío ni aprueba pagos. Al guardar un envío se
  debe recalcular/validar el importe en el servidor; nunca aceptar totales del navegador.

No se cargan tarifas operativas en migraciones ni startup. Los valores del
legacy solo se usan como datos sintéticos de pruebas hasta que el operador
configure tarifas reales.
