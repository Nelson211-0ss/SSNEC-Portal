from django.contrib import admin

from apps.exams.models import ExamCentre, ExamSession, MalpracticeCase, Subject


@admin.register(Subject)
class SubjectAdmin(admin.ModelAdmin):
    list_display = ["code", "name", "level", "stream", "is_core", "max_mark", "is_active"]
    list_filter = ["level", "stream", "is_core", "is_active"]
    search_fields = ["code", "name"]


@admin.register(ExamSession)
class ExamSessionAdmin(admin.ModelAdmin):
    list_display = ["__str__", "year", "level", "status", "grading_scheme"]
    list_filter = ["level", "status"]


@admin.register(ExamCentre)
class ExamCentreAdmin(admin.ModelAdmin):
    list_display = ["school", "session", "capacity", "allocated_count"]
    list_filter = ["session"]


@admin.register(MalpracticeCase)
class MalpracticeCaseAdmin(admin.ModelAdmin):
    list_display = ["__str__", "session", "status", "outcome", "reported_at"]
    list_filter = ["status", "outcome", "session"]
