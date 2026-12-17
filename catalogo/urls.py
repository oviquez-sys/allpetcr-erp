from django.urls import path

from . import views, views_meta, views_promociones, views_redes, views_web

app_name = "catalogo"

urlpatterns = [
    path("", views.precios, name="precios"),
    path("<int:pk>/", views.precio_producto, name="precio_producto"),
    path("completar/", views.completar_catalogo, name="completar"),
    path("fotos/reemplazar/", views.fotos_reemplazar, name="fotos_reemplazar"),
    path("completar/excel/", views.completar_excel, name="completar_excel"),
    path("completar/subir/", views.completar_subir, name="completar_subir"),
    path("completar/confirmar/", views.completar_confirmar, name="completar_confirmar"),
    path("sin-ficha/", views.alimentos_sin_ficha, name="sin_ficha"),
    path("web/", views_web.pagina_web, name="web"),
    path("promociones/", views_promociones.lista, name="promociones"),
    path("promociones/<int:pk>/", views_promociones.detalle, name="promocion"),
    path("promociones/<int:pk>/lista/", views_promociones.lista_para_marcar, name="promocion_lista"),
    path("promociones/<int:pk>/buscar/", views_promociones.buscar, name="promocion_buscar"),
    path("catalogo-redes/", views_redes.catalogo_redes, name="redes"),
    path("catalogo-redes/<int:pk>/estado/", views_redes.catalogo_redes_estado, name="redes_estado"),
    path("catalogo-redes/<int:pk>/descargar/", views_redes.catalogo_redes_descargar, name="redes_descargar"),
    path("catalogo-redes/<int:pk>/borrar/", views_redes.catalogo_redes_borrar, name="redes_borrar"),
    path("catalogo-redes/alimentos/", views_redes.publicaciones_alimentos, name="redes_alimentos"),
    path("catalogo-redes/whatsapp/", views_meta.pantalla, name="redes_whatsapp"),
    # Pública a propósito: la lee Meta, que no inicia sesión (ver catalogo/views_meta.py).
    path("meta/<str:clave>.csv", views_meta.feed, name="feed_meta"),
    path("catalogo-redes/alimentos/<int:pk>.jpg", views_redes.publicacion_imagen,
         name="redes_alimentos_imagen"),
]
