from django.contrib import admin

from .models import NetworkAnomaly


@admin.register(NetworkAnomaly)
class NetworkAnomalyAdmin(admin.ModelAdmin):
    list_display = [
        "id",
        "timestamp",
        "severity",
        "source_ip",
        "service",
        "feature",
        "reconstruction_error",
    ]
    list_filter = ["severity", "service", "feature"]
    search_fields = ["source_ip", "service", "feature"]
    ordering = ["-timestamp"]
    readonly_fields = ["created_at"]
    date_hierarchy = "timestamp"
