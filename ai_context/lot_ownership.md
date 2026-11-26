# Propiedad por lote en el Slave MT4

## El caso

Copiix puede copiar al mismo Slave MT4 estrategias de un mismo símbolo, por
ejemplo USDJPY, desde Masters distintos. Si todas sus copias llegan con el
mismo comentario y el mismo magic, la propiedad por comentario no puede decidir
de qué Master viene cada una. Hasta la v1.13 ese montaje no era posible: el
multi-master exige un comentario único por canal y el arranque se detenía.

Lo único que separa esas copias es el lote. Cada estrategia opera con un lote
fijo distinto, y el Slave lo recibe ya multiplicado.

## La regla

Desde la v1.14 del Slave MT4, `InpOwnerLots` declara los lotes Slave propios
de cada canal. Es una lista posicional con `InpMasterChannels`, como el resto de
listas multi-master:

- cada posición es una lista de reglas separadas por coma, o `*` para cualquier
  lote;
- una regla es `lote`, válida para cualquier símbolo, o `SIMBOLO:lote`, válida
  sólo para ese símbolo Slave. Hace falta cuando un Master usa en otros
  símbolos el mismo lote que otro Master usa en el símbolo compartido;
- vacío desactiva el filtro y la propiedad vuelve a ser sólo por comentario;
- una lista de otra longitud, un lote inválido o repetido, o el uso del
  parámetro sin `InpMultiMaster` detienen el arranque.

La propiedad de una operación Slave pasa a ser **comentario del canal y uno de
sus lotes**. Se decide en un único punto, `OwnsOperation`, antes de cualquier
emparejamiento. Lo usan las listas del canal, la revalidación antes de borrar
una pendiente (`StillOwnedPending`) y el recuento `COUNT`. No hay ninguna
pasada posterior que reparta copias por volumen.

Por eso un canal no puede tomar la copia de otro canal como extra, ni borrarla,
ni contarla como suya. Tampoco la segunda pasada que ignora el volumen puede
cruzar canales, porque cada canal ya sólo ve sus lotes.

Dos canales pueden compartir comentario sólo si sus reglas no se solapan. Dos
reglas se solapan si tienen el mismo lote y el mismo símbolo, o si alguna no
declara símbolo. `*` se solapa con todo.

Ejemplo real (Slave MT4 de AXI): `MASTER_124` copia USDJPY a 0.01 y
`MASTER_867` copia USDJPY a 0.05 y XAUUSD, GBPUSD y EURAUD a 0.01, todos con el
mismo comentario de Copiix:
`InpOwnerLots=USDJPY:0.01;USDJPY:0.05,XAUUSD:0.01,GBPUSD:0.01,EURAUD:0.01`. Lo mismo vale para dos comentarios que se reclaman entre sí
con `OWNER_MATCH_PREFIX` u `OWNER_MATCH_CONTAINS`. Si se solapan, el arranque
se detiene en lugar de repartir copias por el orden de la lista.

Los lotes se comparan exactos, con un epsilon que sólo absorbe ruido de coma
flotante. `InpVolumeToleranceSteps` no interviene en la propiedad.

Crear una pendiente se bloquea (`BLOQUEADO`) si el volumen Slave calculado no
está entre los lotes del canal. La copia no sería propia de nadie y se
repetiría en cada reintento.

El snapshot no cambia: es una regla sólo del lado Slave.

## Límites conocidos

- Si el Master cambia el lote de una estrategia, su copia queda sin dueño: la
  posición Master se avisa como copia faltante y la copia aparece en `COUNT`
  como operación de ningún canal configurado. Hay que actualizar
  `InpOwnerLots`.
- Un cierre parcial en MT4 cambia el lote de la copia y su comentario pasa a
  `from #ticket`. La operación restante deja de pertenecer al canal, igual
  que con la propiedad sólo por comentario.
- Dos estrategias que copien el mismo lote Slave no se pueden separar así.
  Hace falta otro lote, otro multiplicador o un comentario distinto.

## Otras correcciones de la v1.14

- La v1.13 tenía tres fragmentos de código corrupto (`Tole        PrintFormat`,
  `FileWrite(h,Queue,0)ode(` y `men      ResolveAlert`) y no compilaba desde la
  fuente.
- Con un índice de Copiix válido pero sin parejas, `ArraySort` sobre un array
  vacío producía en ejecución `incorrect start position 0 for ArraySort
  function`. Ahora sólo se ordena con dos o más tickets.

Ver [protocol_and_safety.md](protocol_and_safety.md) y [mt4_port.md](mt4_port.md).
