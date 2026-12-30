"""Authenticated mutations. Scope every lookup to the active archive and its author."""
from functools import wraps

from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from accounts.models import Subject
from archive.models import Archive, ArchiveCounter, Artifact, Media, Membership, Object, Transcript, Visualization
from archive.services import create_archive, occupied_numbers, register_object
from .privacy import PrivacyForm, avatar_file
from . import undo, workflow as wf
from .undo import discard
from .editor_forms import (ArchiveForm, ArtifactForm, GuestForm, MediaForm,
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


def access(request, archive_id, *, senior=False, read=False):
    archives = Archive.objects
    if request.method == "POST":
        archives = archives.select_for_update()
    archive = get_object_or_404(archives, pk=archive_id, status="active")
    membership = get_object_or_404(Membership, archive=archive, subject=request.person, status="active")
    request.member = membership
    if (not read and not membership.can_write) or (senior and membership.role != "senior"):
        raise PermissionDenied
    return archive


def owned(request, pk):
    items = Object.objects.filter(status__in=["draft", "registered"])
    archive = access(request, get_object_or_404(items, pk=pk).archive_id, read=True)
    if request.method == "POST":
        items = items.select_for_update()
    obj = get_object_or_404(items, pk=pk, archive=archive)
    if obj.status == "registered":
        if not request.member.can_write or obj.author_id != request.person.pk:
            raise Http404
    elif obj.author_id != request.person.pk and not request.member.can_write:
        raise Http404
    return obj


def payload(request):
    return request.POST if request.method == "POST" else None


def editor(request, title, form, back, hint="", *, submit="Сохранить", group=None):
    if "participants" in form.fields:
        form.fields["participants"].viewer = request
    return render(request, "pages/edit.html", {
        "title": title, "form": form, "back": back, "hint": hint, "submit": submit, "group": group,
    })


def confirm(request, title, warning, back, password=False):
    return render(request, "pages/confirm.html", {
        "title": title, "warning": warning, "back": back, "password": password,
    })


@protected
def settings_page(request):
    form = PrivacyForm(payload(request), request.person)
    if form.is_valid():
        request.person.privacy = form.cleaned_data
        request.person.save(update_fields=["privacy"])
        messages.success(request, "Настройки приватности сохранены.")
        return redirect("settings")
    return render(request, "pages/settings.html", {"title": "Настройки", "form": form})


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
    form = ArchiveForm(payload(request), instance=archive or Archive(created_by=request.person))
    if form.is_valid():
        if archive:
            form.save()
            if not archive.discoverable:
                archive.accessapplication_set.all().delete()
        else:
            try:
                archive = create_archive(created_by=request.person, **form.cleaned_data)
            except ValidationError as exc:
                form.add_error(None, exc)
                return editor(request, "Новый архив", form, reverse("archive"))
        wf.audit(request.person, archive, "Архив сохранён", archive)
        request.session["selected_archive"] = archive.pk
        messages.success(request, "Архив сохранён.")
        return redirect("archive")
    return editor(request, "Изменить архив" if archive else "Новый архив", form, reverse("archive"))


@protected
def archive_delete(request, pk):
    archive = access(request, pk, senior=True)
    if request.method == "POST":
        archive.accessapplication_set.all().delete()
        archive.status = Archive.Status.ARCHIVED
        archive.save(update_fields=["status"])
        messages.success(request, "Архив закрыт для всех участников.")
        return redirect("archive")
    return confirm(request, "Удалить архив", f"«{archive.title}» и все досье будут скрыты для всех "
                   "участников. Данные сохранятся для восстановления администратором.", reverse("archive"))


@protected
def member_avatar(request, pk, mid):
    from .views import private_file
    archive = access(request, pk, senior=True)
    item = get_object_or_404(archive.archive_memberships.exclude(status="ended"), pk=mid)
    return private_file(avatar_file(request, item.subject), True)


@protected
def members(request, pk):
    archive = access(request, pk, senior=True)
    guest_form = GuestForm(payload(request))
    if guest_form.is_valid():
        Membership.objects.create(archive=archive, subject=guest_form.save())
        wf.audit(request.person, archive, "Субъект создан без аккаунта", archive)
        messages.success(request, "Субъект создан без аккаунта.")
        return redirect("members", pk)
    people = list(archive.archive_memberships.exclude(status="ended").select_related("subject"))
    numbers = wf.archive_numbers(archive)
    for member in people:
        member.archive_number = numbers.get(member.subject_id, member.subject.personal_number)
    people.sort(key=lambda m: (["senior", "junior", "observer"].index(m.role), m.archive_number))
    return render(request, "pages/members.html", {
        "title": "Участники", "archive": archive, "guest_form": guest_form,
        "people": people,
    })


@protected
@require_POST
def member_change(request, pk, mid):
    archive = access(request, pk, senior=True)
    item = get_object_or_404(archive.archive_memberships.exclude(role="senior"), pk=mid,
                             status__in=["active", "suspended"])
    action = request.POST.get("action")
    if not item.subject.user_id and action != "ended":
        raise PermissionDenied
    if action in ("ended", "junior", "observer", "transfer") and action != item.role:
        if action != "transfer":
            wf.invalidate(item, request.person)
    if action in ("junior", "observer"):
        item.role = action
        item.can_manage_standing_permissions = False
    elif action in ("active", "suspended", "ended"):
        item.status = action
    elif (action == "transfer" and item.status == "active" and item.subject.status == "active"
          and item.subject.user_id and item.subject.user.is_active
          and request.user.check_password(request.POST.get("password", ""))):
        wf.invalidate(item, request.person)
        wf.invalidate(request.member, request.person)
        archive.archive_memberships.filter(subject=request.person).update(
            role="junior", can_manage_standing_permissions=False)
        wf.audit(request.person, archive, "Передача управления", item, item.subject)
        item.role = "senior"
        item.save(update_fields=["role"])
        messages.success(request, "Управление архивом передано.")
        return redirect("archive")
    else:
        messages.error(request, "Действие недоступно. Для передачи прав проверьте пароль.")
        return redirect("members", pk)
    item.save(update_fields=["role", "status", "can_manage_standing_permissions"])
    wf.audit(request.person, archive, "Членство · " + item.get_role_display() + " · " + item.get_status_display(),
             item, item.subject)
    messages.success(request, "Права участника обновлены.")
    return redirect("members", pk)


@protected
def object_edit(request, archive_id=None, pk=None):
    if pk is None:
        archive = access(request, archive_id, read=True)
        if not wf.allowed(request.member, "draft"):
            raise PermissionDenied
        obj = Object(archive=archive, author=request.person)
        back = reverse("archive")
    else:
        obj = owned(request, pk)
    state = None
    if pk:
        try:
            state = undo.checked(request, obj)
        except ValidationError as exc:
            messages.error(request, exc.messages[0])
            return redirect("workspace", pk)
        back = undo.workspace_url(obj, state, "main-fields")
    old = obj.photo
    form = ObjectForm(payload(request), request.FILES or None, instance=obj)
    if obj.author_id != request.person.pk:
        form.fields.pop("open_proposals", None)
    if form.is_valid():
        form.save()
        if old.name and old.name != obj.photo.name:
            discard(old)
        wf.audit(request.person, obj.archive, "Данные объекта сохранены", obj)
        messages.success(request, "Данные объекта сохранены.")
        if pk:
            undo.record(state, obj)
            return redirect(undo.workspace_url(obj, state, "main-fields"))
        return redirect("workspace", obj.pk)
    return editor(request, "Изменить объект" if pk else "Новый объект", form, back,
                  f"Архив «{obj.archive.title}». " + ("Изменения вступят в силу после сохранения." if pk else
                  "Шаг 1 из 2. Создайте первичный черновик с названием, описанием и участниками. "
                  "На втором шаге добавьте медиа, артефакты, стенограммы и визуализацию."),
                  group=request.member, submit="Сохранить" if pk else "Создать черновик →")


@protected
def object_delete(request, pk):
    obj = owned(request, pk)
    back = request.GET.get("back", "")
    if back.split("?")[0] != reverse("archive"):
        back = ""
    if obj.author_id != request.person.pk:
        raise Http404
    if request.method == "POST":
        counter = ArchiveCounter.objects.select_for_update().get(archive=obj.archive)
        obj.status = Object.Status.ARCHIVED
        obj.personal_number = None
        obj.save(update_fields=["status", "personal_number", "updated_at"])
        counter.last_number = max(occupied_numbers(obj.archive), default=0)
        counter.save(update_fields=["last_number"])
        wf.audit(request.person, obj.archive, "Объект перенесён в архивное хранение", obj)
        messages.success(request, "Объект перенесён в архивное хранение.")
        return redirect(back or "archive")
    return confirm(request, "Удалить объект", f"«{obj.title}» исчезнет из списка. Материалы сохранятся "
                   "для восстановления администратором. Номер освободится для следующей регистрации.",
                   back or undo.workspace_url(obj, undo.current(request, obj), "main-fields"))


@protected
def workspace(request, pk):
    obj = owned(request, pk)
    if request.method == "POST":
        if not request.member.can_write or obj.status != "draft":
            raise PermissionDenied
        danger = request.POST.get("danger", obj.danger)
        if danger not in Object.Danger.values:
            raise Http404
        try:
            with transaction.atomic():
                obj.danger = danger
                obj.save(update_fields=["danger"])
                obj = register_object(obj.pk)
        except ValueError as exc:
            messages.error(request, str(exc))
            return redirect(undo.workspace_url(obj, undo.current(request, obj), "registration"))
        request.session.pop(f"editor:{obj.pk}", None)
        wf.audit(request.person, obj.archive, "Объект зарегистрирован и доступен участникам архива", obj)
        messages.success(request, "Объект зарегистрирован и доступен участникам архива.")
        return redirect("detail", pk)
    state = undo.current(request, obj) if request.GET.get("edit") else None
    if not state or request.GET.get("edit") != str(state.pk) or state.revision != obj.updated_at:
        state = undo.start(request, obj)
    transcripts = obj.transcripts.filter(archive=obj.archive)
    edit_form = ObjectForm(instance=obj) if obj.status == "registered" else None
    if edit_form:
        edit_form.fields["participants"].viewer = request
    return render(request, "pages/workspace.html", {
        "state": state,
        "edit_form": edit_form,
        "me": request.member, "classes": Object.Danger.choices,
        "senior": obj.archive.archive_memberships.filter(subject=request.person, role="senior").exists(),
        "title": "Редактор досье", "obj": obj, "people_count": obj.participants.count(),
        "transcripts": transcripts, "items": [
            ("media", "Медиа", obj.media_files.all(), EXPLANATIONS["media"]),
            ("artifact", "Артефакты", obj.artifacts.all(), EXPLANATIONS["artifact"]),
            ("transcript", "Стенограммы", transcripts, EXPLANATIONS["transcript"]),
            ("visual", "Визуализация", Visualization.objects.filter(object=obj), EXPLANATIONS["visual"]),
        ],
    })


EXPLANATIONS = {
    "media": "Фотографии, аудиозаписи и видео события. Чтобы описать файл в визуализации, свяжите его с артефактом.",
    "artifact": "Предмет, документ или файл, связанный с событием. В таблицу досье попадут его номер, тип и примечание.",
    "transcript": "Текст разговора с репликами участников. Запись открывается на отдельных листах по 1800 символов.",
    "visual": "Наблюдения исследователя. Выберите артефакты и добавьте общий текст или отдельное пояснение к каждому.",
}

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
    try:
        state = undo.checked(request, obj)
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
        return redirect("workspace", pk)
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
                        undo.release(old, state)
                obj.save(update_fields=["updated_at"])
                undo.record(state, obj, kind)
        except ValidationError as exc:
            form.add_error(None, " ".join(exc.messages))
        else:
            wf.audit(request.person, obj.archive, "Материал сохранён", obj)
            messages.success(request, "Материал сохранён.")
            return redirect(undo.workspace_url(obj, state, kind))
    hint = "Общая стенограмма. Изменения сохранятся отдельной копией в этом досье." if shared else obj.title
    return editor(request, title, form, undo.workspace_url(obj, state, kind), hint + " · " + EXPLANATIONS[kind])


@protected
def part_delete(request, pk, kind, item_id):
    obj = owned(request, pk)
    item, _, title = part(obj, kind, item_id)
    try:
        state = undo.checked(request, obj)
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
        return redirect("workspace", pk)
    shared = kind == "transcript" and item.related_objects.exclude(pk=pk).exists()
    if request.method == "POST":
        try:
            with transaction.atomic():
                if shared:
                    item.related_objects.remove(obj)
                else:
                    if kind == "media":
                        undo.release(item.file, state)
                    if kind == "artifact" and item.depictions.exists():
                        raise ValidationError("Артефакт выбран в визуализации.")
                    item.delete()
                obj.save(update_fields=["updated_at"])
                undo.record(state, obj, kind)
        except (ProtectedError, ValidationError):
            messages.error(request, "Материал связан с другими записями или обязателен для досье. "
                           "Сначала уберите зависимые связи либо замените содержимое.")
        else:
            wf.audit(request.person, obj.archive, "Материал удалён из досье", obj)
            messages.success(request, "Материал удалён из досье.")
        return redirect(undo.workspace_url(obj, state, kind))
    warning = ("Общая стенограмма останется в остальных досье." if shared else
               "Материал будет удалён из этого досье.")
    return confirm(request, "Удалить материал", f"{title} · {item}. {warning}",
                   undo.workspace_url(obj, state, kind))


@protected
def part_reset(request, pk, kind):
    obj = owned(request, pk)
    if kind not in PARTS:
        raise Http404
    back = reverse("workspace", args=[pk])
    try:
        state = undo.checked(request, obj)
        if not state or kind not in state.changed:
            raise Http404
        back = undo.workspace_url(obj, state, kind)
        if request.method == "GET":
            return confirm(request, "Обнулить всё",
                           f"Раздел «{PARTS[kind][2]}» вернётся к состоянию на момент открытия редактора. "
                           "Добавленные за этот сеанс записи раздела исчезнут. Остальные разделы сохранятся.", back)
        undo.restore(obj, state, kind)
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
        return redirect(back)
    except (ProtectedError, IntegrityError):
        messages.error(request, "Раздел связан с другими материалами. Сначала отмените изменения в зависимом разделе.")
    else:
        wf.audit(request.person, obj.archive, "Восстановлено состояние раздела при открытии редактора", obj)
        messages.success(request, "Восстановлено состояние раздела при открытии редактора.")
    return redirect(back)
