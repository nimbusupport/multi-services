"""Read order-specific audio from the studio inbox and its Done folder."""

import io
import os
import re
import struct
import wave
from urllib.parse import quote

from flask import Response


AUDIO_TYPES = {"audio/wav", "audio/x-wav", "audio/wave", "audio/mpeg", "audio/mp4", "audio/ogg"}
PREVIEW_LIMIT = 2 * 1024 * 1024


def matches(item, folders, order_number):
    if (item.get("trashed") or item.get("mimeType") not in AUDIO_TYPES
            or not set(folders).intersection(item.get("parents", []))):
        return False
    stem = os.path.splitext(item["name"])[0].strip()
    # Match a full Nimbus order or the studio's leading/trailing order number.
    # Never treat part of a phone number or business ID as an order suffix.
    full = re.search(r"\bORD-\d{4}-\d+\b", stem, re.I)
    if full:
        return full.group().upper() == order_number
    suffix = order_number.rsplit("-", 1)[-1].zfill(5)
    first = re.match(r"([0-9]{5,})(?![0-9])", stem)
    if first and len(first.group()) == len(suffix):
        return first.group() == suffix
    return bool(re.search(rf"(?<![0-9]){suffix}$", stem))


def find(files, folders, order_number):
    parents = " or ".join(f"'{folder}' in parents" for folder in folders)
    token = None
    seen = set()
    while True:
        page = files.list(
            q=f"({parents}) and trashed=false and mimeType contains 'audio/'",
            fields="nextPageToken,files(id,name,mimeType,parents,size)", pageSize=1000,
            pageToken=token, orderBy="modifiedTime desc",
        ).execute()
        for item in page.get("files", []):
            if item["id"] not in seen and matches(item, folders, order_number):
                seen.add(item["id"])
                yield item
        token = page.get("nextPageToken")
        if not token:
            break


def browser_audio(data):
    """Decode telephone G.711 WAVs for browsers that only support PCM WAV."""
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return data
    offset = 12
    fmt = None
    while offset + 8 <= len(data):
        tag, length = struct.unpack_from("<4sI", data, offset)
        offset += 8
        if offset + length > len(data):
            break
        if tag == b"fmt " and length >= 16:
            fmt = struct.unpack_from("<HHI8x", data, offset)
        if tag == b"data" and fmt:
            codec, channels, rate = fmt
            if codec not in (6, 7) or channels not in (1, 2) or not 0 < rate <= 192000:
                break
            import audioop
            decode = audioop.ulaw2lin if codec == 7 else audioop.alaw2lin
            output = io.BytesIO()
            with wave.open(output, "wb") as wav:
                wav.setparams((channels, 2, rate, 0, "NONE", "not compressed"))
                wav.writeframes(decode(data[offset:offset + length], 2))
            return output.getvalue()
        offset += length + length % 2
    return data


def audio_response(files, item, request, *, download):
    size = int(item["size"])
    if not download and request.args.get("preview") == "1" and 0 < size <= PREVIEW_LIMIT:
        data = files.get_media(fileId=item["id"]).execute()
        if len(data) != size:
            raise ValueError("Incomplete recording")
        mime = item["mimeType"]
        if mime in {"audio/wav", "audio/x-wav", "audio/wave"}:
            data = browser_audio(data)
            mime = "audio/wav"
        return Response(data, mimetype=mime, headers={
            "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
        })
    start, stop = 0, size
    partial = "Range" in request.headers
    if partial:
        requested = request.range.range_for_length(size) if request.range else None
        if not requested:
            return Response(status=416, headers={"Content-Range": f"bytes */{size}"})
        start, stop = requested

    def chunks():
        for offset in range(start, stop, 2 * 1024 * 1024):
            end = min(stop, offset + 2 * 1024 * 1024)
            media = files.get_media(fileId=item["id"])
            media.headers["Range"] = f"bytes={offset}-{end - 1}"
            yield media.execute()

    response = Response(chunks(), status=206 if partial else 200, mimetype=item["mimeType"])
    response.content_length = stop - start
    response.headers["Accept-Ranges"] = "bytes"
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    if partial:
        response.headers["Content-Range"] = f"bytes {start}-{stop - 1}/{size}"
    if download:
        name = item["name"].replace("/", "_").replace("\\", "_")
        response.headers["Content-Disposition"] = "attachment; filename*=UTF-8''" + quote(name, safe="")
    return response
