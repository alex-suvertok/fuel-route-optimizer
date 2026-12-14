from __future__ import annotations

from django.contrib import admin
from django.contrib.auth.admin import GroupAdmin as BaseGroupAdmin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import Group, User
from django.contrib.admin.exceptions import NotRegistered

from unfold.admin import ModelAdmin
from unfold.forms import AdminPasswordChangeForm, UserChangeForm, UserCreationForm


def _unregister(model) -> None:
    try:
        admin.site.unregister(model)
    except NotRegistered:
        pass


_unregister(User)
_unregister(Group)


@admin.register(User, site=admin.site)
class FuelRouteUserAdmin(BaseUserAdmin, ModelAdmin):
    form = UserChangeForm
    add_form = UserCreationForm
    change_password_form = AdminPasswordChangeForm


@admin.register(Group, site=admin.site)
class FuelRouteGroupAdmin(BaseGroupAdmin, ModelAdmin):
    pass
