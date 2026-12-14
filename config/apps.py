from __future__ import annotations

from django.contrib.admin.apps import AdminConfig


class FuelRouteAdminConfig(AdminConfig):
    default_site = "config.site.FuelRouteAdminSite"

    def ready(self) -> None:
        # Register the standard auth models with Unfold-compatible ModelAdmin
        # classes after Django's normal admin autodiscovery has completed.
        super().ready()
        from . import admin_registry  # noqa: F401
