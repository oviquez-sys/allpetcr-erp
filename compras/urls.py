from django.urls import path

from . import views

app_name = "compras"

urlpatterns = [
    path("", views.nueva, name="nueva"),
    path("registrar/", views.registrar, name="registrar"),
    path("producto-nuevo/", views.producto_nuevo, name="producto_nuevo"),
    path("<int:compra_id>/anular/", views.anular, name="anular"),
    path("proveedores/", views.proveedores, name="proveedores"),
    path("proveedores/<int:proveedor_id>/pagar/", views.pagar_proveedor, name="pagar_proveedor"),
    path("proveedores/excel/", views.proveedores_importar, name="proveedores_importar"),
    path("carga-masiva/", views.carga_masiva, name="carga_masiva"),
    path("carga-masiva/plantilla/", views.carga_masiva_plantilla, name="carga_masiva_plantilla"),
    path("carga-masiva/confirmar/", views.carga_masiva_confirmar, name="carga_masiva_confirmar"),
]
