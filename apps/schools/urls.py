from django.urls import path

from apps.schools import views

app_name = "schools"

urlpatterns = [
    path("", views.school_list, name="list"),
    path("new/", views.school_create, name="create"),
    path("<int:pk>/", views.school_detail, name="detail"),
    path("<int:pk>/approve/", views.school_approve, name="approve"),
    path("<int:pk>/suspend/", views.school_suspend, name="suspend"),
]
