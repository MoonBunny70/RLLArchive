from django import template
from pages.privacy import name, visible

register = template.Library()


@register.filter
def display_name(person, request):
    return name(request, person)


@register.filter
def has_photo(person, request):
    return bool(person and person.avatar and visible(request, person, "avatar"))
