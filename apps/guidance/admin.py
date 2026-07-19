from django.contrib import admin

from apps.guidance.models import Institution, Programme, Scholarship, SubjectRequirement


class SubjectRequirementInline(admin.TabularInline):
    model = SubjectRequirement
    extra = 0


@admin.register(Institution)
class InstitutionAdmin(admin.ModelAdmin):
    list_display = ["name", "kind", "county", "is_active"]
    list_filter = ["kind", "is_active"]
    search_fields = ["name"]


@admin.register(Programme)
class ProgrammeAdmin(admin.ModelAdmin):
    list_display = ["name", "institution", "entry_level", "max_points", "is_active"]
    list_filter = ["entry_level", "is_active", "institution__kind"]
    search_fields = ["name"]
    inlines = [SubjectRequirementInline]


@admin.register(Scholarship)
class ScholarshipAdmin(admin.ModelAdmin):
    list_display = ["name", "provider", "entry_level", "max_points", "closing_date", "is_active"]
    list_filter = ["entry_level", "is_active"]
