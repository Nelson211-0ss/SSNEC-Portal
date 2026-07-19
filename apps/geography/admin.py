from django.contrib import admin

from apps.geography.models import County, Payam, State


@admin.register(State)
class StateAdmin(admin.ModelAdmin):
    list_display = ["name", "code", "kind", "region"]
    list_filter = ["kind", "region"]
    search_fields = ["name", "code"]


@admin.register(County)
class CountyAdmin(admin.ModelAdmin):
    list_display = ["name", "code", "state"]
    list_filter = ["state"]
    search_fields = ["name", "code"]


@admin.register(Payam)
class PayamAdmin(admin.ModelAdmin):
    list_display = ["name", "county"]
    list_filter = ["county__state"]
    search_fields = ["name"]
