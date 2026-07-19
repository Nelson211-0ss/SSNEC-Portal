from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from apps.accounts.models import User


@admin.register(User)
class PortalUserAdmin(UserAdmin):
    list_display = ["username", "get_full_name", "role", "scope_label", "is_active"]
    list_filter = ["role", "is_active"]
    search_fields = ["username", "first_name", "last_name", "email"]
    fieldsets = UserAdmin.fieldsets + (
        (
            "Portal authority",
            {"fields": ("role", "phone", "school", "county", "state", "must_change_password")},
        ),
        ("Sign-in", {"fields": ("last_login_ip",)}),
    )
    readonly_fields = ["last_login_ip"]

    @admin.display(description="Scope")
    def scope_label(self, obj):
        return obj.scope_label
