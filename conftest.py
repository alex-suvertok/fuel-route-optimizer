import os

import django
from django.core.cache import cache


def pytest_configure() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    # Use sqlite for tests by default to keep them fast and self-contained.
    os.environ.setdefault("DB_ENGINE", "sqlite")
    os.environ.setdefault("DB_NAME", ":memory:")
    django.setup()


import pytest


@pytest.fixture(autouse=True)
def _clear_cache_and_metrics():
    cache.clear()
    try:
        from routing.services import reset_request_metrics
        reset_request_metrics()
    except Exception:
        pass
    yield
    cache.clear()
    try:
        from routing.services import reset_request_metrics
        reset_request_metrics()
    except Exception:
        pass
