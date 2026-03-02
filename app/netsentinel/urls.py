"""Root URL configuration for the NetSentinelAI project."""

from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("anomalies.urls")),
    # django-prometheus metrics endpoint
    path("", include("django_prometheus.urls")),
]
