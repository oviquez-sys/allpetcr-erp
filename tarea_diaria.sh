#!/bin/sh
# ============================================================================
#  TAREA DIARIA DEL SERVIDOR (trabajo «respaldo-diario» de DigitalOcean)
# ----------------------------------------------------------------------------
#  Corre todas las madrugadas a las 3:00 (hora de Costa Rica). Dos cosas:
#
#  1. El respaldo de la base al bucket (`respaldar`, ver RESPALDOS.txt).
#  2. El correo del resumen diario (`reporte_diario`): las ventas de ayer y la
#     lista «Avisar hoy» de clientes a los que se les acaba el alimento
#     (pedido de Oscar, 10/12/2026). Sin REPORTE_DIARIO_DESTINATARIOS y sin
#     servicio de correo configurado en este trabajo, no manda nada y solo lo
#     dice en el registro: no falla.
#
#  Por qué un script y no el comando en el panel: el panel de DigitalOcean no
#  interpreta «;», «&&» ni «||» (ver entrypoint.sh).
#
#  Sin `set -e` a propósito: si el respaldo falla, el correo igual tiene que
#  salir, y al revés. Pero la tarea termina con error si CUALQUIERA de los dos
#  falló, para que DigitalOcean la marque como fallida.
# ============================================================================

cd /app || exit 1

resultado=0

python manage.py respaldar --sin-fotos --conservar 30 || resultado=1
python manage.py reporte_diario || resultado=1

exit $resultado
