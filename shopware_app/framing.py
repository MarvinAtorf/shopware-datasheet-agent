"""Framing headers for iframe responses. No cookies."""

from starlette.responses import Response


def apply_iframe_headers(response: Response, shop_url: str | None) -> Response:
    """Set Referrer-Policy and frame-ancestors. shop_url is the registered shop."""
    response.headers["Referrer-Policy"] = "no-referrer"
    if shop_url:
        response.headers["Content-Security-Policy"] = f"frame-ancestors {shop_url}"
    else:
        response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
    return response
