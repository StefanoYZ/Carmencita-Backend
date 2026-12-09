# ML supervisado de acomodo y condición de reemplazo

## Qué se completó

El motor nuevo es un árbol **CART multisalida entrenable**, implementado en
`app/modules/ml/supervised.py`. Aprende umbrales y divisiones del árbol, coordenadas
normalizadas y distribución de orientaciones en hojas. No memoriza una lista de
vecinos para hacer inferencia ni presenta reglas fijas como entrenamiento.

No es una red neuronal. CART es aprendizaje supervisado; no se necesita una red
para cumplir RF-34. Se implementa en Python puro para no introducir dependencias
nativas nuevas ni eludir las protecciones del entorno Windows. Las pruebas
incluyen una partición con solución SSE conocida y cambios de etiquetas que
cambian el árbol y sus predicciones.

La recomendación sigue siendo ML con **restricciones físicas obligatorias**:
el árbol puntúa posiciones/orientaciones candidatas y la geometría rechaza peso,
colisiones, límites, caras base, soporte, fragilidad e inestabilidad. Eliminar
esas restricciones sería incorrecto, no una migración a ML.

Las coordenadas aprendidas priorizan anclajes de frontera (origen/caras de cajas
ya colocadas). No se usan directamente las medias regresadas como nuevos puntos
interiores: eso puede dejar huecos inutilizables en un vehículo ajustado.

## Entrenamiento reproducible

1. División determinista SHA-256 por orden: 70% entrenamiento, 15% validación y
   15% prueba. Se rechazan claves de orden duplicadas.
2. Características disponibles antes del acomodo: dimensiones/peso relativos al
   camión, fragilidad, cara base codificada, rango de volumen del paquete,
   cantidad y volumen/peso total ofrecido. No hay coordenadas reales ni rango
   calculado desde etiquetas en las entradas.
3. Objetivo conjunto: error cuadrático sobre tres coordenadas normalizadas y
   orientación one-hot. Ganancia SSE para seleccionar divisiones; cada división
   deja al menos dos ejemplos por rama, hasta 32 umbrales por característica.
   Un conjunto mínimo puede producir solo una hoja raíz.
4. Profundidades 2/4/6 se ajustan solo con entrenamiento y se seleccionan con
   pérdida en validación. En empate se elige el árbol menos profundo.
5. Sin órdenes de validación se usa profundidad fija 2 y se registra
   `validationUsed=false`; no se presenta como selección validada.
6. Límites: 2–1000 órdenes, 1–100 paquetes por orden y hasta 10 000 ejemplos de
   entrenamiento mediante muestreo determinista. Entradas no finitas, duplicadas
   o etiquetas físicamente inválidas se rechazan.
7. El modelo contiene árbol, nombres de características, configuración, pérdida
   de validación y hashes de las particiones de entrenamiento/validación.
   Las etiquetas de prueba no intervienen en entrenamiento ni selección.
8. Serialización JSON, nunca pickle ni ejecución de archivos de modelo. Versiones
   nuevas `ml2-<SHA256>`; se reusa una versión para dataset/implementación idénticos.

El proceso de búsqueda es acotado a cuatro segundos, con hasta 100 paquetes. Un
resultado parcial no habilita salida. Ese presupuesto no acredita por sí solo
rendimiento bajo concurrencia productiva.

## Resolver la línea base manual sin inventar mejora

Las órdenes humanas confirmadas contienen todos sus paquetes acomodados. Sobre
ese mismo conjunto, ML no puede aumentar 15% el volumen de objetos ya cargados.
No se cambió RF-35 ni se sustituyó volumen ocupado por otro indicador favorable.

El protocolo `offered-cargo-manual-v1` registra por orden:

- `groupKey`: hash/pseudónimo irreversible, sin código ni ID operativo.
- `truck`: dimensiones interiores y capacidad.
- `packages`: **todos** los paquetes candidatos ofrecidos, reindexados 1..N.
- `positions`: etiquetas humanas válidas para entrenar, independientes de las
  predicciones; pueden pertenecer a un subconjunto de los candidatos.
- `manualPositions`: resultado manual observado para ese conjunto ofrecido.
  Puede ser parcial, pero no se deben quitar posiciones para favorecer a ML.
- Fuente del conjunto: `HUMAN_BENCHMARK` o `SYNTHETIC`.

El protocolo debe fijar antes del ensayo el conjunto ofrecido, vehículo, reglas,
tiempo disponible, criterio manual y población/rangos representados. La evidencia
de captura y procedencia debe conservarse de forma privada y ser revisada por el
responsable; una etiqueta de fuente por sí sola no demuestra procedencia humana.
No usar predicciones ML como si fueran correcciones humanas.

### Registro autorizado

`POST /api/v1/ml/benchmarks` exige `ML_MANAGE`, valida geometría y un esquema
estricto, conserva snapshot inmutable y no modifica negocio ni activa modelos.
Acepta snake_case o camelCase en este formato científico. Campos desconocidos
(documentos, teléfonos, nombres, descripciones, etc.) se rechazan.

La interfaz Carga → Entrenamiento y evaluación permite seleccionar el JSON.
El esquema completo está en `/openapi.json` (`BenchmarkInput`); el archivo tiene
esta estructura, donde `groups` debe contener al menos dos órdenes completas:

```json
{
  "source": "SYNTHETIC",
  "protocol": "offered-cargo-manual-v1",
  "groups": []
}
```

El fragmento anterior ilustra la cabecera, **no es un dataset válido/importable**.
No se genera una revisión representativa por importar un archivo. Se requiere
revisión autenticada separada y nota metodológica; el origen sintético bloquea
esa certificación. Para 30 órdenes de prueba hacen falta aproximadamente 200
órdenes totales con este split.

## Evaluación pareada y aceptación

Se verifica que los hashes de entrenamiento/validación correspondan al dataset.
Sobre las mismas órdenes de prueba se alterna el orden de ejecución de:

1. ML CART entrenado.
2. Modelo anterior de cinco vecinos cercanos.
3. Ablación sin aprendizaje, con la misma búsqueda y reglas físicas.

Se conservan cantidades, volumen ocupado, violaciones, tiempo y CPU por orden y
agregados. La ablación no se presenta como reproducción del servicio legacy.
La evaluación tiene plazo global; si no termina el holdout es inconclusa.

Se conserva RF-35: al menos 30 órdenes representativas revisadas, cero
violaciones, >=95% de paquetes frente al manual y >=15% más volumen ocupado.
Además no se permite compensar regresiones individuales frente a referencias
con un agregado favorable, ni aceptar simulaciones fuera del plazo de 5 s.
`manual_corrections` no observado es nulo, no cero inventado.

Los tests sintéticos comprueban la fórmula y la seguridad del flujo; no son
aceptación comercial. Fuente sintética fuerza evaluación INCONCLUSIVE en el
servicio incluso si alguien modifica el flag de revisión en una fixture.

## Comparación local con código legacy real

```powershell
python -m scripts.ml_compare --synthetic
python -m scripts.ml_compare --synthetic --legacy-root C:\ruta\CarmencitaExpress-Backend
python -m scripts.ml_compare --input C:\ruta\benchmark-anonimizado.json --legacy-root C:\ruta\CarmencitaExpress-Backend
```

Sin DB, Redis, cloud, instalación legacy ni activación. Ejecutar sin tests/builds
simultáneos para reducir ruido. Los reportes privados incluyen hashes del dataset,
modelo, implementación y código legacy, parámetros, entorno y métricas.
El generador cubre suelo holgado, suelo ajustado, apilamiento con soporte/carga
superior y diferentes caras base; sigue siendo sintético y no representativo.

El adaptador corre en otro intérprete aislado, sin secretos heredados ni escritura
de bytecode. Carga exclusivamente los núcleos `order_packages/find_placement` de
FIRST_FIT, BEST_FIT, BEST_FIT_DECREASING, WORST_FIT, MINIMAX y MAXIMIN.
No importa repositorios de BD ni `.env`, y no modifica el legacy.

Se transforma explícitamente su sistema de ejes al actual y se revalida con la
misma geometría. Un resultado incompatible no se convierte en cero violaciones.
Los seis motores usan el mismo conjunto de paquetes/vehículo y un presupuesto
de cuatro segundos. Se registra cualquier exceso.

La revalidación estricta puede señalar diferencias de precisión float/Decimal o
dependencias de la orquestación ausente. Esos resultados no permiten atribuir
automáticamente un defecto a la aplicación legacy completa. Los tiempos de una
sola corrida son descriptivos, no una garantía estadística; CPU breve puede
mostrar ceros por granularidad, nunca evidencia de energía cero.

**Límite esencial:** destinos/prioridades se fijan en el adaptador porque el
dataset nuevo no contiene el contrato logístico legacy. El adaptador no replica
su orquestación progresiva/rutas ni todos sus endpoints experimentales; por tanto
esta comparación de núcleos no demuestra superioridad de toda la aplicación.
No utilizar tiempos de arranque del proceso como tiempo del motor.

## Condición solicitada antes de retirar el motor anterior

El usuario pidió eliminarlo **después** de demostrar que ML es mejor. No basta
una mejora de tiempo sintética, un empate de volumen ni pasar tests.
Se requiere evidencia representativa, alcance comparable y ausencia de regresiones
físicas/operativas, además de los criterios de aceptación vigentes.

Mientras falte esa evidencia, `replacement_eligible=false` y
`legacyRemovalAuthorized=false`. Se conserva la referencia anterior y la historia;
no se borra el legacy, no se alteran evaluaciones previas y no hay fallback
silencioso en nuevas recomendaciones. Eliminar las referencias será un incremento
verificado posterior cuando se cumpla la condición, preservando las reglas físicas.

La herramienta local no declara representatividad automáticamente, tampoco para
un archivo etiquetado HUMAN_BENCHMARK. La aceptación requiere el procedimiento
autenticado y la revisión de evidencia real. Energía y SCI siguen sin medir.
