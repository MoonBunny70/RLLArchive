from django import template

from pages.notifications import unread_count

register = template.Library()
register.simple_tag(unread_count)
