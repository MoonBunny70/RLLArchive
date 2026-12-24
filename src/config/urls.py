from django.contrib import admin
from django.contrib.auth import views as auth
from django.urls import path

from pages import editor, views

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
    path("profile/edit/", editor.profile_edit, name="profile_edit"),
    path("profile/delete/", editor.profile_delete, name="profile_delete"),
    path("archives/new/", editor.archive_edit, name="archive_new"),
    path("archives/<int:pk>/edit/", editor.archive_edit, name="archive_edit"),
    path("archives/<int:pk>/delete/", editor.archive_delete, name="archive_delete"),
    path("archives/<int:pk>/members/", editor.members, name="members"),
    path("archives/<int:pk>/members/<int:mid>/", editor.member_change, name="member_change"),
    path("archives/<int:archive_id>/new/", editor.object_edit, name="object_new"),
    path("objects/<int:pk>/", editor.workspace, name="workspace"),
    path("objects/<int:pk>/edit/", editor.object_edit, name="object_edit"),
    path("objects/<int:pk>/delete/", editor.object_delete, name="object_delete"),
    path("objects/<int:pk>/<str:kind>/new/", editor.part_edit, name="part_new"),
    path("objects/<int:pk>/<str:kind>/<int:item_id>/edit/", editor.part_edit, name="part_edit"),
    path("objects/<int:pk>/<str:kind>/<int:item_id>/delete/", editor.part_delete, name="part_delete"),
]
