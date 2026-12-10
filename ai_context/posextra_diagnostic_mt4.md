# Diagnóstico local de posición extra en MT4

En el Slave MT4 v1.17, `InpExtraPositionDiagnostics=true` sigue
automáticamente todas las posiciones de mercado visibles en el terminal.
El interruptor viene apagado. El diagnóstico se escribe en el registro
local de Experts (`MQL4/Logs`) con el prefijo `[CM POSEXTRA]`.

- Anota una vez cada apertura observada y registra los cambios de propiedad
  por canal. Indica si la posición se filtra o si queda extra, ambigua o
  emparejada. Si cambia la pareja, indica si el ticket Master anterior
  sigue en el snapshot que se está comparando.
- Registra por canal los cambios de estado del snapshot y por qué se
  suspende una comparación.
- Revisa los cierres desde el inicio del diagnóstico en el historial que
  MT4 tiene cargado. Relee el historial cuando cambia su tamaño y hasta
  cada 15 segundos con el mismo tamaño. Registra cada cierre una vez por
  sesión. La etiqueta `solo historial` significa que el EA encontró el
  cierre, pero nunca observó la posición activa. Incluye las horas de
  apertura y cierre de servidor y, si los datos históricos cumplen los
  filtros del canal, indica esa pertenencia.
- Registra la alerta, el recordatorio, el `RESUELTO`, la entrada en cola,
  los códigos HTTP y MT4 y los descartes por cola llena. Un HTTP 200 confirma
  la respuesta del servidor, no la lectura del aviso. Al reiniciar, una
  parte recuperada de la cola persistida conserva el mensaje, pero pierde
  sus metadatos de diagnóstico.

El historial puede confirmar una operación breve aunque el EA nunca la
viera abierta. De ese registro por sí solo no se deduce cuál era el estado
del Master durante la operación. Si MT4 omite un cierre del historial
cargado, el diagnóstico tampoco puede registrarlo.

El diagnóstico mantiene las reglas de comparación, el formato de los avisos,
el esquema de snapshots y el formato de la cola persistida. Omite credenciales,
IDs de cuenta y el contenido de Telegram.
