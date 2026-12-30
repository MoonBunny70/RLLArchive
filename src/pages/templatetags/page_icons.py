from django import template

register = template.Library()

GROUPS = {
    "subject": {"friend_profile", "profile", "person", "profile_edit", "profile_delete"},
    "archive": {"archive", "archive_new", "archive_edit", "archive_delete"},
    "file": {"detail", "workspace"},
    "bell": {"notifications"},
    "lock": {"login", "register", "join", "accept_invite", "permissions"},
    "team": {"friends", "members", "member_change", "invitations", "requests"},
    "edit": {"object_new", "object_edit", "object_delete", "part_new", "part_edit",
             "part_delete", "part_reset", "propose", "propose_edit"},
}


@register.simple_tag
def page_icon(view):
    icon = next((name for name, routes in GROUPS.items() if view in routes), "home")
    return f"pages/icons/{icon}.svg"
