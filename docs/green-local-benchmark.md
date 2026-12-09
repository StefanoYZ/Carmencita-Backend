# Green Software — benchmark local reproducible

Este protocolo permite comparar una optimización sin despliegue, base de negocio,
servicios externos ni información personal. Es un benchmark **sintético del núcleo
de predicción de acomodo**, no aceptación comercial del modelo ni medición SCI.

## Mejora implementada

- Dentro de una predicción se reutilizan los cinco vecinos de paquetes con la
  misma combinación de características normalizadas.
- La caché existe solo durante esa llamada, no se comparte entre modelos,
  agencias, solicitudes ni procesos. No se modifica el modelo serializado.
- Cada paquete conserva su validación de cara base y sus restricciones físicas.
- La conversión del paquete a valores Decimal se hace una vez, no en cada intento
  de posición/orientación. Las dimensiones del camión también se reutilizan.
- Reutilizar un modelo ya entrenado no inicia tracker energético ni escribe un
  perfil de entrenamiento ficticio; solo el entrenamiento real se instrumenta.

## Comparación A/B

```powershell
python -m scripts.green_benchmark
# Valores por defecto explícitos:
python -m scripts.green_benchmark --repetitions 30 --groups 360 --packages 24 --memory-repetitions 3
```

Requiere el entorno backend, pero no abre conexiones a PostgreSQL/Redis ni llama
proveedores. El reporte se guarda con acceso restringido fuera de Git/vault, bajo
el directorio privado de recuperación/reportes de la cuenta.

1. Se generan grupos y paquetes sintéticos deterministas, sin extraer negocio.
2. Se prepara el mismo modelo en memoria y se registran hashes de entradas.
3. Se ejecuta el mismo predictor con reutilización de vecinos desactivada (A) y
   activada (B). No se desactivan validaciones para favorecer la variante optimizada.
4. Hay dos escenarios: características repetidas y características distintas.
   El segundo permite detectar sobrecosto cuando no hay oportunidad de reutilizar.
5. Una llamada de calentamiento por variante/escenario queda fuera de las muestras.
6. Se alternan pares AB/BA para no ejecutar siempre primero la misma variante.
7. Se registran duración y CPU del proceso; memoria se mide en corridas separadas
   con tracemalloc para no confundir su sobrecosto con la latencia normal.
8. Cada resultado debe colocar todos los paquetes, superar las reglas físicas y
   coincidir exactamente en posiciones/orientaciones/orden con la otra variante.
9. Una predicción incompleta o distinta invalida la comparación; no genera una
   afirmación de eficiencia.

La referencia es **la misma implementación con la reutilización de vecinos
desactivada**, no una versión productiva histórica ni el trabajo manual de estiba.
Ambas variantes comparten las conversiones Decimal fuera del bucle interno; por
eso el porcentaje A/B aísla la reutilización y no cuantifica todas las mejoras.

## Métricas y trazabilidad

El reporte conserva muestras crudas, media, mediana, p95, dispersión, mínimo/máximo,
repeticiones, escenario, tamaño del modelo, hashes del dataset/layout y del código,
versión de Python, sistema y cantidad lógica de CPU. No incluye hostname, usuario,
credenciales, rutas de datos privados o identificadores comerciales.

- CPU de proceso puede incluir actividad concurrente de ese mismo proceso; ejecutar
  el benchmark en su propio proceso, sin pruebas/builds simultáneos.
- La resolución efectiva del contador CPU puede producir ceros en tareas breves:
  no equivalen a consumo eléctrico cero. No extrapolar diferencias pequeñas.
- El pico de asignaciones Python no es RSS ni memoria física total y no incluye
  necesariamente objetos creados antes de iniciar tracemalloc.
- La caché puede aumentar memoria temporal. El reporte muestra ese costo y también
  conserva resultados desfavorables; no se presume que todas las métricas mejoren.
- La duración máxima de 30 s por predicción sirve para evitar truncar el ensayo,
  no modifica el límite operativo de la API ni garantiza su rendimiento real.
- `VERIFIED_SYNTHETIC_LOCAL_COMPARISON` significa comparación válida, no que todos
  los escenarios hayan mejorado ni que se haya aceptado el modelo.

Energía, emisiones y SCI permanecen **nulos / NOT_MEASURED**. No se convierten
segundos o bytes en kWh mediante factores inventados.

## Pruebas automatizadas y evidencia

- Equivalencia de layout y entradas intactas.
- Una búsqueda por característica repetida, en lugar de una por paquete.
- Caché nueva por invocación; sin estado global ni reutilización entre modelos.
- Caras base diferentes y características distintas conservan la validación.
- Límites del benchmark y rechazo de layouts incompletos.
- El modelo reutilizado no reentrena ni inicia instrumentación innecesaria.

Las pruebas funcionales no exigen un porcentaje de velocidad: sería inestable en
CI. Los porcentajes proceden de la corrida local y deben citarse junto a sus
escenarios, muestras, entorno y limitaciones.

## Instrumentación energética opcional

Durante la validación del 2026-12-02, Windows bloqueó la creación del entorno aislado con
`WinError 4551` (Control de aplicaciones). No se instaló CodeCarbon ni se eludió la
protección. El siguiente paso energético requiere un entorno compatible/autorizado,
ubicación real de cómputo y validación del SDK; no depende de desplegar Carmencita.

Ver también [Green Software](green-software.md). Los resultados sintéticos no
sustituyen el dataset/protocolo representativo exigido para aceptar ML.
