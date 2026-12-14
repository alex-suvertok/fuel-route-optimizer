from __future__ import annotations

from django.db import models


class FuelStation(models.Model):
    external_id = models.CharField(max_length=64, unique=True)
    name = models.CharField(max_length=255)
    address = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=128, blank=True)
    state = models.CharField(max_length=2, db_index=True)
    rack_id = models.CharField(max_length=64, blank=True)
    retail_price = models.DecimalField(max_digits=8, decimal_places=4)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["state", "city", "name"]
        indexes = [
            models.Index(fields=["state", "city"]),
            models.Index(fields=["retail_price"]),
        ]

    def __str__(self) -> str:
        location = ", ".join(part for part in [self.city, self.state] if part)
        return f"{self.name} ({location})"
