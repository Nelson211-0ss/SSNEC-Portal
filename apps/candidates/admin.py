from django.contrib import admin

from apps.candidates.models import AmendmentRequest, Candidate, SubjectEntry


class SubjectEntryInline(admin.TabularInline):
    model = SubjectEntry
    extra = 0


@admin.register(Candidate)
class CandidateAdmin(admin.ModelAdmin):
    list_display = ["candidate_number", "full_name", "sex", "session", "school", "status"]
    list_filter = ["session", "status", "sex", "stream", "school__county__state"]
    search_fields = ["candidate_number", "first_name", "last_name"]
    inlines = [SubjectEntryInline]
    readonly_fields = ["candidate_number", "created_at", "updated_at"]


@admin.register(AmendmentRequest)
class AmendmentRequestAdmin(admin.ModelAdmin):
    list_display = ["candidate", "field_name", "requested_value", "status", "requested_at"]
    list_filter = ["status", "field_name"]
