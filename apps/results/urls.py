from django.urls import path

from apps.results import views

app_name = "results"

urlpatterns = [
    path("batches/", views.batch_list, name="batch_list"),
    path("batches/upload/", views.marks_upload, name="marks_upload"),
    path("batches/<int:pk>/", views.batch_detail, name="batch_detail"),
    path("batches/<int:pk>/submit/", views.batch_submit, name="batch_submit"),
    path("batches/<int:pk>/approve/", views.batch_approve, name="batch_approve"),
    path("batches/<int:pk>/reject/", views.batch_reject, name="batch_reject"),
    path("batches/<int:pk>/publish/", views.batch_publish, name="batch_publish"),
    path("candidate/<int:pk>/", views.candidate_result, name="candidate_result"),
    path("candidate/<int:pk>/reissue-pin/", views.reissue_pin, name="reissue_pin"),
    path("analytics/", views.analytics, name="analytics"),
]
