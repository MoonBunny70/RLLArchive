from django.contrib import messages
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.models import Subject
from .privacy import avatar_file
from .editor import protected
from .models import Friendship
from .views import private_file, subject_file


def incoming(user):
    return Friendship.objects.filter(recipient__user=user, recipient__status="active", accepted=False,
        sender__status="active", sender__user__is_active=True).select_related("sender").order_by("-pk")


def relations(person):
    return Friendship.objects.filter(Q(sender=person) | Q(recipient=person),
        sender__status="active", recipient__status="active", sender__user__is_active=True,
        recipient__user__is_active=True).select_related("sender", "recipient")


def subjects(person):
    return Subject.objects.filter(status="active", user__is_active=True).exclude(pk=person.pk)


@protected
def friends(request):
    me = request.person
    number = request.GET.get("number", "").strip().upper()
    rows = relations(me)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "add":
            target = get_object_or_404(subjects(me), personal_number=request.POST.get("number", "").strip().upper())
            _, created = Friendship.objects.filter(Q(sender=target, recipient=me) | Q(sender=me, recipient=target)
                ).get_or_create(defaults={"sender": me, "recipient": target})
            messages.info(request, "Заявка отправлена." if created else "Заявка или дружба уже существует.")
        else:
            row_id = request.POST.get("id", "")
            if not row_id.isdecimal() or len(row_id) > 18:
                raise Http404
            row = get_object_or_404(rows.select_for_update(of=("self",)), pk=row_id)
            if action == "remove" and row.accepted:
                row.delete()
            elif action == "cancel" and not row.accepted and row.sender_id == me.pk:
                row.delete()
            else:
                raise Http404
        return redirect("friends")
    found = subjects(me).filter(personal_number=number).first() if number else None
    existing = None
    for row in rows:
        row.other = row.sender if row.recipient_id == me.pk else row.recipient
        if row.other == found:
            existing = row
    return render(request, "pages/friends.html", {"title": "Друзья", "rows": rows, "found": found,
                  "number": number, "existing": existing, "me": me})


@protected
@require_POST
def decide(request, pk):
    row = get_object_or_404(incoming(request.user).select_for_update(of=("self",)), pk=pk)
    action = request.POST.get("action")
    if action == "accept":
        row.accepted = True
        row.save(update_fields=["accepted"])
        return redirect("friends")
    if action != "decline":
        raise Http404
    row.delete()
    return redirect("notifications")


@protected
def profile(request, pk, avatar=False):
    row = get_object_or_404(relations(request.person), accepted=True, pk=pk)
    person = row.sender if row.recipient_id == request.person.pk else row.recipient
    if avatar:
        return private_file(avatar_file(request, person), True)
    return subject_file(request, person, friendship=row)
