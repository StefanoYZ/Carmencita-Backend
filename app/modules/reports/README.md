# Reportes operativos (RF-44)

Exportación CSV UTF-8/BOM desde filtros SQL autorizados. No requiere nueva tabla.

- Permiso REPORTS_EXPORT exclusivo de ADMIN en el catálogo aprobado.
- Fechas inclusivas de negocio America/Lima, máximo 31 días y 10 000 filas;
  un resultado excesivo se rechaza, no se recorta silenciosamente.
- Filtros de estado, código exacto y agencia. El servicio también impone alcance
  por agencia como defensa adicional si la política incorpora otro rol.
- Proyecta código, estado, agencias, modalidad, peso, precio histórico y monto
  realmente aprobado; no interpreta recibos como evidencia de pago ni recalcula
  precios con tarifas vigentes como hacía el legado.
- Sin nombres, documentos, teléfonos, claves, referencias bancarias o tokens.
- Neutraliza fórmulas/caracteres de control en celdas y descarga no cacheable.
- Se conserva el propósito del reporte legacy, no su carga completa en memoria,
  contrato obsoleto, emisor hardcodeado ni dependencia de PDF/XLSX innecesaria.
