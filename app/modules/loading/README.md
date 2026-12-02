# Carga y acomodo

RF-26–32, RF-36 y RF-68–69. SQL 011 se aplica explícitamente.

- Flota sin seeds. Identidad DRIVER activa de la agencia, nunca cuenta de login.
- Permisos de lectura elegibles: ADMIN/AGENCY_ADMIN/SECRETARY/LOADER;
  gestión y entrenamiento: ADMIN/LOADER. Flota: ADMIN. Asignaciones explícitas.
- Una orden activa por camión/conductor, paquete una vez por viaje. Admisión
  requerida, mismo origen, ruta activa, pago aprobado para cobro en origen.
  Contraentrega admite carga pendiente de cobro por decisión del usuario.
- Asociar mueve REGISTRADA -> EN_PREPARACION; salida EN_TRANSITO; recepción y
  entrega son competencia de destino. Completar exige recepción de toda la carga.
- Las posiciones son una revisión completa de hasta 100 paquetes. Bloqueo de
  orden y revisión esperada evitan actualizaciones perdidas. Al asociar otro
  paquete se invalida el plan anterior, sin borrar su historia.
- Coordenadas en cm: X largo, Y ancho, Z altura. Orientaciones LWH/WLH/LHW/HLW/
  WHL/HWL son permutaciones del largo/ancho/alto originales; la cara base
  declarada limita la rotación. Dimensiones orientadas calculadas en backend.
- Se reutilizan las reglas geométricas válidas del legacy: no solapamiento,
  soporte >=60 %, transmisión acumulada de peso, capacidades de apilado por
  fragilidad (0/0.5/1.5 veces su propio peso), sujeción longitudinal >=30 %,
  banda central antipalanca de soportes largos y contacto lateral >=35 % para
  piezas altas/delgadas. Se añade centro de masa dentro de soporte directo.
  Los umbrales son reglas del prototipo, no certificación de seguridad vial.
- Revisión rechazada se conserva. Confirmar copia a OPERATIONAL_FINAL/SELECTED,
  manteniendo HUMAN_CORRECTION/VALIDATED como etiqueta inmutable.
- Solo TRAINING admite corrección. RECOMMENDATION falla cerrada hasta evaluación
  real aceptada; ningún algoritmo heurístico se presenta como modelo entrenado.
- Cancelación automática solo para orden planificada vacía. No se borra una
  carga ni se revierte su estado para simular una descarga física.
- La interfaz proyecta las tres dimensiones a SVG y permite rotar la vista;
  muestra únicamente posiciones validadas y bloquea edición tras confirmación.

Pendiente de validación de negocio: calibrar límites de apilado, sujeción y
estabilidad con personal de estiba. No inferir datos representativos de fixtures.
