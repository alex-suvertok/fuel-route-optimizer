from __future__ import annotations

from typing import Any

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import HttpRequest, HttpResponseNotAllowed, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.template.response import TemplateResponse
from django.urls import path, reverse

from unfold.sites import UnfoldAdminSite


class FuelRouteAdminSite(UnfoldAdminSite):
    """Admin site with the Route Planner and saved-route history pages."""

    site_title = "FuelRoute Admin"
    site_header = "FuelRoute"
    index_title = "Dashboard"

    def get_urls(self):
        return [
            path(
                "route-planner/",
                self.admin_view(self.route_planner),
                name="route-planner",
            ),
            path(
                "saved-routes/",
                self.admin_view(self.saved_routes),
                name="saved-routes",
            ),
            path(
                "saved-routes/<int:pk>/",
                self.admin_view(self.saved_route_detail),
                name="saved-route-detail",
            ),
            path(
                "saved-routes/<int:pk>/recalculate/",
                self.admin_view(self.saved_route_recalculate),
                name="saved-route-recalculate",
            ),
            path(
                "saved-routes/<int:pk>/delete/",
                self.admin_view(self.saved_route_delete),
                name="saved-route-delete",
            ),
            *super().get_urls(),
        ]

    def route_planner(self, request: HttpRequest) -> TemplateResponse | HttpResponseRedirect:
        from django.conf import settings

        from config.forms import RoutePlannerForm
        from routing.clients.http import ExternalAPIError
        from routing.models import SavedRoute
        from routing.services import RoutePlanningError, RoutePlanningService

        form = RoutePlannerForm(request.POST or None)
        result: dict[str, Any] | None = None
        error_message: str | None = None

        if request.method == "POST" and form.is_valid():
            try:
                result = RoutePlanningService().plan_route_with_fuel(
                    start=form.cleaned_data["start"],
                    finish=form.cleaned_data["finish"],
                )
            except (RoutePlanningError, ExternalAPIError, ValueError) as exc:
                error_message = _safe_error_message(exc, settings)
                messages.error(request, error_message)
            except Exception as exc:  # pragma: no cover - defensive admin boundary
                error_message = _safe_error_message(exc, settings) or "Route planning failed."
                messages.error(request, error_message)
            else:
                try:
                    saved_route = SavedRoute.create_from_result(
                        result=result,
                        origin_input=str(request.POST.get("start", "")).strip(),
                        destination_input=str(request.POST.get("finish", "")).strip(),
                    )
                except Exception as exc:  # pragma: no cover - defensive admin boundary
                    error_message = (
                        _safe_error_message(exc, settings)
                        or "Route was calculated but could not be saved."
                    )
                    messages.error(request, error_message)
                else:
                    messages.success(request, "Route calculated and saved successfully.")
                    return HttpResponseRedirect(
                        reverse("admin:saved-route-detail", args=[saved_route.pk])
                    )

        context = {
            **self.each_context(request),
            "title": "Route Planner",
            "subtitle": "Plan a route and compare fuel stops",
            "form": form,
            "result": result,
            "duration_display": _format_duration(result["route"]["duration_seconds"])
            if result
            else None,
            "map_config": _geoapify_map_config(settings),
            "error_message": error_message,
        }
        request.current_app = self.name
        return TemplateResponse(request, "admin/route_planner.html", context)

    def saved_routes(self, request: HttpRequest) -> HttpResponseRedirect:
        return HttpResponseRedirect(reverse("admin:routing_savedroute_changelist"))

    def saved_route_detail(self, request: HttpRequest, pk: int) -> TemplateResponse:
        from django.conf import settings

        from routing.models import SavedRoute

        saved_route = get_object_or_404(
            SavedRoute.objects.select_related("previous_version"), pk=pk
        )
        result = saved_route.to_result_dict()
        context = {
            **self.each_context(request),
            "title": saved_route.route_label,
            "subtitle": "Saved route snapshot",
            "saved_route": saved_route,
            "result": result,
            "duration_display": _format_duration(result["route"]["duration_seconds"]),
            "map_config": _geoapify_map_config(settings),
            "versions": list(saved_route.versions.order_by("-calculated_at", "-id")),
        }
        request.current_app = self.name
        return TemplateResponse(request, "admin/saved_route_detail.html", context)

    def saved_route_recalculate(
        self, request: HttpRequest, pk: int
    ) -> HttpResponseRedirect | HttpResponseNotAllowed:
        from django.conf import settings

        from config.forms import normalize_location
        from routing.clients.http import ExternalAPIError
        from routing.models import SavedRoute
        from routing.services import RoutePlanningError, RoutePlanningService

        saved_route = get_object_or_404(SavedRoute, pk=pk)
        detail_url = reverse("admin:saved-route-detail", args=[saved_route.pk])

        if request.method != "POST":
            return HttpResponseNotAllowed(["POST"])

        try:
            start = normalize_location(saved_route.origin_input, "Start location")
            finish = normalize_location(
                saved_route.destination_input, "Destination location"
            )
            result = RoutePlanningService().plan_route_with_fuel(
                start=start,
                finish=finish,
            )
            new_route = SavedRoute.create_from_result(
                result=result,
                origin_input=saved_route.origin_input,
                destination_input=saved_route.destination_input,
                previous_version=saved_route,
            )
        except (
            RoutePlanningError,
            ExternalAPIError,
            ValueError,
            ValidationError,
        ) as exc:
            messages.error(request, _safe_error_message(exc, settings))
            return HttpResponseRedirect(detail_url)
        except Exception as exc:  # pragma: no cover - defensive admin boundary
            messages.error(
                request,
                _safe_error_message(exc, settings) or "Route recalculation failed.",
            )
            return HttpResponseRedirect(detail_url)

        messages.success(request, "Route recalculated and saved as a new version.")
        return HttpResponseRedirect(
            reverse("admin:saved-route-detail", args=[new_route.pk])
        )

    def saved_route_delete(
        self, request: HttpRequest, pk: int
    ) -> HttpResponseRedirect | HttpResponseNotAllowed:
        from routing.models import SavedRoute

        saved_route = get_object_or_404(SavedRoute, pk=pk)
        if request.method != "POST":
            return HttpResponseNotAllowed(["POST"])

        saved_route.delete()
        messages.success(request, "Saved route deleted.")
        return HttpResponseRedirect(reverse("admin:routing_savedroute_changelist"))


def _safe_error_message(exc: Exception, settings: Any) -> str:
    message = str(exc)
    api_key = str(getattr(settings, "GEOAPIFY_API_KEY", ""))
    if api_key:
        message = message.replace(api_key, "[REDACTED]")
    return message


def _geoapify_map_config(settings: Any) -> dict[str, Any]:
    """Build safe template data for the existing Geoapify raster tile service."""
    api_key = str(getattr(settings, "GEOAPIFY_API_KEY", "") or "").strip()
    return {
        "api_key": api_key,
        "tile_url": "https://maps.geoapify.com/v1/tile/osm-carto/{z}/{x}/{y}.png",
        "max_zoom": 20,
    }


def _format_duration(seconds: float) -> str:
    total = int(float(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"
