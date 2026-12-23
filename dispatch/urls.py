from django.contrib.auth import views as auth
from django.urls import path

from jobs import views

urlpatterns = [
    path("login/", auth.LoginView.as_view(template_name="jobs/login.html"), name="login"),
    path("logout/", auth.LogoutView.as_view(), name="logout"),
    path("", views.queue, name="queue"),
    path("jobs/new/", views.job_create, name="job_create"),
    path("jobs/<int:pk>/", views.job_detail, name="job_detail"),
    path("jobs/<int:pk>/claim/", views.claim, name="claim"),
    path("jobs/<int:pk>/complete/", views.complete, name="complete"),
    path("report/", views.report, name="report"),
]
