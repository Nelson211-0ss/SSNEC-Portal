from django.urls import path

from apps.exams import views

app_name = "exams"

urlpatterns = [
    path("", views.session_list, name="session_list"),
    path("new/", views.session_create, name="session_create"),
    path("<int:pk>/", views.session_detail, name="session_detail"),
    path("<int:pk>/edit/", views.session_edit, name="session_edit"),
    path("<int:pk>/centres/", views.centre_manage, name="centre_manage"),
    path("centres/<int:pk>/register/", views.attendance_register, name="attendance_register"),
    path("centres/<int:pk>/slips/", views.candidate_slips, name="candidate_slips"),
    path("malpractice/", views.malpractice_list, name="malpractice_list"),
]
