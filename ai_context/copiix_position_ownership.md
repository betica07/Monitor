# Atribución de posiciones Copiix en el Slave MT5

Desde el Slave MT5 v1.41, `InpCopiixPositionOwnership=true` permite vigilar
varios canales con comentarios compartidos. El modo predeterminado sigue
usando el comentario.

## Configuración

- Activar `InpMultiMaster`, `InpUseCopiixLogMatches` e
  `InpCopiixPositionOwnership` en una cuenta MT5 de cobertura.
- Configurar `InpMasterChannels`, `InpExpectedMasterAccounts`,
  `InpOwnerComments`, `InpMasterProfiles` e `InpVolumeMultipliers` en el
  mismo orden. Los comentarios pueden repetirse en este modo.
- Publicar un índice Copiix vigente por canal con
  `tools/copiix_log_matches_universal.py`. Para refrescarlo desde el EA,
  configurar `InpCopiixHelperScript` y `InpCopiixMasterDataPath` según
  [copiix_log_matching.md](copiix_log_matching.md).

## Atribución y avisos

Cada ciclo requiere snapshots de esquema 5 e índices vigentes de todos los
canales. Si falta uno, se suspende la atribución hasta poder verificar la
unicidad global. Sólo se consideran tickets Master todavía activos. Si dos
canales reclaman un ticket Slave, el ticket queda sin atribuir. Símbolo
equivalente y sentido se verifican antes de aceptar una pareja única.

El panel muestra por canal posiciones Master, parejas verificadas,
posiciones Master sin verificar y discrepancias. Una posición sin verificar
puede ser una copia aún sin enlace o una copia ausente. El monitor compara
volumen, entrada, SL y TP de las parejas verificadas con las tolerancias
existentes. Desde la v1.42, las discrepancias se avisan por operación con el
canal Master y los valores comparados. Las pendientes aún activas se muestran
como total Slave sin atribuir. El contrato de snapshots Master y el formato
de índice Copiix se conservan.

## Corrección de SL y TP desde la v1.43

Activar `InpAutoFixPositionSLTP` e `InpCopiixLinkAuthority` para corregir
únicamente los niveles habilitados que estén fuera de tolerancia. Se aplica
`InpAutoFixPersistSeconds`. Si se interrumpe la observación de la pareja,
la confirmación vuelve a empezar al recuperarla.

Antes de cada modificación, el Slave vuelve a leer los snapshots y los
índices de todos los canales configurados. Exige snapshots recientes y
confiables de las cuentas y sesiones esperadas, y un enlace único en ambos
sentidos con los mismos tickets. Comprueba de nuevo los valores de la
posición Master y la copia activa, los filtros, el símbolo, el sentido,
el volumen y la tolerancia de entrada. Rigen los permisos de trading, la
sesión de mercado, las distancias del bróker, el límite de acciones por
hora y la comprobación del resultado.

La corrección se limita a SL y TP de posiciones activas. La gestión
automática de órdenes pendientes sigue deshabilitada en este modo.

## Conciliación uno a uno de pendientes

El auxiliar alternativo `tools/copiix_log_matches_universal_reconciled.py`
mantiene el formato de los índices y la línea de comandos. Para pendientes,
compara confirmaciones de los Journals con el mismo símbolo, sentido, tipo y
precio de entrada. Busca las confirmaciones Master hasta 100 ms antes o
después del envío Copiix. Conserva los enlaces ya publicados y, entre los
candidatos libres, acepta únicamente los pares presentes en todas las
asignaciones uno a uno de tamaño máximo. Si el bróker usa otro nombre de
símbolo o cambia el precio de entrada, este criterio puede dejar un ticket
sin verificar.

Se entrega con nombre propio para permitir la comprobación mediante
`--pending-links --dry-run` sin cambiar el auxiliar que lanza el EA.
