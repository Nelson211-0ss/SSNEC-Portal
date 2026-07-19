from django.urls import path

from apps.candidates import views

app_name = "candidates"

urlpatterns = [
    path("", views.candidate_list, name="list"),
    path("register/", views.candidate_register, name="register"),
    path("bulk-upload/", views.bulk_upload, name="bulk_upload"),
    path("template/", views.registration_template, name="template"),
    path("amendments/", views.amendment_queue, name="amendment_queue"),
    path("amendments/<int:pk>/review/", views.amendment_review, name="amendment_review"),
    path("<int:pk>/", views.candidate_detail, name="detail"),
    path("<int:pk>/amend/", views.amendment_request, name="amend"),
]
