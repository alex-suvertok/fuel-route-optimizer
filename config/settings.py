from __future__ import annotations

import os
from pathlib import Path

from django.urls import reverse_lazy
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.lower() in {"1", "true", "yes", "on"}


SECRET_KEY = os.getenv("SECRET_KEY", "dev-insecure-secret-key-change-me")
DEBUG = env_bool("DEBUG", True)
ALLOWED_HOSTS = [h.strip() for h in os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]

INSTALLED_APPS = [
    "unfold.apps.BasicAppConfig",
    "unfold.contrib.filters",
    "config.apps.FuelRouteAdminConfig",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "fuel_stations",
    "routing",
    "api",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    }
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

if os.getenv("DB_ENGINE", "postgres") == "sqlite":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": os.getenv("DB_NAME", str(BASE_DIR / "db.sqlite3")),
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.getenv("DB_NAME", "fuel_route"),
            "USER": os.getenv("DB_USER", "fuel_route"),
            "PASSWORD": os.getenv("DB_PASSWORD", "fuel_route"),
            "HOST": os.getenv("DB_HOST", "db"),
            "PORT": os.getenv("DB_PORT", "5432"),
        }
    }

AUTH_PASSWORD_VALIDATORS = []

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "DEFAULT_PARSER_CLASSES": [
        "rest_framework.parsers.JSONParser",
    ],
}

# Django Unfold admin configuration.
UNFOLD = {
    "SITE_TITLE": "FuelRoute Admin",
    "SITE_HEADER": "FuelRoute",
    "SITE_SUBHEADER": "Route operations",
    "SITE_SYMBOL": "local_shipping",
    "THEME": "light",
    "SHOW_BACK_BUTTON": True,
    "DASHBOARD_CALLBACK": "config.dashboard.dashboard_callback",
    "SITE_DROPDOWN": [
        {"title": "Dashboard", "icon": "dashboard", "link": reverse_lazy("admin:index")},
        {"title": "Route Planner", "icon": "route", "link": reverse_lazy("admin:route-planner")},
        {
            "title": "Saved Routes",
            "icon": "history",
            "link": reverse_lazy("admin:routing_savedroute_changelist"),
        },
        {
            "title": "Fuel Stations",
            "icon": "local_shipping",
            "link": reverse_lazy("admin:fuel_stations_fuelstation_changelist"),
        },
    ],
    "SIDEBAR": {
        "show_search": True,
        "show_all_applications": False,
        "rail": False,
        "navigation": [
            {
                "title": "Operations",
                "separator": True,
                "items": [
                    {
                        "title": "Dashboard",
                        "icon": "dashboard",
                        "link": reverse_lazy("admin:index"),
                    },
                    {
                        "title": "Route Planner",
                        "icon": "route",
                        "link": reverse_lazy("admin:route-planner"),
                    },
                    {
                        "title": "Saved Routes",
                        "icon": "history",
                        "link": reverse_lazy("admin:routing_savedroute_changelist"),
                    },
                    {
                        "title": "Fuel Stations",
                        "icon": "local_shipping",
                        "link": reverse_lazy("admin:fuel_stations_fuelstation_changelist"),
                    },
                ],
            },
            {
                "title": "Administration",
                "separator": True,
                "collapsible": True,
                "items": [
                    {
                        "title": "Users",
                        "icon": "people",
                        "link": reverse_lazy("admin:auth_user_changelist"),
                    },
                    {
                        "title": "Groups",
                        "icon": "group",
                        "link": reverse_lazy("admin:auth_group_changelist"),
                    },
                ],
            },
        ],
    },
}

# Cache (MVP): local in-memory by default. If REDIS_URL is provided, use Redis.
# No extra infrastructure required for MVP; Docker can add Redis later if desired.
REDIS_URL = os.getenv("REDIS_URL", "").strip()
if REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS_URL,
        }
    }
else:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "fuel-route-optimizer",
        }
    }

GEOCODE_CACHE_TTL_SECONDS = int(os.getenv("GEOCODE_CACHE_TTL_SECONDS", "3600"))
ROUTE_CACHE_TTL_SECONDS = int(os.getenv("ROUTE_CACHE_TTL_SECONDS", "3600"))
OVERPASS_CACHE_TTL_SECONDS = int(os.getenv("OVERPASS_CACHE_TTL_SECONDS", "900"))
GEOAPIFY_CACHE_TTL_SECONDS = int(os.getenv("GEOAPIFY_CACHE_TTL_SECONDS", "900"))

# Station discovery provider: "geoapify" (default when a key is configured) or "overpass".
GEOAPIFY_API_KEY = os.getenv("GEOAPIFY_API_KEY", "").strip()
_STATION_DISCOVERY_PROVIDER = os.getenv("STATION_DISCOVERY_PROVIDER", "").strip().lower()
STATION_DISCOVERY_PROVIDER = _STATION_DISCOVERY_PROVIDER or (
    "geoapify" if GEOAPIFY_API_KEY else "overpass"
)

# Geoapify Places: one POST searches the whole route corridor.
GEOAPIFY_FUEL_CATEGORY = os.getenv("GEOAPIFY_FUEL_CATEGORY", "service.vehicle.fuel")
GEOAPIFY_SEARCH_BUFFER_METERS = int(os.getenv("GEOAPIFY_SEARCH_BUFFER_METERS", "5000"))
GEOAPIFY_RESULT_LIMIT = int(os.getenv("GEOAPIFY_RESULT_LIMIT", "500"))
GEOAPIFY_MAX_GEOMETRY_POINTS = int(os.getenv("GEOAPIFY_MAX_GEOMETRY_POINTS", "1000"))
# Long corridors can exceed the 500-result cap; split into a bounded number of segments.
GEOAPIFY_ROUTE_SEGMENTS = int(os.getenv("GEOAPIFY_ROUTE_SEGMENTS", "4"))

# Simple external request accounting (per-process). Useful for local dev/debugging.
ROUTING_REQUEST_METRICS = {
    "geocode_requests": 0,
    "geocode_cache_hits": 0,
    "geocode_cache_misses": 0,
    "osrm_requests": 0,
    "osrm_cache_hits": 0,
    "osrm_cache_misses": 0,
    "geoapify_requests": 0,
    "geoapify_cache_hits": 0,
    "geoapify_cache_misses": 0,
    "overpass_requests": 0,
    "overpass_cache_hits": 0,
    "overpass_cache_misses": 0,
}
