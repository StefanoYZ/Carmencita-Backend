# Asistente (RF-47/48/61/67, RNF-23)

Guía sin estado en las pantallas públicas de cotización y pre-registro:
solicita progresivamente el dato obligatorio faltante/inválido y presenta
el precio del mismo servicio de cotización. No registra, cobra ni ejecuta
herramientas por decisión de un LLM. Confirmar sigue siendo una acción del usuario.

Se reutiliza el propósito del wizard legacy y la validación determinista de
ShipmentDetails/PublicPreRegistration, no sus tarifas predeterminadas, sesiones
con PII, logs de valores ingresados o dependencia del LLM para admitir un envío.

- La guía usa los esquemas canónicos también si Groq está deshabilitado o falla.
- Los borradores se limitan al contrato del flujo y a 5 KB; no se persisten.
- Cuando todos los datos son válidos, PREREGISTER puede solicitar clasificación
  COHERENT/INCOHERENT/INCONCLUSIVE. Es orientativa, nunca una autorización.
- GROQ_ENABLED=false por defecto. Para habilitar se requiere configuración privada
  autorizada GROQ_API_KEY/GROQ_MODEL; no se ejecutaron llamadas externas reales.
- No sale texto libre: solo categoría, fragilidad, dimensiones/peso, cara base y
  términos semánticos de un diccionario cerrado. Identificadores, clientes,
  teléfonos, correos, PIN, agencias, códigos y credenciales quedan excluidos.
- Allowlist verificada inmediatamente antes de cada petición. Respuesta enum
  estricta, sin texto libre generado en la interfaz. Timeout/malformación => INCONCLUSIVE.
- Cuota Redis pública. La guía no devuelve el borrador ni secretos en su respuesta.

El enfoque deliberadamente conservador elimina más texto del necesario para
evitar exponer nombres u otros identificadores no detectables con expresiones
regulares. Una clasificación real de Groq continúa pendiente de aceptación externa.
