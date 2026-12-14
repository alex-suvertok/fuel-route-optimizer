from __future__ import annotations

from django.contrib import admin
from django.http import HttpRequest, HttpResponseRedirect
from django.urls import reverse
from django.utils.html import format_html

from unfold.admin import ModelAdmin
from unfold.decorators import display

from .models import SavedRoute


@admin.register(SavedRoute)
class SavedRouteAdmin(ModelAdmin):
    """Read-only history list; details are rendered from the snapshot."""

    list_display = (
        "route_display",
        "distance_display",
        "total_cost_display",
        "stop_count_display",
        "calculated_at",
    )
    list_display_links = None
    search_fields = ("name", "origin_input", "destination_input")
    search_help_text = "Search by route name, origin or destination."
    list_per_page = 25
    ordering = ("-calculated_at", "-id")
    readonly_fields = (
        "name",
        "origin_input",
        "destination_input",
        "origin_coordinates",
        "destination_coordinates",
        "route_geometry",
        "distance_miles",
        "duration_seconds",
        "total_fuel_cost",
        "total_gallons_purchased",
        "remaining_gallons",
        "fuel_stops",
        "request_metrics",
        "status",
        "previous_version",
        "created_at",
        "updated_at",
        "calculated_at",
    )

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def changeform_view(
        self,
        request: HttpRequest,
        object_id: str | None = None,
        form_url: str = "",
        extra_context: dict | None = None,
    ):
        if object_id:
            detail_view = getattr(self.admin_site, "saved_route_detail", None)
            if detail_view is not None:
                return detail_view(request, int(object_id))
            return HttpResponseRedirect(
                reverse("admin:saved-route-detail", args=[object_id])
            )
        return HttpResponseRedirect(reverse("admin:routing_savedroute_changelist"))

    @display(description="Route", ordering="-calculated_at")
    def route_display(self, obj: SavedRoute):
        detail_url = reverse("admin:saved-route-detail", args=[obj.pk])
        return format_html('<a href="{}">{}</a>', detail_url, obj.route_label)

    @display(description="Distance", ordering="distance_miles")
    def distance_display(self, obj: SavedRoute) -> str:
        return f"{obj.distance_miles:.3f} mi"

    @display(description="Total fuel cost", ordering="total_fuel_cost")
    def total_cost_display(self, obj: SavedRoute) -> str:
        return f"${obj.total_fuel_cost:.2f}"

    @display(description="Fuel stops")
    def stop_count_display(self, obj: SavedRoute) -> int:
        return obj.stop_count
