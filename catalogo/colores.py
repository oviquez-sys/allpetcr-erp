"""Colores disponibles de un producto (11/12/2026, pedido de Oscar).

Un texto opcional en el producto, «Rojo, Azul, Negro», que se llena al cargar
la factura (Recibir mercadería y la carga desde Excel/.zip) o al editar el
producto (Ajustes de inventario, admin). La API lo entrega como lista
(`colores`), vacía si no tiene; la web lo va a mostrar como botones.

Se guarda como texto y no en una tabla aparte a propósito: hoy es solo para
mostrar, no se lleva inventario por color. Si un día se quiere existencia
por color, cada color tiene que ser su propio producto (como las tallas).
"""
import re

MAXIMO = 200
_SEPARADORES = re.compile(r"[,;/\n|]+")


def lista(texto) -> list:
    """«rojo, Azul ; negro» → ["Rojo", "Azul", "Negro"]: sin vacíos ni
    repetidos (sin importar mayúsculas), cada uno con mayúscula inicial."""
    salida, vistos = [], set()
    for parte in _SEPARADORES.split(texto or ""):
        c = " ".join(parte.split())
        if not c:
            continue
        c = c[0].upper() + c[1:]
        if c.lower() not in vistos:
            vistos.add(c.lower())
            salida.append(c)
    return salida


def normalizar(texto) -> str:
    """Lo que se guarda: la lista separada por «, » (cabe en el campo)."""
    t = ", ".join(lista(texto))
    return t[:MAXIMO].rstrip(", ")
