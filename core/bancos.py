"""Las cuentas bancarias de la tienda (16/12/2026).

Oscar: «tenemos cuentas con 3 bancos: Banco Nacional, BAC y Davivienda». Hasta
ese día el ERP tenía una sola cuenta «Bancos» y no sabía en cuál cayó cada
cobro ni de cuál salió cada pago. Desde entonces cada documento que mueve
plata de banco guarda el suyo, y «¿Cómo vamos?» muestra entradas y salidas
por banco (decisión de Oscar: entradas y salidas, NO el saldo, porque el ERP
no ve los gastos que se pagan por fuera de él).

Reglas que dio Oscar ese día:
- El datáfono deposita en Banco Nacional: toda venta con tarjeta entra ahí.
- El número de SINPE Móvil es de Davivienda, pero hay clientes que hacen la
  transferencia a BN o a BAC: en la caja se elige, y por defecto es Davivienda.
- Lo que se le paga a un proveedor sale del banco que se elija cada vez.

La contabilidad sigue con UNA cuenta «Bancos» (1102): separar subcuentas es una
decisión del contador. El banco vive en el documento (venta, compra, pago,
depósito), que es lo que se necesita para ver la plata por banco.
"""
BN, BAC, DAV = "BN", "BAC", "DAV"

BANCOS = [
    (BN, "Banco Nacional"),
    (BAC, "BAC"),
    (DAV, "Davivienda"),
]
NOMBRES = dict(BANCOS)

# Dónde cae cada cobro si nadie dice otra cosa.
BANCO_DATAFONO = BN
BANCO_SINPE = DAV

SIN_BANCO = "Sin banco anotado"


def nombre(codigo: str) -> str:
    """Nombre para mostrar; lo viejo (antes del 16/12/2026) no tiene banco."""
    return NOMBRES.get(codigo or "", SIN_BANCO)


def valido(codigo) -> str:
    """El código si es uno de los tres; si no, cadena vacía."""
    return codigo if codigo in NOMBRES else ""
