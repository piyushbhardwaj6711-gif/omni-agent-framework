"""Bounded inbound media. Never forward provider credentials to an arbitrary host."""
import base64
import logging
from urllib.parse import urlsplit
import httpx
from . import bridge
from .client import GRAPH_API_BASE,whatsapp_client

LIMIT=5*1024*1024


def checked(mime, raw):
    mime=mime.split(";")[0].lower()
    if not 0<len(raw)<=LIMIT:
        raise ValueError("Unsupported size")
    if mime=="audio/ogg":
        last=raw.rfind(b"OggS")
        if (not raw.startswith(b"OggS") or b"OpusHead" not in raw[:512] or last<0 or
                not 0<int.from_bytes(raw[last+6:last+14],"little")<=60*48000):
            raise ValueError("Cannot verify voice duration")
    elif not ((mime=="image/jpeg" and raw.startswith(b"\xff\xd8\xff")) or
              (mime=="image/png" and raw.startswith(b"\x89PNG\r\n\x1a\n"))):
        raise ValueError("Unsupported type")
    return {"mimeType":mime,"data":base64.b64encode(raw).decode()}


def download(conn,metadata):
    key=whatsapp_client._safe_graph_id(metadata["id"])
    headers={"Authorization":"Bearer "+bridge._token(conn)}
    info=whatsapp_client._execute_with_retry(f"{GRAPH_API_BASE}/{key}?phone_number_id={whatsapp_client._safe_graph_id(conn.phone_number_id)}",
                                             headers=headers)
    parsed=urlsplit(info["url"])
    if (parsed.scheme!="https" or parsed.hostname not in {"lookaside.fbsbx.com","lookaside.facebook.com"}
            or parsed.port not in (None,443) or parsed.username or int(info.get("file_size",0))>LIMIT):
        raise ValueError("Unexpected media URL or size")
    data=bytearray()
    with httpx.stream("GET",info["url"],headers=headers,timeout=6,follow_redirects=False) as response:
        response.raise_for_status()
        for piece in response.iter_bytes(65536):
            data.extend(piece)
            if len(data)>LIMIT:
                raise ValueError("Oversize")
    return checked(info["mime_type"],data)


def load(conn,rows):
    output=[]
    try:
        for row in rows:
            if row.message_type not in ("audio","image"):
                continue
            if len(output)>=2:
                raise ValueError("Too many attachments")
            extra=row.extra_data
            if bridge.is_bridge_connection(conn):
                inline=extra["inline"]
                output.append(checked(inline["mimeType"],base64.b64decode(inline["data"],validate=True)))
            else:
                output.append(download(conn,extra[row.message_type]))
    except Exception as exc:
        logging.getLogger(__name__).warning("Media handoff cause=%s",type(exc).__name__)
        return "unavailable"
    return output
