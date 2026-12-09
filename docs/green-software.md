# Green Software — implementación y límites de evidencia

## Qué se verificó

Los cuatro anexos de Descargas describen **Smart Inspect**. Son referencia de
estructura, no resultados de Carmencita. No se copiaron sus 28 informes/mes,
kWh, emisiones evitadas, calificaciones ambientales, porcentajes de disponibilidad
ni infraestructura Netlify/Render/Neon/Groq como hechos de este proyecto.

En el checkout legacy revisado se encontraron sondas, timeouts, reducción de
movimiento y scripts JSON de respaldo, pero no instrumentación CodeCarbon.
`Greenter` (SUNAT) o variables CSS llamadas GREEN no acreditan Green Software.
No se afirma que una función esté ausente de cualquier otra copia histórica.

## Cinco pilares y estado

| Pilar | Carmencita implementado | Límite actual |
|---|---|---|
| Eficiencia energética | UI por rutas bajo demanda, sin polling/rotación 3D continua; timeouts; algoritmos acotados; reutilización de modelo para dataset/algoritmo sin cambios; liveness sin DB | Ahorro de bytes/reprocesamiento verificable, no equivalencia automática a kWh ahorrados |
| Eficiencia de carbono | Cálculo explícito por energía × intensidad física de red; emisiones incorporadas/unidad funcional separadas; sin offsets dentro de SCI | Faltan inventario real completo, consumo remoto y emisiones incorporadas asignadas |
| Carbon awareness | Sin tareas pesadas automáticas ni inferencia persistente; preparación/entrenamiento bajo acción explícita | No hay desplazamiento temporal/geográfico automático validado ni datos de intensidad en tiempo real |
| Eficiencia de hardware | ML ligero serializado como JSON, sin servidores GPU obligatorios; clientes web estándar, movimiento reducido | Vida útil, utilización física y contratación energética no se prueban con código |
| Medición | Perfiles opcionales persistidos en PostgreSQL; exportación agregada; adaptador CodeCarbon **offline opcional**; cálculo trazable de inventario | Sin telemetría energética física del cloud/Groq y sin aceptación del SDK contra hardware representativo |

## Perfiles persistidos, sin PII

Aplicar SQL 016 explícitamente antes de habilitar:

```dotenv
RESOURCE_METRICS_ENABLED=true
CODECARBON_ENABLED=false
```

Se instrumentan `ML_PREPARE`, `ML_TRAIN`, `ML_EVALUATE` y `ML_RECOMMEND`.
`resource_measurements` guarda solo etiqueta cerrada, resultado, tiempo de pared,
CPU de la ventana del **proceso backend**, energía/emisiones opcionales y fecha.
No almacena actor, documento, código de envío, payload, prompt, token, URL ni texto
de excepciones. No se añade instrumentación a cada healthcheck o tecla del usuario.

Un error funcional se registra como tal y se vuelve a lanzar sin sustituirlo.
Si falla la telemetría, no se revierte el negocio: se emite una advertencia fija,
sin detalles privados de conexión.

Reutilizar un modelo ya existente no inicia el tracker ni genera un nuevo perfil
de entrenamiento. `ML_TRAIN` registra entrenamiento ejecutado, no el número de
solicitudes que consultan/reutilizan el modelo.

Las ventanas pueden incluir trabajo concurrente del mismo proceso: no atribuir
su CPU/energía exclusivamente al usuario o tarea ni sumar ventanas superpuestas
como si fueran consumo total del sistema.

```powershell
python -m scripts.green_report resources --days 30
```

Exporta grupos por operación/resultado/estado energético, con conteos y promedios.
La lectura actual está restringida al desarrollo local aislado. El reporte privado
queda fuera de Git y Obsidian. El operador debe definir retención/ventanas y vigilar
el crecimiento; no hay purga ni monitor externo automático.

## Energía opcional: estimación, nunca cero ficticio

Las dependencias opcionales están separadas:

```powershell
python -m pip install -r requirements-green.txt
```

Solo si el entorno es compatible, tras revisar dependencias y ubicación de cómputo:

- `CODECARBON_ENABLED=true`, con `CODECARBON_COUNTRY_ISO_CODE` ISO-3 del **host de
  cómputo real**, no del cliente o la empresa por nacionalidad.
- Adaptador `OfflineEmissionsTracker`, sin consultas de geolocalización, sin envío
  a API y sin CSV local efímero. Los valores resultantes se persisten en PostgreSQL.
- `NOT_MEASURED`: medición energética desactivada, valores nulos.
- `UNAVAILABLE`: SDK/host/configuración no disponibles o ventana ya ocupada,
  valores nulos. No se transforma un fallo de medición en cero emisiones.
- `ESTIMATED_PROCESS_WINDOW`: estimación offline de la ventana del backend,
  **no** lectura de medidor ni energía de aceleradores remotos.

Una exclusión mutua evita iniciar dos trackers instrumentados simultáneos; no
elimina otros trabajos del proceso y no convierte muestras cortas en mediciones
de alta precisión. Se requiere validar muestreo/calibración/overhead con el SDK
y hardware autorizados antes de afirmar un resultado energético real.

No se instaló ni se aceptó hardware de medición por activar esta integración.
No desactivar controles de Windows si una dependencia opcional falla.

## Inventario, SCI y unidad funcional

```powershell
python -m scripts.green_report inventory --input "<inventario autorizado.json>"
```

El esquema `app/core/environmental.py` exige componentes acotados, kWh,
`physicalGridGco2PerKwh`, procedencia (`METER`, `PROVIDER_REPORT`, `MODEL`) y una unidad
funcional Carmencita (`admitted_shipment`, `delivered_shipment`, `completed_load_order`).
La cantidad debe ser positiva. No acepta componentes duplicados ni campos de offsets.

- `O = Σ(E_kWh × I_gCO2/kWh)`.
- Intensidad operativa parcial = `O / R`.
- SCI calculable = `(O + M) / R`, solo con frontera completa, unidades verificadas
  y emisiones incorporadas suministradas. Si falta evidencia, SCI queda nulo.
- Los resultados se identifican como **cálculos desde entradas suministradas, no
  certificación**; una entrada modelada no se convierte en medición.
- Papel evitado, viajes evitados, créditos renovables y compensaciones corporativas
  se documentan aparte. No reducen la puntuación propia del software por resta.

No hay inventario real completo ni ahorro de transporte aceptado. El pipeline ML
sigue INCONCLUSIVE hasta cumplir los criterios operativos representativos.

## Relación con disponibilidad

No se activaron keep-alives, entrenamiento periódico ni servicios cloud de pago.
La política de suspensión/región/monitorización se aprueba junto al objetivo de
disponibilidad: mantener servicios despiertos puede aumentar energía y costo.
El proceso de [recuperación](availability-recovery.md) protege datos y objetos,
sin afirmar que un ping pruebe un SLA mensual.

## Mejora local reproducible del predictor

El predictor reutiliza vecinos para características idénticas dentro de la misma
llamada y evita conversiones Decimal en cada candidato. No mantiene caché global
ni omite las comprobaciones físicas. El [protocolo A/B local](green-local-benchmark.md)
incluye características repetidas y distintas, equivalencia exacta de layout,
muestras crudas, CPU/tiempo y memoria Python en corridas separadas.

El instrumento sirve para comprobar una optimización sin despliegue; no mide
energía, no acepta modelos y no equivale a una línea base comercial representativa.
