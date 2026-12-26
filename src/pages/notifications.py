from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from archive.models import Notification


def unread_count(user):
    return Notification.objects.for_user(user).filter(read_at=None).count()


@never_cache
@login_required
@require_GET
def count(request):
    return JsonResponse({"unread": unread_count(request.user)})


@never_cache
@login_required
@require_GET
def inbox(request):
    items = Notification.objects.for_user(request.user).select_related(
        "recipient__archive", "request__author", "request__reviewer")
    total = unread_count(request.user)
    if request.GET.get("preview") == "1":
        response = render(request, "pages/notification_panel.html", {
            "items": items[:6], "unread": total, "preview": True,
        })
        response["X-Unread"] = str(total)
        return response
    return render(request, "pages/notifications.html", {
        "title": "Уведомления", "items": Paginator(items, 20).get_page(request.GET.get("page")),
        "unread": total,
    })


@never_cache
@login_required
@require_POST
def open_item(request, pk):
    items = Notification.objects.for_user(request.user)
    item = get_object_or_404(items.select_related("recipient"), pk=pk)
    items.filter(pk=pk, read_at=None).update(read_at=timezone.now())
    url = reverse("requests", args=[item.recipient.archive_id])
    return redirect(f"{url}#request-{item.request_id}")


@never_cache
@login_required
@require_POST
def read_all(request):
    Notification.objects.for_user(request.user).filter(read_at=None).update(read_at=timezone.now())
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"unread": unread_count(request.user)})
    return redirect("notifications")
