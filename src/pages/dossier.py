from pathlib import Path
from random import Random

from django.db.models import Value
from django.db.models.functions import Length, Replace, Substr
from django.http import Http404

PAGE_SIZE = 1800


def signature(seed):
    # Reproduce the same pen strokes on every sheet of this file.
    rng = Random(seed)
    strokes = ["M5 45 Q75 -25 31 37 T63 24 C50 2 14 95 59 42"]
    for x in range(59, 130, 10):
        strokes.append(f"C{x+24} {rng.randrange(-12, 35)} {x-9} {rng.randrange(49, 68)} {x+10} 42")
    strokes.append(f"Q180 2 142 30 T{rng.randrange(25, 55)} 55 L179 39")
    return " ".join(strokes)


def dossier_page(obj, links, number):
    try:
        page = int(number)
    except ValueError:
        raise Http404
    total = 1
    context = {"page": page, "signature": signature(f"RLL-{obj.archive_id}-{obj.pk}")}
    records = obj.transcripts.filter(archive=obj.archive).order_by("fixation_date", "pk")
    # Count logical line breaks once, even for text submitted by Windows browsers.
    content = Replace(Replace("content", Value("\r\n"), Value("\n")), Value("\r"), Value("\n"))
    for record in records.only("name").annotate(size=Length(content)):
        count = max(1, (record.size + PAGE_SIZE - 1) // PAGE_SIZE)
        part = page - total
        if 1 <= part <= count:
            section = Substr(content, (part - 1) * PAGE_SIZE + 1, PAGE_SIZE)
            dialogue = records.filter(pk=record.pk).values_list(section, flat=True).first()
            context.update(record=record, part=part, parts=count, dialogue=dialogue)
        total += count
    if not 1 <= page <= total:
        raise Http404
    context["sheet_count"] = total
    if page != 1:
        return context

    visual = getattr(obj, "visualization", None)
    items = list(visual.selected_artifacts()) if visual else []
    if visual:
        context["numbers"] = [
            *(item.personal_number for item in items),
            *links.filter(depictions=visual).values_list("personal_number", flat=True),
        ]
    selected = {item.media_id for item in items if item.media_id}
    extras = []
    for item in items:
        if item.media_id:
            item.media.caption = Path(item.media.file.name).name
    for media in obj.media_files.exclude(pk__in=selected):
        media.caption = Path(media.file.name).name
        extras.append(media)
    context.update(visual_items=[item for item in items if item.visual_note or item.media_id],
                   extras=extras, photo_name=Path(obj.photo.name or "").name)
    return context
