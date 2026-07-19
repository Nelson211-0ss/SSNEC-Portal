from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from apps.results import public_views
from config import views as core_views

public_patterns = (
    [
        path("", public_views.home, name="home"),
        path("check-result/", public_views.check_result, name="check_result"),
        path("verify/", public_views.verify_certificate, name="verify"),
        path("verify/<str:code>/", public_views.verify_certificate, name="verify_code"),
        path("statistics/", public_views.national_statistics, name="statistics"),
    ],
    "public",
)

urlpatterns = [
    path("", include(public_patterns, namespace="public")),
    path("dashboard/", core_views.dashboard, name="dashboard"),
    path("audit/", core_views.audit_log, name="audit_log"),
    path("accounts/", include("apps.accounts.urls")),
    path("schools/", include("apps.schools.urls")),
    path("candidates/", include("apps.candidates.urls")),
    path("exams/", include("apps.exams.urls")),
    path("results/", include("apps.results.urls")),
    # The admin is moved off its default path; it is an internal tool for
    # reference data only, and the default URL attracts constant probing.
    path("ssnec-admin/", admin.site.urls),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
