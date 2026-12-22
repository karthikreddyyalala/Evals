"""Bounded HTTP response framing checks for trusted provider endpoints."""
from http.client import HTTPException


def read_body(response, max_bytes):
    """Reject ambiguous framing, oversized bodies, and premature EOF."""
    if response.status != 200:
        raise ValueError("unexpected provider HTTP status")
    lengths = response.headers.get_all("Content-Length") or []
    transfers = response.headers.get_all("Transfer-Encoding") or []
    if lengths:
        if (len(lengths) != 1 or transfers or not lengths[0].isascii()
                or not lengths[0].isdigit() or len(lengths[0]) > 12):
            raise ValueError("invalid provider response framing")
        length = int(lengths[0])
        if length > max_bytes:
            raise ValueError("provider response too large")
    else:
        length = None
        # The standard library supports chunked encoding, not other transfer
        # codings. Unknown or ambiguous codings must not be treated as identity.
        if transfers and [v.strip().lower() for v in transfers] != ["chunked"]:
            raise ValueError("invalid provider response framing")
    try:
        raw = response.read(max_bytes + 1)
    except HTTPException:
        raise ValueError("incomplete provider response") from None
    if len(raw) > max_bytes:
        raise ValueError("provider response too large")
    if length is not None and len(raw) != length:
        raise ValueError("incomplete provider response")
    return raw
