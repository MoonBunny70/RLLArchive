from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache

from accounts.models import Subject
from archive.models import Archive, Media, Membership, Object
from .forms import RegistrationForm


def home(request):
    return render(request, "pages/home.html", {"title": "Главная"})


def register(request):
    if request.user.is_authenticated:
        return redirect("profile")
    form = RegistrationForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            user = form.register()
        except IntegrityError:
            if not form._meta.model.objects.filter(username=form.cleaned_data["username"]).exists():
                raise
            form.add_error("username", "Это имя пользователя уже занято.")
        else:
            login(request, user)
            return redirect("profile")
    return render(request, "pages/auth.html", {"form": form, "title": "Регистрация"})


def memberships(user):
    return Membership.objects.filter(
        subject__user=user, subject__status=Subject.Status.ACTIVE,
        status=Membership.Status.ACTIVE, archive__status=Archive.Status.ACTIVE,
    ).select_related("archive")


def visible_objects(user):
    return Object.objects.filter(
        archive_id__in=memberships(user).values("archive_id"),
        status=Object.Status.REGISTERED,
    ).select_related("archive", "author").order_by("-registered_at", "-pk")


@never_cache
@login_required
def profile(request):
    return render(request, "pages/profile.html", {
        "title": "Профиль субъекта",
        "person": Subject.objects.filter(user=request.user, status=Subject.Status.ACTIVE).first(),
        "memberships": memberships(request.user),
    })


@never_cache
@login_required
def archive(request):
    groups = {m.archive_id: m for m in memberships(request.user)}
    for m in groups.values():
        m.entries = []
    records = Object.objects.filter(archive_id__in=groups).filter(
        Q(status="registered") | Q(status="draft", author__user=request.user,
                                  archive_id__in=[m.archive_id for m in groups.values() if m.can_write])
    ).order_by("status", "-updated_at").prefetch_related("media_files")
    for obj in records:
        obj.cover = next((f for f in obj.media_files.all() if f.media_type == "image"), None)
        groups[obj.archive_id].entries.append(obj)
    return render(request, "pages/archive.html", {
        "title": "Архив объектов", "memberships": groups.values(),
    })


@never_cache
@login_required
def detail(request, pk):
    obj = get_object_or_404(visible_objects(request.user), pk=pk)
    return render(request, "pages/detail.html", {
        "title": obj.personal_number, "obj": obj,
        "editable": obj.author.user_id == request.user.pk and memberships(request.user).filter(
            archive=obj.archive, role__in=["senior", "junior"]).exists(),
        "links": visible_objects(request.user).filter(archive=obj.archive, related_objects=obj),
        "transcripts": obj.transcripts.filter(archive=obj.archive),
        "visuals": obj.media_files.filter(visualizations__object=obj, artifacts__object=obj),
    })


def private_file(field, inline=False):
    try:
        stream = field.open("rb")
    except (ValueError, FileNotFoundError):
        raise Http404
    response = FileResponse(stream, as_attachment=not inline)
    if inline and response["Content-Type"] not in {"image/jpeg", "image/png", "image/webp", "image/gif"}:
        response["Content-Disposition"] = "attachment"
        response["Content-Type"] = "application/octet-stream"
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return response


@never_cache
@login_required
def avatar(request):
    person = get_object_or_404(Subject, user=request.user, status=Subject.Status.ACTIVE)
    return private_file(person.avatar, True)


@never_cache
@login_required
def media(request, pk):
    own_drafts = Object.objects.filter(
        author__user=request.user, status="draft",
        archive_id__in=memberships(request.user).filter(role__in=["senior", "junior"]).values("archive_id"))
    item = get_object_or_404(Media.objects.filter(
        Q(object__in=visible_objects(request.user)) | Q(object__in=own_drafts)), pk=pk)
    return private_file(item.file, item.media_type == Media.MediaType.IMAGE)
