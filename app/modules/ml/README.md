# Entrenamiento y evaluación (RF-33–37)

Pipeline implementado; **no existe todavía un modelo aceptado con datos reales
representativos**. No se habilitan recomendaciones sin evaluación y activación.

1. Preparar snapshot desde correcciones HUMAN_CORRECTION/VALIDATED de órdenes
   confirmadas. Se revalida geometría, se excluye incompleto/inválido y no se
   exportan documentos, nombres, teléfonos, códigos operativos ni usuarios.
   Los paquetes se reindexan por grupo; la clave de grupo es HMAC de la orden.
2. Snapshot JSON versionado por SHA-256. División 70/15/15 por órdenes, nunca
   separando paquetes de una misma orden. No se modifica el contenido después.
3. Entrenamiento supervisado nearest-neighbor de orientaciones/posiciones humanas
   normalizadas, hasta 10 000 ejemplos por muestreo determinista. No pickle ni
   ejecución de archivos de modelo. Se usa la validación física como restricción,
   no se presenta una heurística sin etiquetas como modelo entrenado.
4. Evaluación sobre la partición de prueba independiente. Registra cantidades,
   utilización, mejora relativa, fit_ratio, violaciones y duración; conserva
   versión del modelo y dataset. Validación se reserva para análisis/tuning;
   no se tunean parámetros usando la partición de prueba.
5. ACCEPTED exige >=30 órdenes de prueba, revisión humana explícita de
   representatividad, cero violaciones, >=95 % de paquetes respecto del manual
   y >=15 % de mejora de utilización. Sin esos datos es INCONCLUSIVE o REJECTED.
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
