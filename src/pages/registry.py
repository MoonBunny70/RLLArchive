from io import BytesIO
import re

from PIL import Image, ImageOps
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import connection
from django.db.models import Count, OuterRef, Q, Subquery
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from accounts.models import Subject
from archive.models import AccessApplication, Archive, Media, Membership, Object
from . import workflow as wf
from .privacy import avatar_file
from .editor import protected, access
from .views import memberships, private_file, subject_file


def cards(records):
    covers = Media.objects.filter(object_id=OuterRef("pk"), media_type="image").order_by("pk")
    return records.annotate(cover_id=Subquery(covers.values("pk")[:1]))


def dated(records):
    values = list(records)
    for obj in values:
        obj.edited = (obj.updated_at - (obj.registered_at or obj.fixation_date)).total_seconds() >= 1
    return values


def registry(request):
    groups = memberships(request.user).order_by("archive__number")
    ids = list(groups.values_list("archive_id", flat=True))
    selected = request.session.get("selected_archive")
    index = ids.index(selected) + 1 if selected in ids else 1
    page = Paginator(ids, 1).get_page(request.GET.get("fund", index))
    query = request.GET.get("q", "").strip()[:100]
    risk = request.GET.get("risk", "")
    state = request.GET.get("state", "")
    group = None
    sheet = None
    if ids:
        group = get_object_or_404(groups, archive_id=page.object_list[0])
        if selected != group.archive_id:
            request.session["selected_archive"] = group.archive_id
        group.may_create = wf.allowed(group, "draft")
        queue = group.archive.approvalrequest_set.filter(status="pending")
        group.pending = (queue if group.can_write else queue.filter(author=group.subject)).count()
        drafts = Q(status="draft")
        if not group.can_write:
            drafts &= Q(author__user=request.user)
        records = cards(Object.objects.filter(Q(status="registered") | drafts, archive=group.archive))
        group.stats = records.aggregate(
            total=Count("pk"), alpha=Count("pk", filter=Q(danger="alpha")),
            beta=Count("pk", filter=Q(danger="beta")), gamma=Count("pk", filter=Q(danger="gamma")),
            drafts=Count("pk", filter=Q(status="draft")), registered=Count("pk", filter=Q(status="registered")))
        if risk in Object.Danger.values:
            records = records.filter(danger=risk)
        if state in ("draft", "registered"):
            records = records.filter(status=state)
        if query:
            if connection.vendor == "sqlite":
                # SQLite LIKE does not fold Cyrillic case.
                ids = [pk for pk, title, code in records.values_list("pk", "title", "personal_number")
                       if query.casefold() in title.casefold() or query.casefold() in (code or "").casefold()]
                records = records.filter(pk__in=ids)
            else:
                records = records.filter(Q(title__icontains=query) | Q(personal_number__icontains=query))
        records = records.order_by("status", "-updated_at", "-pk")
        size = 24 if group.list_view else 12
        # The creation slot occupies index zero, including in an empty archive.
        sheet = Paginator(range(records.count() + 1), size).get_page(request.GET.get("sheet", 1))
        group.entries = dated(records[max(0, sheet.start_index()-2):sheet.end_index()-1])
        for obj in group.entries:
            own = obj.author_id == group.subject_id
            obj.may_edit = (own or group.can_write) if obj.status == "draft" else own and group.can_write
            obj.may_delete = own and obj.may_edit
        group.rows = (len(sheet.object_list) + 1) // 2
    if group and request.headers.get("X-Archive") == str(group.archive_id):
        response = render(request, "pages/results.html", {"m": group, "fund": page, "sheet": sheet,
            "q": query, "risk": risk, "state": state, "filtered": bool(query or risk or state)})
        response["X-Archive"] = str(group.archive_id)
        return response
    return render(request, "pages/archive.html", {
        "q": query, "risk": risk, "state": state, "filtered": bool(query or risk or state),
        "title": "Архивы", "memberships": [group] if group else [], "fund": page, "sheet": sheet,
        "owned_count": Archive.objects.filter(created_by__user=request.user, status="active").count(),
        "archive_limit": Archive.LIMIT,
    })


@protected
@require_POST
def layout(request, pk):
    access(request, pk, read=True)
    request.member.list_view = request.POST.get("layout") == "list"
    request.member.save(update_fields=["list_view"])
    request.session["selected_archive"] = pk
    return redirect("archive")


@protected
def subject(request, pk, avatar=False, archive_id=None):
    if archive_id:
        archive = access(request, archive_id, senior=True)
        person = get_object_or_404(Subject, pk=pk, archive_memberships__archive=archive,
                                   archive_memberships__status__in=["active", "suspended"])
        person.archive_number = wf.archive_numbers(archive).get(pk)
    else:
        person = get_object_or_404(Subject, pk=pk, status="active", user__is_active=True)
    if avatar:
        return private_file(avatar_file(request, person), True)
    if person.pk == request.person.pk:
        return redirect("profile")
    return subject_file(request, person, directory=True, archive_id=archive_id)


def latest(archive):
    return cards(Object.objects.filter(archive=archive, status="registered")).order_by("-registered_at", "-pk")[:6]


@protected
def thumbnail(request, pk, oid):
    archive = get_object_or_404(Archive, pk=pk, discoverable=True, status="active")
    obj = next((o for o in latest(archive) if o.pk == oid), None)
    if not obj:
        raise Http404
    field = obj.photo or get_object_or_404(Media, pk=obj.cover_id, object=obj, media_type="image").file
    try:
        with field.open("rb") as stream, Image.open(stream) as image:
            image.thumbnail((440, 300))
            out = BytesIO()
            ImageOps.exif_transpose(image).convert("RGB").save(out, "JPEG", quality=78)
    except (OSError, ValueError, Image.DecompressionBombError):
        raise Http404
    return HttpResponse(out.getvalue(), content_type="image/jpeg")


@protected
def search(request):
    number = request.GET.get("number", "").strip().upper()
    match = re.fullmatch(r"FOUNDRLL-([0-9]{1,9})", number)
    if not match:
        from .friends import friends
        return friends(request)
    archive = Archive.objects.filter(number=int(match[1]), status="active").select_related("created_by").first()
    context = {"title": "Поиск архива", "number": number, "hidden": bool(archive)}
    if archive and archive.discoverable:
        context.update(fund=archive, entries=dated(latest(archive)),
                       member=Membership.objects.filter(archive=archive, subject=request.person).exclude(status="ended").first(),
                       pending=AccessApplication.objects.filter(archive=archive, subject=request.person).exists())
    return render(request, "pages/lookup.html", context)


def applications(user):
    return AccessApplication.objects.filter(archive__created_by__user=user, archive__created_by__status="active",
        archive__status="active", archive__discoverable=True, subject__status="active",
        subject__user__is_active=True).select_related("subject", "archive")


@protected
@require_POST
def apply(request, pk):
    archive = get_object_or_404(Archive.objects.select_for_update(), pk=pk, status="active", discoverable=True)
    if Membership.objects.filter(archive=archive, subject=request.person).exclude(status="ended").exists():
        raise Http404
    _, created = AccessApplication.objects.get_or_create(archive=archive, subject=request.person)
    if created:
        wf.audit(request.person, archive, "Заявка на вступление", archive, request.person)
    return redirect(reverse("search") + "?number=" + archive.code)


@protected
@require_POST
def review(request, pk, aid):
    archive = get_object_or_404(Archive.objects.select_for_update(), pk=pk, created_by=request.person,
                                status="active", discoverable=True)
    row = get_object_or_404(applications(request.user), pk=aid, archive=archive)
    action = request.POST.get("action")
    if action == "accept":
        member, created = Membership.objects.get_or_create(archive=archive, subject=row.subject)
        if not created and member.status == "ended":
            wf.invalidate(member, request.person)
            member.role = "observer"
            member.status = "active"
            member.can_manage_standing_permissions = False
            member.save()
    elif action != "decline":
        raise Http404
    event = "Заявка одобрена" if action == "accept" else "Заявка отклонена"
    wf.audit(request.person, archive, event, archive, row.subject)
    messages.success(request, event)
    row.delete()
    return redirect("notifications")
