# Entrenamiento y evaluación (RF-33–37)

Pipeline implementado; **no existe todavía un modelo aceptado con datos reales
representativos**. No se habilitan recomendaciones sin evaluación y activación.

1. Preparar snapshot desde correcciones HUMAN_CORRECTION/VALIDATED de órdenes
   confirmadas. Se revalida geometría, se excluye incompleto/inválido y no se
   exportan documentos, nombres, teléfonos, códigos operativos ni usuarios.
   Los paquetes se reindexan por grupo; la clave de grupo es HMAC de la orden.
2. Snapshot JSON versionado por SHA-256. División 70/15/15 por órdenes, nunca
   separando paquetes de una misma orden. No se modifica el contenido después.
3. Entrenamiento **CART multisalida** de coordenadas normalizadas y preferencias
   de orientación. Aprende divisiones/umbrales y valores de hoja por reducción de
   error cuadrático; elige profundidad 2/4/6 con las órdenes de validación. No es
   una heurística rebautizada ni una red neuronal. Hasta 10 000 ejemplos por
   muestreo determinista; parámetros JSON sin pickle ni librerías nativas nuevas.
4. Evaluación sobre la partición de prueba independiente. Registra cantidades,
   utilización, mejora relativa, fit_ratio, violaciones y duración; conserva
   versión del modelo y dataset. Validación se reserva para análisis/tuning;
   no se tunean parámetros usando la partición de prueba. Además compara de forma
   pareada con vecinos anteriores y búsqueda sin aprendizaje, conservando regresiones.
5. ACCEPTED exige >=30 órdenes de prueba, revisión humana explícita de
   representatividad, cero violaciones, >=95 % de paquetes respecto del manual
    y >=15 % de mejora de utilización, sin regresiones por orden frente a las dos
    referencias locales y dentro del plazo de simulación. Sin evidencia suficiente
    es INCONCLUSIVE o REJECTED. Una aceptación no autoriza borrar el legacy.
6. Activación administrativa explícita de una evaluación aceptada; permite volver
   a otra versión aceptada. La recomendación carga esa versión, revalida cada
   posición y no permite editar en modo RECOMMENDATION. Acomodo incompleto no
   habilita salida. Búsqueda por orden limitada a cuatro segundos y 100 paquetes.

## Límites reales que no deben ocultarse

- Los fixtures son sintéticos, no un dataset representativo.
- Treinta órdenes **de prueba** con split 70/15/15 requieren aproximadamente
  200 órdenes etiquetadas; treinta órdenes totales no satisfacen este criterio.
- Con un baseline manual que ubica todos los mismos paquetes, el volumen ocupado
  es idéntico: no se puede inventar una mejora del 15 %. Se necesita un protocolo
  aprobado con conjuntos candidatos y baseline manual comparables para medir
  mejoras reales. El pipeline no cambia la fórmula ni aprueba por omisión.
- No hay aprobación automática de representatividad. El operador debe revisar
  rangos físicos, vehículos, fragilidad, destinos y procedencia real; su nota
  metodológica no debe contener PII.
- Evaluaciones/modelos son inmutables. Conservar por cinco años conforme al BD ER;
  no se ejecutan purgas al iniciar la aplicación.
- Revisión del dataset se bloquea después de evaluarlo. Una ampliación de
  etiquetas produce otra versión y requiere nueva evaluación.
- La evaluación completa tiene un presupuesto acotado; si no procesa todo el
  holdout no acepta. El requisito de cinco segundos aplica a cada simulación.

## Modelo v2 y protocolo manual independiente

- Nuevos entrenamientos generan `ml2-<SHA256>` / `supervised-cart-packing-v2`.
- El predictor usa solo el modelo seleccionado explícitamente; no tiene fallback
  silencioso al modelo anterior. Las versiones `nn1` se conservan para comparación
  e historial hasta demostrar la condición de reemplazo solicitada por el usuario.
- `POST /ml/benchmarks`, protegido por `ML_MANAGE`, registra snapshots estrictos
  anonimizados: paquetes ofrecidos, etiquetas `positions` y resultado manual
  independiente `manualPositions`. La importación no modifica envíos/órdenes.
- Los paquetes se reindexan 1..N por orden; claves de orden solo hashes. Campos
  personales, texto libre y IDs operativos quedan fuera del esquema.
- Fuente `SYNTHETIC` nunca puede certificarse como representativa ni habilitar
  recomendaciones, aunque cumpla una fórmula numérica.
- La interfaz permite registrar esos archivos y ver las comparaciones. Las
  reglas físicas se mantienen siempre, no son un motor antiguo a eliminar.

Ver [protocolo, formato y comparación con legacy](../../../docs/ml-supervised.md).
