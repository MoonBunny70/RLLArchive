"""Authenticated mutations. Scope every lookup to the active archive and its author."""
from functools import wraps

from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import ProtectedError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from accounts.models import Subject
from archive.models import Archive, Artifact, Media, Membership, Object, Transcript, Visualization
from archive.services import create_archive, register_object
from .editor_forms import (ArchiveForm, ArtifactForm, GuestForm, MediaForm, MemberForm,
                           ObjectForm, ProfileForm, TranscriptForm, VisualizationForm)


def protected(view):
    @never_cache
    @login_required
    @require_http_methods(["GET", "POST"])
    @transaction.atomic
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        people = Subject.objects
        if request.method == "POST":
            people = people.select_for_update()
        request.person = get_object_or_404(people, user=request.user, status="active")
        return view(request, *args, **kwargs)
    return wrapped


def access(request, archive_id, *, senior=False):
    archives = Archive.objects
    if request.method == "POST":
        archives = archives.select_for_update()
    archive = get_object_or_404(archives, pk=archive_id, status="active")
    membership = get_object_or_404(Membership, archive=archive, subject=request.person, status="active")
    if not membership.can_write or (senior and membership.role != "senior"):
        raise PermissionDenied
    return archive


def owned(request, pk):
    items = Object.objects.filter(author=request.person, status__in=["draft", "registered"])
    archive = access(request, get_object_or_404(items, pk=pk).archive_id)
    if request.method == "POST":
        items = items.select_for_update()
    return get_object_or_404(items, pk=pk, archive=archive)


def payload(request):
    return request.POST if request.method == "POST" else None


def editor(request, title, form, back, hint=""):
    return render(request, "pages/edit.html", {
        "title": title, "form": form, "back": back, "hint": hint,
    })


def confirm(request, title, warning, back, password=False):
    return render(request, "pages/confirm.html", {
        "title": title, "warning": warning, "back": back, "password": password,
    })


def discard(field):
    name, storage = field.name, field.storage

    def cleanup():
        if not (Subject.objects.filter(avatar=name).exists() or Media.objects.filter(file=name).exists()):
            storage.delete(name)

    if name:
        transaction.on_commit(cleanup, robust=True)


@protected
def profile_edit(request):
    person = request.person
    old = person.avatar
    form = ProfileForm(payload(request), request.FILES or None, instance=person)
    if form.is_valid():
        form.save()
        if old.name != person.avatar.name:
            discard(old)
        for key in ("first_name", "last_name", "email"):
            setattr(request.user, key, getattr(person, key))
        request.user.save(update_fields=["first_name", "last_name", "email"])
        messages.success(request, "Профиль обновлён.")
        return redirect("profile")
    return editor(request, "Мой профиль", form, reverse("profile"))


@protected
def profile_delete(request):
    if request.method == "POST":
        if request.user.check_password(request.POST.get("password", "")):
            person = request.person
            discard(person.avatar)
            person.avatar = ""
            person.profile_status = ""
            person.status = "archived"
            person.save(update_fields=["avatar", "profile_status", "status"])
            request.user.is_active = False
            request.user.save(update_fields=["is_active"])
            logout(request)
            messages.success(request, "Профиль архивирован. Вход отключён.")
            return redirect("home")
        messages.error(request, "Неверный пароль.")
    return confirm(request, "Удалить профиль",
                   "Вход будет отключён. Фото и личный статус удалятся. Анкета и авторство сохранятся "
                   "в архиве. Если вы единственный старший держатель, заранее передайте управление. "
                   "Восстановить доступ сможет только администратор.", reverse("profile"), True)


@protected
def archive_edit(request, pk=None):
    archive = access(request, pk, senior=True) if pk is not None else None
    form = ArchiveForm(payload(request), instance=archive)
    if form.is_valid():
        if archive:
            form.save()
        else:
            create_archive(created_by=request.person, **form.cleaned_data)
        messages.success(request, "Архив сохранён.")
        return redirect("archive")
    return editor(request, "Изменить архив" if archive else "Новый архив", form, reverse("archive"))


@protected
def archive_delete(request, pk):
    archive = access(request, pk, senior=True)
    if request.method == "POST":
        archive.status = Archive.Status.ARCHIVED
        archive.save(update_fields=["status"])
        messages.success(request, "Архив закрыт для всех участников.")
        return redirect("archive")
    return confirm(request, "Удалить архив", f"«{archive.title}» и все досье будут скрыты для всех "
                   "участников. Данные сохранятся для восстановления администратором.", reverse("archive"))


@protected
def members(request, pk):
    archive = access(request, pk, senior=True)
    guest = request.POST.get("mode") == "guest"
    form = MemberForm(None if guest else payload(request))
    guest_form = GuestForm(payload(request) if guest else None)
    if guest_form.is_valid():
        Membership.objects.create(archive=archive, subject=guest_form.save())
        messages.success(request, "Субъект создан без аккаунта.")
        return redirect("members", pk)
    if form.is_valid():
        membership, created = Membership.objects.get_or_create(
            archive=archive, subject=form.person, defaults={"role": form.cleaned_data["role"]})
        if created or membership.status == "ended":
            membership.role = form.cleaned_data["role"]
            membership.status = "active"
            membership.save(update_fields=["role", "status"])
            messages.success(request, "Участник добавлен.")
            return redirect("members", pk)
        form.add_error(None, "Участник уже есть в архиве.")
    return render(request, "pages/members.html", {
        "title": "Участники", "archive": archive, "form": form, "guest_form": guest_form,
        "people": archive.archive_memberships.exclude(status="ended").select_related("subject"),
    })


@protected
@require_POST
def member_change(request, pk, mid):
    archive = access(request, pk, senior=True)
    item = get_object_or_404(archive.archive_memberships.exclude(role="senior"), pk=mid,
                             status__in=["active", "suspended"])
    action = request.POST.get("action")
    if action in ("junior", "observer"):
        item.role = action
        item.can_manage_standing_permissions = False
    elif action in ("active", "suspended", "ended"):
        item.status = action
    elif (action == "transfer" and item.status == "active" and item.subject.status == "active"
          and item.subject.user_id and item.subject.user.is_active
          and request.user.check_password(request.POST.get("password", ""))):
        archive.archive_memberships.filter(subject=request.person).update(
            role="junior", can_manage_standing_permissions=False)
        item.role = "senior"
        item.save(update_fields=["role"])
        messages.success(request, "Управление архивом передано.")
        return redirect("archive")
    else:
        messages.error(request, "Действие недоступно. Для передачи прав проверьте пароль.")
        return redirect("members", pk)
    item.save(update_fields=["role", "status", "can_manage_standing_permissions"])
    messages.success(request, "Права участника обновлены.")
    return redirect("members", pk)


@protected
def object_edit(request, archive_id=None, pk=None):
    if pk is None:
        obj = Object(archive=access(request, archive_id), author=request.person)
        back = reverse("archive")
    else:
        obj = owned(request, pk)
        back = reverse("workspace", args=[obj.pk])
    form = ObjectForm(payload(request), instance=obj)
    if form.is_valid():
        form.save()
        messages.success(request, "Данные объекта сохранены.")
        return redirect("workspace", obj.pk)
    return editor(request, "Изменить объект" if pk else "Новый объект", form, back,
                  f"Архив «{obj.archive.title}». Участников можно выбрать и после сохранения черновика.")


@protected
def object_delete(request, pk):
    obj = owned(request, pk)
    if request.method == "POST":
        obj.status = Object.Status.ARCHIVED
        obj.save(update_fields=["status", "updated_at"])
        messages.success(request, "Объект перенесён в архивное хранение.")
        return redirect("archive")
    return confirm(request, "Удалить объект", f"«{obj.title}» исчезнет из списка. Материалы сохранятся "
                   "для восстановления администратором. Номер не будет выдан повторно.",
                   reverse("workspace", args=[pk]))


@protected
def workspace(request, pk):
    obj = owned(request, pk)
    if request.method == "POST":
        try:
            register_object(obj.pk)
        except ValueError as exc:
            messages.error(request, str(exc))
            return redirect("workspace", pk)
        messages.success(request, "Объект зарегистрирован и доступен участникам архива.")
        return redirect("detail", pk)
    transcripts = obj.transcripts.filter(archive=obj.archive)
    return render(request, "pages/workspace.html", {
        "senior": obj.archive.archive_memberships.filter(subject=request.person, role="senior").exists(),
        "title": "Редактор досье", "obj": obj, "people_count": obj.participants.count(),
        "transcripts": transcripts, "items": [
            ("media", "Медиа", obj.media_files.all()),
            ("artifact", "Артефакты", obj.artifacts.all()),
            ("transcript", "Стенограммы", transcripts),
            ("visual", "Визуализация", Visualization.objects.filter(object=obj)),
        ],
    })


PARTS = {
    "media": (Media, MediaForm, "Медиа"),
    "artifact": (Artifact, ArtifactForm, "Артефакт"),
    "transcript": (Transcript, TranscriptForm, "Стенограмма"),
    "visual": (Visualization, VisualizationForm, "Визуализация"),
}


def part(obj, kind, item_id):
    if kind not in PARTS:
        raise Http404
    model, form_class, title = PARTS[kind]
    if model is Transcript:
        qs = obj.transcripts.filter(archive=obj.archive)
        instance = get_object_or_404(qs, pk=item_id) if item_id is not None else Transcript(archive=obj.archive)
    else:
        qs = model.objects.filter(object=obj)
        if item_id is None and model is Visualization and qs.exists():
            raise Http404
        instance = get_object_or_404(qs, pk=item_id) if item_id is not None else model(object=obj)
    return instance, form_class, title


@protected
def part_edit(request, pk, kind, item_id=None):
    obj = owned(request, pk)
    item, form_class, title = part(obj, kind, item_id)
    old = item.file if kind == "media" and item.pk else None
    shared = kind == "transcript" and item.pk and item.related_objects.exclude(pk=pk).exists()
    form = form_class(payload(request), request.FILES or None, instance=item)
    if form.is_valid():
        try:
            with transaction.atomic():
                if shared:
                    copy = Transcript.objects.create(archive=obj.archive, **form.cleaned_data)
                    copy.related_objects.add(obj)
                    item.related_objects.remove(obj)
                else:
                    form.save()
                    if kind == "transcript":
                        item.related_objects.add(obj)
                    if old and old.name != item.file.name:
                        discard(old)
                obj.save(update_fields=["updated_at"])
        except ValidationError as exc:
            form.add_error(None, " ".join(exc.messages))
        else:
            messages.success(request, "Материал сохранён.")
            return redirect("workspace", pk)
    hint = "Общая стенограмма. Изменения сохранятся отдельной копией в этом досье." if shared else obj.title
    return editor(request, title, form, reverse("workspace", args=[pk]), hint)


@protected
def part_delete(request, pk, kind, item_id):
    obj = owned(request, pk)
    item, _, title = part(obj, kind, item_id)
    shared = kind == "transcript" and item.related_objects.exclude(pk=pk).exists()
    if request.method == "POST":
        try:
            with transaction.atomic():
                if shared:
                    item.related_objects.remove(obj)
                else:
                    if kind == "media":
                        discard(item.file)
                    item.delete()
                obj.save(update_fields=["updated_at"])
        except (ProtectedError, ValidationError):
            messages.error(request, "Материал связан с другими записями или обязателен для досье. "
                           "Сначала уберите зависимые связи либо замените содержимое.")
        else:
            messages.success(request, "Материал удалён из досье.")
        return redirect("workspace", pk)
    warning = ("Общая стенограмма останется в остальных досье." if shared else
               "Материал будет удалён без возможности восстановления.")
    return confirm(request, "Удалить материал", f"{title} · {item}. {warning}",
                   reverse("workspace", args=[pk]))
