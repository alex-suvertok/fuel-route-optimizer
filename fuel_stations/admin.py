from __future__ import annotations

from django.contrib import admin

from unfold.admin import ModelAdmin
from unfold.contrib.filters.admin import DropdownFilter, FieldTextFilter, RangeNumericFilter
from unfold.decorators import display

from .models import FuelStation


class StateDropdownFilter(DropdownFilter):
    title = "State"
    parameter_name = "state"

    def lookups(self, request, model_admin):
        states = (
            FuelStation.objects.values_list("state", flat=True)
            .distinct()
            .order_by("state")
        )
        return [(state, state) for state in states if state]

    def queryset(self, request, queryset):
        value = self.value()
        return queryset.filter(state=value) if value else queryset


@admin.register(FuelStation)
class FuelStationAdmin(ModelAdmin):
    list_display = ("name", "opis_id", "city", "state", "retail_price_display")
    list_display_links = ("name",)
    search_fields = ("name", "external_id", "city", "state")
    search_help_text = "Search by station name, OPIS ID, city or state."
    list_filter = (
        StateDropdownFilter,
        ("rack_id", FieldTextFilter),
        ("retail_price", RangeNumericFilter),
    )
    list_filter_submit = True
    list_per_page = 50
    ordering = ("state", "city", "name")

    fieldsets = (
        (
            None,
            {
                "fields": (
                    "external_id",
                    "name",
                    "address",
                    "city",
                    "state",
                    "rack_id",
                    "retail_price",
                )
            },
        ),
        ("Coordinates", {"fields": ("latitude", "longitude")}),
        ("Metadata", {"fields": ("created_at", "updated_at")}),
    )
    readonly_fields = ("created_at", "updated_at")

    @display(description="OPIS ID", ordering="external_id")
    def opis_id(self, obj: FuelStation) -> str:
        return obj.external_id

    @display(description="Retail price", ordering="retail_price")
    def retail_price_display(self, obj: FuelStation) -> str:
        return f"${obj.retail_price:.4f}/gal"
