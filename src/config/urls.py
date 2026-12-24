from django.contrib import admin
from django.contrib.auth import views as auth
from django.urls import path

from pages import views

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", views.home, name="home"),
    path("register/", views.register, name="register"),
    path("login/", auth.LoginView.as_view(template_name="pages/auth.html",
                                          redirect_authenticated_user=True), name="login"),
    path("logout/", auth.LogoutView.as_view(), name="logout"),
    path("profile/", views.profile, name="profile"),
    path("profile/avatar/", views.avatar, name="avatar"),
    path("archive/", views.archive, name="archive"),
    path("archive/<int:pk>/", views.detail, name="detail"),
    path("files/<int:pk>/", views.media, name="media"),
]
