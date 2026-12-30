from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError
from django.db.models import OuterRef, Q, Subquery
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.utils import timezone

from accounts.models import Subject
from archive.models import Archive, Media, Membership, Object
from . import workflow as wf
from .dossier import dossier_page, signature
from .forms import RegistrationForm
from .playback import play
from .privacy import FIELDS, avatar_file, name, visible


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
            return redirect("accept_invite" if request.session.get("joining") else "profile")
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


def subject_file(request, subject, object_id=None, friendship=None, directory=False, archive_id=None):
    context = {"title": "Досье личности", "person": subject, "object_id": object_id, "age": None, "friendship": friendship, "directory": directory, "archive_id": archive_id}
    if subject:
        context["signature"] = signature(f"subject-{subject.pk}")
        allowed = {key: visible(request, subject, key) for key in FIELDS}
        if "phone" not in subject.privacy:
            allowed["phone"] = False
        # Preserve the more restrictive legacy dossier until a user chooses settings.
        if object_id and not subject.privacy:
            for key in ("birth_date", "age", "height", "weight", "marital_status", "hometown",
                        "smoking_attitude", "alcohol_attitude", "hobbies"):
                allowed[key] = False
        context["allowed"] = allowed
        context["private"] = {key: getattr(subject, key) for key in FIELDS if key != "age" and allowed[key]}
        for key in ("gender", "status", "marital_status", "smoking_attitude", "alcohol_attitude"):
            if allowed[key]:
                context["private"][f"get_{key}_display"] = getattr(subject, f"get_{key}_display")()
        if not friendship and not directory and not object_id:
            context["memberships"] = memberships(request.user)
        birth = subject.birth_date
        today = timezone.localdate()
        if allowed["age"] and birth and birth <= today:
            context["age"] = today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))
    return render(request, "pages/profile.html", context)


@never_cache
@login_required
def profile(request):
    subject = Subject.objects.filter(user=request.user, status=Subject.Status.ACTIVE).first()
    return subject_file(request, subject)


@never_cache
@login_required
def archive(request):
    from .registry import registry
    return registry(request)


@never_cache
@login_required
def detail(request, pk):
    obj = get_object_or_404(visible_objects(request.user), pk=pk)
    numbers = wf.archive_numbers(obj.archive)
    obj.author.archive_number = numbers.get(obj.author_id, obj.author.personal_number)
    participants = list(obj.participants.all())
    for person in participants:
        person.archive_number = numbers.get(person.pk, person.personal_number)
    return render(request, "pages/detail.html", {
        "participants": participants,
        "title": obj.personal_number, "obj": obj,
        "editable": obj.author.user_id == request.user.pk and memberships(request.user).filter(
            archive=obj.archive, role__in=["senior", "junior"]).exists(),
        **dossier_page(obj, visible_objects(request.user).filter(archive=obj.archive, related_objects=obj),
                       request.GET.get("page", "1")),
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
    item = get_object_or_404(Media, pk=pk, object__in=readable(request.user))
    if request.GET.get("play") == "1" and item.media_type in {"audio", "video"}:
        return play(request, item.file, item.media_type)
    return private_file(item.file, item.media_type == Media.MediaType.IMAGE)


def readable(user):
    active = memberships(user)
    return Object.objects.filter(archive_id__in=active.values("archive_id")).filter(
        Q(status="registered") | Q(status="draft", author__user=user) |
        Q(status="draft", archive_id__in=active.filter(role__in=["senior", "junior"]).values("archive_id")))


@never_cache
@login_required
def cover(request, pk):
    obj = get_object_or_404(readable(request.user), pk=pk)
    return private_file(obj.photo, True)


def dossier_subject(user, pk, sid):
    obj = get_object_or_404(visible_objects(user), pk=pk)
    if obj.author_id == sid:
        return obj.author
    return get_object_or_404(obj.participants, pk=sid)


@never_cache
@login_required
def person(request, pk, sid):
    subject = dossier_subject(request.user, pk, sid)
    if subject.user_id == request.user.pk:
        return redirect("profile")
    subject.archive_number = wf.archive_numbers(Object.objects.get(pk=pk).archive).get(subject.pk)
    return subject_file(request, subject, pk)


@never_cache
@login_required
def person_avatar(request, pk, sid):
    return private_file(avatar_file(request, dossier_subject(request.user, pk, sid)), True)


@never_cache
@login_required
def people(request, pk):
    from django.http import JsonResponse
    group = get_object_or_404(memberships(request.user), archive_id=pk)
    people = group.archive.archive_memberships.filter(status="active", subject__status="active").select_related("subject")
    numbers = wf.archive_numbers(group.archive)
    return JsonResponse({"people": [{"id": m.subject_id,
        "label": f"{numbers.get(m.subject_id, m.subject.personal_number)} · {name(request, m.subject)}"}
        for m in people]})
