from fastapi import Request
from starlette.requests import ClientDisconnect

CHAT_BODY_LIMIT_BYTES = 32 * 1024


class InvalidChatBody(ValueError):
    pass


async def read_bounded_body(
    request: Request, *, max_bytes: int = CHAT_BODY_LIMIT_BYTES
) -> bytes:
    if max_bytes < 1:
        raise ValueError("Request body limit must be positive.")

    lengths = request.headers.getlist("content-length")
    declared_size = None
    if lengths:
        value = lengths[0]
        if (
            len(lengths) != 1
            or "transfer-encoding" in request.headers
            or not value.isascii()
            or not value.isdecimal()
        ):
            raise InvalidChatBody
        digits = value.lstrip("0") or "0"
        if len(digits) > len(str(max_bytes)):
            raise InvalidChatBody
        declared_size = int(digits)
        if declared_size > max_bytes:
            raise InvalidChatBody

    body = bytearray()
    try:
        async for chunk in request.stream():
            next_size = len(body) + len(chunk)
            if next_size > max_bytes or (
                declared_size is not None and next_size > declared_size
            ):
                raise InvalidChatBody
            body.extend(chunk)
    except ClientDisconnect:
        raise InvalidChatBody from None
    if declared_size is not None and len(body) != declared_size:
        raise InvalidChatBody
    return bytes(body)
