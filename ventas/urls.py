from django.urls import path

from . import views

app_name = "ventas"

urlpatterns = [
    path("", views.pos, name="pos"),
    path("vender/", views.vender, name="vender"),
    path("producto/", views.producto_por_codigo, name="producto_por_codigo"),
    path("cliente-rapido/", views.cliente_rapido, name="cliente_rapido"),
    path("cupon/", views.cupon, name="cupon"),
    path("duracion-previa/", views.duracion_previa, name="duracion_previa"),
    path("aviso-alimento/", views.aviso_alimento, name="aviso_alimento"),
    path("manada-rapido/", views.manada_rapido, name="manada_rapido"),
    path("campana/cliente/", views.campana_cliente, name="campana_cliente"),
    path("campana/inscribir/", views.campana_inscribir, name="campana_inscribir"),
    path("pedidos-web/", views.pedidos_web, name="pedidos_web"),
    path("cambio/buscar/", views.cambio_buscar, name="cambio_buscar"),
    path("historial/", views.historial, name="historial"),
    path("tiquete/<int:factura_id>/", views.tiquete, name="tiquete"),
    path("factura/<int:factura_id>/", views.factura, name="factura"),
    path("factura/<int:factura_id>/enviar/", views.factura_enviar, name="factura_enviar"),
    path("proforma/", views.proforma_crear, name="proforma_crear"),
    path("proforma/<int:proforma_id>/", views.proforma, name="proforma"),
    path("proforma/<int:proforma_id>/enviar/", views.proforma_enviar, name="proforma_enviar"),
    path("<int:factura_id>/anular/", views.anular, name="anular"),
    path("<int:factura_id>/medio-de-pago/", views.cambiar_medio, name="cambiar_medio"),
    path("<int:factura_id>/devolver/", views.devolver, name="devolver"),
    path("cliente/<int:cliente_id>/estado-cuenta/", views.estado_cuenta, name="estado_cuenta"),
    path("cliente/<int:cliente_id>/historial-compras/", views.historial_compras, name="historial_compras"),
    path("cxc/<int:documento_id>/abonar/", views.abonar, name="abonar"),
]
