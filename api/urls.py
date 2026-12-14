from django.urls import path

from .views import HealthCheckView, RoutePlanView

urlpatterns = [
    path("health/", HealthCheckView.as_view(), name="health-check"),
    path("routes/", RoutePlanView.as_view(), name="route-plan"),
]
