from datetime import timedelta
from hashlib import sha256
from smtplib import SMTPException

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from accounts.models import Subject
from archive.models import (Action, ApprovalAttachment, ApprovalRequest, Archive, AuditLog,
                            Invitation, Membership, Object)
from . import workflow as wf
from .editor import access, editor, payload, protected
from .editor_forms import GuestForm, InvitationForm, InviteProposalForm, ProposalForm
from .views import private_file
from .playback import play


def current(request, pk):
    archive = access(request, pk, read=True)
    return Membership.objects.get(archive=archive, subject=request.person, status="active")


def error_text(exc):
    if isinstance(exc, ValidationError):
        return " ".join(exc.messages)
    return "Проверьте доступность файлов и настройки почты. Операция не выполнена."


@protected
def invitations(request, pk):
    archive = access(request, pk, senior=True)
    now = timezone.now()
    rows = Invitation.objects.filter(archive=archive)
    rows.filter(status="pending", expires_at__lte=now).update(status="expired", decided_at=now)
    link = None
    form = InvitationForm(payload(request), archive=archive)
    if form.is_valid():
        try:
            with transaction.atomic():
                url = wf.issue(request, archive, **form.cleaned_data)
        except (ValidationError, SMTPException, OSError) as exc:
            form.add_error(None, error_text(exc))
        else:
            if form.cleaned_data.get("link"):
                link = url
            else:
                messages.success(request, "Приглашение отправлено.")
                return redirect("invitations", pk)
    history = request.method == "GET" and request.GET.get("tab") == "history"
    return render(request, "pages/invitations.html", {
        "title": "Приглашения", "archive": archive, "form": form,
        "history": history, "link": link,
        "rows": rows.select_related("recipient", "guest").order_by("-pk") if history else [],
    })


@protected
@require_POST
def cancel_invite(request, pk, iid):
    archive = access(request, pk, senior=True)
    item = get_object_or_404(Invitation, archive=archive, pk=iid, status="pending")
    item.status = "cancelled"
    item.decided_at = timezone.now()
    item.save()
    wf.audit(request.person, archive, "Отмена приглашения", item)
    return redirect(reverse("invitations", args=[pk]) + "?tab=history")


@never_cache
def join(request, token):
    digest = sha256(token.encode()).hexdigest()
    item = get_object_or_404(Invitation, token_hash=digest, status="pending",
                             archive__status="active", expires_at__gt=timezone.now())
    request.session["joining"] = item.token_hash
    return redirect("accept_invite")


@never_cache
def landing(request):
    if not request.session.get("joining"):
        raise Http404
    if not request.user.is_authenticated:
        return render(request, "pages/join.html", {"title": "Приглашение"})
    return decide_invite(request)


@protected
def decide_invite(request, iid=None):
    target = (dict(pk=iid, recipient=request.person, email="") if iid is not None
              else dict(token_hash=request.session["joining"]))
    invites = Invitation.objects.filter(**target, archive__status="active",
                                         status="pending", expires_at__gt=timezone.now())
    item = get_object_or_404(invites)
    if request.method == "POST":
        get_object_or_404(Archive.objects.select_for_update(), pk=item.archive_id, status="active")
        item = get_object_or_404(invites.select_for_update(of=("self",)), expires_at__gt=timezone.now())
        if request.POST.get("invitation") != str(item.pk):
            raise Http404
    person = request.person
    if ((item.recipient_id and item.recipient_id != person.pk) or
            (item.email and item.email.casefold() != request.user.email.casefold())):
        raise PermissionDenied
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "accept":
            try:
                with transaction.atomic():
                    if item.guest_id and (not request.POST.get("confirm_guest") or
                                          not request.user.check_password(request.POST.get("password", ""))):
                        raise ValidationError("Подтвердите личность и введите текущий пароль.")
                    wf.accept(item, person)
            except ValidationError as exc:
                messages.error(request, error_text(exc))
                return redirect(request.path)
            item.status = "accepted"
        elif action == "decline":
            item.status = "declined"
            wf.audit(person, item.archive, "Отказ от приглашения", item, person)
        else:
            raise Http404
        item.recipient = person
        item.decided_at = timezone.now()
        item.save()
        if iid is None:
            request.session.pop("joining", None)
        messages.success(request, item.get_status_display())
        return redirect("archive")
    return render(request, "pages/join.html", {"title": "Приглашение", "item": item})


@protected
def permissions(request, pk):
    me = current(request, pk)
    if not wf.manages(me):
        raise PermissionDenied
    members = Membership.objects.filter(archive=me.archive, status="active",
                                         subject__user__isnull=False, subject__status="active")
    if request.method == "POST":
        if not request.POST.get("member", "").isdecimal():
            raise Http404
        target = get_object_or_404(members, pk=request.POST.get("member"))
        action = request.POST.get("action")
        enable = request.POST.get("enable") == "1"
        if action == "delegate" and me.role == "senior" and target.role == "junior":
            target.can_manage_standing_permissions = enable
            target.save(update_fields=["can_manage_standing_permissions"])
            wf.audit(request.person, me.archive, "Делегирование" if enable else "Отмена делегирования",
                     target, target.subject)
        elif action in wf.STANDING and target.role == "observer":
            wf.grant(request.person, target, action, enable)
        else:
            raise PermissionDenied
        messages.success(request, "Права обновлены.")
        return redirect("permissions", pk)
    observers = members.filter(role="observer").select_related("subject")
    for item in observers:
        item.options = [(action, wf.allowed(item, action)) for action in wf.STANDING]
    return render(request, "pages/permissions.html", {
        "title": "Постоянные разрешения", "me": me, "observers": observers,
        "juniors": members.filter(role="junior").select_related("subject"),
    })


@protected
def requests_page(request, pk):
    me = current(request, pk)
    wf.purge()
    qs = ApprovalRequest.objects.filter(archive=me.archive)
    if not me.can_write:
        qs = qs.filter(author=request.person)
    rows = qs.select_related("author", "reviewer", "target").prefetch_related("attachments").order_by("-pk")
    people_ids = {pid for r in rows for pid in r.proposal.get("participants", [])}
    from .privacy import name
    names = {p.pk: f"{name(request, p)} ({p.personal_number})" for p in Subject.objects.filter(pk__in=people_ids)}
    links = dict(Object.objects.filter(archive=me.archive, status="registered").values_list("pk", "personal_number"))
    for row in rows:
        row.participant_names = ", ".join(names.get(pid, "—") for pid in row.proposal.get("participants", []))
        row.link_names = ", ".join(links.get(i, "—") for i in row.proposal.get("related_objects", []))
    return render(request, "pages/requests.html", {
        "title": "Журнал действий", "me": me, "manager": wf.manages(me),
        "rows": rows,
        "events": AuditLog.objects.filter(archive=me.archive, created_at__gte=timezone.now() - timedelta(days=7))
        .filter(**({} if me.can_write else {"actor": request.person})).select_related("actor", "subject").order_by("-pk"),
        "drafts": Object.objects.filter(archive=me.archive, open_proposals=True, status="draft")
        .exclude(author=request.person) if not me.can_write else [],
        "grants": me.grants.filter(revoked_at=None),
    })


@protected
def propose(request, pk, action, target_id=None):
    me = current(request, pk)
    target = None
    if action not in Action.values or (action == "edit") != bool(target_id):
        raise Http404
    direct = wf.allowed(me, action)
    if action == "invite":
        form = InviteProposalForm(payload(request))
    elif action == "guest":
        form = GuestForm(payload(request))
    else:
        if action == "edit":
            target = get_object_or_404(Object, pk=target_id, archive=me.archive, status="draft",
                                       open_proposals=True)
            if target.author_id == request.person.pk or me.can_write:
                return redirect("object_edit", target.pk)
        elif direct:
            return redirect("object_new", pk)
        form = ProposalForm(payload(request), request.FILES or None,
                            instance=target or Object(archive=me.archive, author=request.person))
    if form.is_valid():
        if direct:
            try:
                with transaction.atomic():
                    if action == "guest":
                        Membership.objects.create(archive=me.archive, subject=form.save())
                    else:
                        wf.issue(request, me.archive, "observer", **form.cleaned_data)
            except (ValidationError, OSError, SMTPException) as exc:
                form.add_error(None, error_text(exc))
            else:
                messages.success(request, "Субъект добавлен." if action == "guest" else "Приглашение отправлено.")
                return redirect("archive")
        else:
            if action in ("draft", "edit"):
                data, uploads, existing = form.proposal()
                wf.new_request(me, action, data, target, uploads, existing)
            else:
                wf.new_request(me, action, form.cleaned_data)
            messages.success(request, "Запрос отправлен держателям.")
            return redirect("requests", pk)
    hint = "Действие выполнится сразу." if direct else "Держатели рассмотрят именно эту версию предложения."
    if action == "draft":
        hint += " После одобрения заполните материалы черновика и передайте его держателю для регистрации."
    return editor(request, Action(action).label, form, reverse("requests", args=[pk]), hint,
                  submit="Сохранить" if direct else "Отправить запрос", group=me)


@protected
@require_POST
def decide(request, pk, rid):
    me = current(request, pk)
    req = get_object_or_404(ApprovalRequest.objects.select_for_update(), archive=me.archive,
                            pk=rid, status="pending")
    decision = request.POST.get("action")
    if decision == "withdraw":
        if req.author_id != request.person.pk:
            raise PermissionDenied
        req.status = "withdrawn"
    else:
        if not me.can_write or req.author_id == request.person.pk:
            raise PermissionDenied
        if decision in ("approve", "always"):
            member = get_object_or_404(Membership, subject=req.author, archive=me.archive, status="active",
                                       role="observer", subject__status="active")
            if decision == "always" and (not wf.manages(me) or req.action not in wf.STANDING):
                raise PermissionDenied
            try:
                with transaction.atomic():
                    wf.apply_proposal(request, req)
                    if decision == "always":
                        wf.grant(request.person, member, req.action, True)
            except (ValidationError, OSError, SMTPException) as exc:
                messages.error(request, error_text(exc))
                return redirect("requests", pk)
            req.status = "approved"
        elif decision == "reject":
            req.status = "rejected"
        else:
            raise Http404
    req.reviewer = request.person
    req.decided_at = timezone.now()
    req.comment = request.POST.get("comment", "")[:300]
    req.save()
    wf.notify(req)
    wf.audit(request.person, me.archive, req.get_status_display() + " · " + req.get_action_display(),
             req, req.author)
    messages.success(request, req.get_status_display())
    return redirect("requests", pk)


@protected
def attachment(request, pk, aid):
    me = current(request, pk)
    item = get_object_or_404(ApprovalAttachment, pk=aid, request__archive=me.archive,
                             request__status="pending")
    if not me.can_write and item.request.author_id != request.person.pk:
        raise PermissionDenied
    if item.media_id and (item.media.object.archive_id != pk or item.media.object_id != item.request.target_id):
        raise Http404
    field = item.media.file if item.media_id else item.temporary
    if request.GET.get("play") == "1" and item.kind in ("audio", "video"):
        return play(request, field, item.kind)
    return private_file(field, item.kind in ("cover", "image"))
