# Atribución de posiciones Copiix en el Slave MT5

Desde el Slave MT5 v1.41, `InpCopiixPositionOwnership=true` activa un
modo de monitorización en solo lectura para varios canales con comentarios
compartidos. El modo predeterminado sigue usando el comentario.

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
canal Master y los valores comparados. Las correcciones
automáticas están deshabilitadas en este modo. Las pendientes aún activas
se muestran como total Slave sin atribuir. El contrato de snapshots Master
y el formato de índice Copiix se conservan.
