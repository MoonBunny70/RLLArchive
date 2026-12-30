import re
from pathlib import Path

from django.http import Http404, HttpResponse, StreamingHttpResponse

TYPES = {
    "audio": {"mp3": "audio/mpeg", "wav": "audio/wav", "ogg": "audio/ogg", "m4a": "audio/mp4",
              "webm": "audio/webm", "flac": "audio/flac", "aac": "audio/aac"},
    "video": {"mp4": "video/mp4", "webm": "video/webm", "mov": "video/quicktime", "ogv": "video/ogg"},
}


def chunks(stream, remaining):
    with stream:
        while remaining > 0:
            data = stream.read(min(65536, remaining))
            if not data:
                break
            remaining -= len(data)
            yield data


def play(request, field, kind):
    mime = TYPES[kind].get(Path(field.name).suffix[1:].lower())
    if not mime:
        raise Http404
    try:
        size = field.size
        start, end = 0, size - 1
        match = re.fullmatch(r"bytes=([0-9]{0,20})-([0-9]{0,20})", request.headers.get("Range", ""))
        if match:
            first, last = match.groups()
            if first:
                start = int(first)
                if last:
                    end = min(end, int(last))
            else:
                start = max(0, size - int(last or 0))
            if start > end:
                return HttpResponse(status=416, headers={"Content-Range": f"bytes */{size}"})
        if not size:
            raise Http404
        stream = field.open("rb")
    except (ValueError, FileNotFoundError):
        raise Http404
    stream.seek(start)
    length = end - start + 1
    response = StreamingHttpResponse(chunks(stream, length), status=206 if match else 200, content_type=mime)
    response["Content-Length"] = length
    response["Accept-Ranges"] = "bytes"
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    if match:
        response["Content-Range"] = f"bytes {start}-{end}/{size}"
    return response
