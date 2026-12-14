from django.contrib import admin
from django.urls import include, path

from api.views import route_map

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/", include("api.urls")),
    path("map/", route_map, name="route-map"),
]
