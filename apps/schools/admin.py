from django.contrib import admin

from apps.schools.models import School


@admin.register(School)
class SchoolAdmin(admin.ModelAdmin):
    list_display = ["code", "name", "level", "ownership", "county", "status", "is_exam_centre"]
    list_filter = ["status", "level", "ownership", "is_exam_centre", "county__state"]
    search_fields = ["name", "code"]
    readonly_fields = ["approved_by", "approved_at", "created_at", "updated_at"]
