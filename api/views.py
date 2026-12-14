from __future__ import annotations

from pathlib import Path

from django.db import connections
from django.db.utils import OperationalError
from django.http import FileResponse, HttpResponseNotFound
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from routing.clients.http import ExternalAPIError
from routing.services import RoutePlanningError, RoutePlanningService

from .serializers import RoutePlanRequestSerializer


class HealthCheckView(APIView):
    authentication_classes: list = []
    permission_classes: list = []

    def get(self, request: Request) -> Response:
        db_ok = True
        try:
            connections["default"].cursor()
        except OperationalError:
            db_ok = False

        payload = {"status": "ok" if db_ok else "degraded", "database": db_ok}
        http_status = status.HTTP_200_OK if db_ok else status.HTTP_503_SERVICE_UNAVAILABLE
        return Response(payload, status=http_status)


class RoutePlanView(APIView):
    """POST /api/v1/routes/ - plan a route and compute cost-effective fuel stops."""

    authentication_classes: list = []
    permission_classes: list = []

    def post(self, request: Request) -> Response:
        serializer = RoutePlanRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        service = RoutePlanningService()
        try:
            result = service.plan_route_with_fuel(
                start=serializer.validated_data["start"],
                finish=serializer.validated_data["finish"],
            )
        except RoutePlanningError as exc:
            message = str(exc)
            lower = message.lower()
            if "outside supported us bounds" in lower or "outside the usa" in lower:
                code = "outside_usa"
                http_status = status.HTTP_400_BAD_REQUEST
            elif "cannot complete route" in lower or "no matched fuel stations" in lower:
                code = "route_infeasible"
                http_status = status.HTTP_422_UNPROCESSABLE_ENTITY
            elif "missing fuel price" in lower or "invalid fuel price" in lower:
                code = "invalid_station_data"
                http_status = status.HTTP_422_UNPROCESSABLE_ENTITY
            else:
                code = "invalid_request"
                http_status = status.HTTP_400_BAD_REQUEST
            return Response({"error": {"code": code, "message": message}}, status=http_status)
        except ExternalAPIError as exc:
            return Response(
                {
                    "error": {
                        "code": "upstream_service_error",
                        "message": str(exc),
                    }
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )

        return Response(result, status=status.HTTP_200_OK)


def route_map(request) -> FileResponse | HttpResponseNotFound:
    """Serve the lightweight Leaflet demo from the same origin as the API."""
    html_path = Path(__file__).with_name("route_map.html")
    if not html_path.is_file():
        return HttpResponseNotFound("Map demo is unavailable.")
    return FileResponse(html_path.open("rb"), content_type="text/html")
