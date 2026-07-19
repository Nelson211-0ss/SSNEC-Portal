from django.contrib import admin

from apps.results.models import (
    CandidateResult,
    DivisionRule,
    GradeBand,
    GradingScheme,
    RemarkRequest,
    ResultBatch,
    SubjectResult,
)


class GradeBandInline(admin.TabularInline):
    model = GradeBand
    extra = 0


class DivisionRuleInline(admin.TabularInline):
    model = DivisionRule
    extra = 0


@admin.register(GradingScheme)
class GradingSchemeAdmin(admin.ModelAdmin):
    list_display = ["name", "level", "effective_from_year", "is_locked", "requires_official_signoff"]
    list_filter = ["level", "is_locked", "requires_official_signoff"]
    inlines = [GradeBandInline, DivisionRuleInline]


@admin.register(ResultBatch)
class ResultBatchAdmin(admin.ModelAdmin):
    list_display = ["reference", "session", "row_count", "status", "uploaded_by", "approved_by"]
    list_filter = ["status", "session"]
    readonly_fields = ["content_hash", "previous_hash", "uploaded_at", "approved_at", "published_at"]


@admin.register(SubjectResult)
class SubjectResultAdmin(admin.ModelAdmin):
    list_display = ["candidate", "subject", "raw_mark", "grade", "points", "is_cancelled"]
    list_filter = ["subject", "is_cancelled"]
    search_fields = ["candidate__candidate_number"]


@admin.register(CandidateResult)
class CandidateResultAdmin(admin.ModelAdmin):
    list_display = ["candidate", "division", "total_points", "average_mark", "is_pass", "status"]
    list_filter = ["status", "is_pass", "division"]
    search_fields = ["candidate__candidate_number", "verification_code"]
    readonly_fields = ["pin_hash", "verification_code", "computed_at", "published_at"]


@admin.register(RemarkRequest)
class RemarkRequestAdmin(admin.ModelAdmin):
    list_display = ["candidate", "subject", "status", "original_mark", "revised_mark"]
    list_filter = ["status"]
