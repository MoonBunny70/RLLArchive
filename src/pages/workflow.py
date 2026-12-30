from contextlib import ExitStack
from datetime import timedelta
from hashlib import sha256
from secrets import token_urlsafe

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import UploadedFile
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from accounts.models import Subject
from archive.models import (Action, ApprovalAttachment, ApprovalRequest, Artifact, AuditLog,
                            Invitation, Media, Membership, Notification, Object, StandingPermission)

STANDING = (Action.DRAFT, Action.GUEST)


def archive_numbers(archive):
    return dict(Invitation.objects.filter(archive=archive, status="accepted", guest__isnull=False)
                .order_by("pk").values_list("recipient_id", "guest__personal_number"))


def audit(actor, archive, event, entity, subject=None):
    if isinstance(entity, Object):
        event = f"{event} · {entity.personal_number or 'Черновик'} · {entity.title}"[:100]
    AuditLog.objects.create(archive=archive, actor=actor, subject=subject, event=event,
                            entity=entity._meta.model_name, entity_id=entity.pk)


def manages(member):
    return member.status == "active" and (member.role == "senior" or (
        member.role == "junior" and member.can_manage_standing_permissions))


def allowed(member, action):
    if member.status != "active":
        return False
    return member.can_write or (action in STANDING and member.grants.filter(
        action=action, revoked_at=None).exists())


def grant(actor, member, action, enable):
    if action not in STANDING or member.role != "observer" or member.status != "active":
        raise ValidationError("Разрешение недоступно.")
    if enable:
        member.grants.get_or_create(action=action, revoked_at=None, defaults={"granted_by": actor})
    else:
        member.grants.filter(action=action, revoked_at=None).update(revoked_at=timezone.now(), revoked_by=actor)
    audit(actor, member.archive, ("Выдано · " if enable else "Отозвано · ") + Action(action).label,
          member, member.subject)


def invalidate(member, actor):
    now = timezone.now()
    member.grants.filter(revoked_at=None).update(revoked_at=now, revoked_by=actor)
    requests = ApprovalRequest.objects.filter(archive=member.archive, author=member.subject, status="pending")
    for req in requests:
        audit(actor, member.archive, "Отозвано при смене доступа · " + req.get_action_display(), req, member.subject)
    requests.update(status="withdrawn", decided_at=now, reviewer=actor)
    Invitation.objects.filter(archive=member.archive, status="pending").filter(
        Q(sender=member.subject) | Q(guest=member.subject) | Q(recipient=member.subject)
    ).update(status="cancelled", decided_at=now)


def issue(request, archive, role, email="", days=7, guest=None, recipient_id=None, number="", link=False):
    if sum(map(bool, (email, recipient_id, link))) != 1:
        raise ValidationError("Нужен один получатель.")
    recipient = None
    if recipient_id:
        recipient = Subject.objects.filter(pk=recipient_id, personal_number=number, status="active",
                                           user__is_active=True).first()
        if not recipient:
            raise ValidationError("Получатель недоступен.")
        if Membership.objects.filter(archive=archive, subject=recipient).exclude(status="ended").exists():
            raise ValidationError("Этот субъект уже состоит в архиве.")
    if email and settings.EMAIL_BACKEND.endswith("dummy.EmailBackend"):
        raise ValidationError("SMTP не настроен. Укажите настройки почты в .env или пригласите по личному номеру.")
    token = token_urlsafe(32)
    item = Invitation.objects.create(
        archive=archive, sender=request.person, role=role, guest=guest, recipient=recipient, email=email,
        token_hash=sha256(token.encode()).hexdigest(), expires_at=timezone.now() + timedelta(days=days))
    path = reverse("join", args=[token])
    url = settings.RLL_PUBLIC_URL + path if settings.RLL_PUBLIC_URL else request.build_absolute_uri(path)
    if email:
        if not settings.RLL_PUBLIC_URL and not settings.DEBUG and "locmem" not in settings.EMAIL_BACKEND:
            raise ValidationError("Для приглашений по почте укажите RLL_PUBLIC_URL в настройках.")
        sent = send_mail("Приглашение в RLL Archive",
                         f"Вас пригласили в архив «{archive.title}».\nРоль — {item.get_role_display()}.\n"
                         f"Ссылка действует {days} дн.\n{url}", None, [email])
        if not sent:
            raise ValidationError("Не удалось отправить письмо.")
    audit(request.person, archive, "Создано приглашение", item, recipient)
    return url


def accept(item, person):
    if not Membership.objects.filter(archive=item.archive, subject=item.sender, status="active",
                                     role__in=["senior", "junior"], subject__status="active").exists():
        raise ValidationError("Приглашение больше не действует.")
    member, created = Membership.objects.get_or_create(
        archive=item.archive, subject=person, defaults={"role": item.role})
    if not created:
        if member.status != "ended":
            raise ValidationError("Членство уже есть или приостановлено. Обратитесь к старшему держателю.")
        invalidate(member, person)
        member.status = "active"
        member.role = item.role
        member.can_manage_standing_permissions = False
        member.save()
    if item.guest_id:
        guest = Membership.objects.filter(archive=item.archive, subject=item.guest, status="active",
                                          subject__user=None, role="observer").first()
        if not guest:
            raise ValidationError("Субъект уже связан или исключён.")
        # Limit the identity change to the inviting archive.
        for obj in Object.objects.filter(archive=item.archive, participants=item.guest):
            obj.participants.add(person)
            obj.participants.remove(item.guest)
            obj.save(update_fields=["updated_at"])
        Object.objects.filter(archive=item.archive, author=item.guest).update(author=person, updated_at=timezone.now())
        guest.status = "ended"
        guest.save(update_fields=["status"])
    item.archive.accessapplication_set.filter(subject=person).delete()
    audit(person, item.archive, "Принято приглашение", item, person)


def notify(req):
    recipients = Membership.objects.filter(
        archive_id=req.archive_id, status="active", subject__status="active",
        subject__user__is_active=True,
    )
    if req.status == ApprovalRequest.State.PENDING:
        kind = Notification.Kind.SUBMITTED
        recipients = recipients.filter(role__in=["junior", "senior"]).exclude(subject_id=req.author_id)
    else:
        # A completed review no longer needs attention from the other holders.
        req.notifications.filter(kind="submitted", read_at=None).update(read_at=timezone.now())
        if req.status not in (ApprovalRequest.State.APPROVED, ApprovalRequest.State.REJECTED):
            return
        kind = req.status
        recipients = recipients.filter(subject_id=req.author_id)
    Notification.objects.bulk_create([
        Notification(recipient_id=pk, request=req, kind=kind)
        for pk in recipients.values_list("pk", flat=True)
    ], ignore_conflicts=True)


@transaction.atomic
def new_request(member, action, data, target=None, uploads=(), existing=()):
    req = ApprovalRequest.objects.create(
        author=member.subject, archive=member.archive, action=action, proposal=data, target=target,
        snapshot=target.updated_at if target else None)
    for position, (kind, file) in enumerate(uploads):
        ApprovalAttachment.objects.create(request=req, position=position, kind=kind, temporary=file)
    for position, media in enumerate(existing, start=len(uploads)):
        ApprovalAttachment.objects.create(request=req, position=position, kind=media.media_type, media=media)
    audit(member.subject, member.archive, "Запрос · " + req.get_action_display(), req, member.subject)
    notify(req)
    return req


def remove_attachments(req):
    for attachment in req.attachments.all():
        field = attachment.temporary
        if field:
            transaction.on_commit(lambda f=field: f.storage.delete(f.name), robust=True)
    req.attachments.all().delete()


def purge():
    AuditLog.objects.filter(created_at__lt=timezone.now() - timedelta(days=7)).delete()
    cutoff = timezone.now() - timedelta(days=30)
    ids = ApprovalRequest.objects.filter(status__in=["rejected", "withdrawn"], decided_at__lte=cutoff)
    count = 0
    for pk in ids.values_list("pk", flat=True).iterator():
        with transaction.atomic():
            req = ids.select_for_update().filter(pk=pk).first()
            if req:
                remove_attachments(req)
                req.delete()
                count += 1
    return count


def apply_proposal(request, req):
    with ExitStack() as stack:
        _apply(request, req, stack)


def _apply(request, req, stack):
    from .editor_forms import GuestForm, ObjectForm

    if req.action == Action.GUEST:
        form = GuestForm(req.proposal)
        if not form.is_valid():
            raise ValidationError("Проверьте анкету субъекта.")
        Membership.objects.create(archive=req.archive, subject=form.save())
        return
    if req.action == Action.INVITE:
        issue(request, req.archive, "observer", **req.proposal)
        return
    if req.action == Action.EDIT:
        obj = Object.objects.select_for_update().filter(
            pk=req.target_id, archive=req.archive, status="draft", open_proposals=True).first()
        if not obj or obj.updated_at != req.snapshot:
            raise ValidationError("Черновик изменён или закрыт. Нужен новый запрос.")
    else:
        obj = Object(archive=req.archive, author=req.author)
    files = {}
    attachments = list(req.attachments.all())
    for link in attachments:
        if link.kind == "cover":
            field = link.temporary
            files["photo"] = UploadedFile(stack.enter_context(field.open("rb")), name=field.name.split("/")[-1], size=field.size)
    old_photo = obj.photo.name
    form = ObjectForm(req.proposal, files, instance=obj)
    if not form.is_valid():
        raise ValidationError("Поля или состав участников изменились. Подайте новый запрос.")
    obj = form.save()
    if old_photo and old_photo != obj.photo.name:
        from .undo import discard
        discard(Object(photo=old_photo).photo)
    for link in attachments:
        if link.kind == "cover":
            continue
        if link.media_id:
            media = link.media
            if media.object_id != obj.pk:
                raise ValidationError("Файл больше не доступен.")
        else:
            field = link.temporary
            media = Media(object=obj, media_type=link.kind)
            media.file.save(field.name.split("/")[-1], stack.enter_context(field.open("rb")), save=False)
            media.save()
        Artifact.objects.get_or_create(object=obj, media=media, defaults={
            "artifact_type": media.media_type, "description": media.personal_number})
    req.target = obj
    remove_attachments(req)
