"""Synthetic-only private HTTPS listener with transport-derived mTLS metadata."""

import os
import ssl

import uvicorn
from uvicorn.protocols.http.h11_impl import H11Protocol

from app.config import get_settings
from app.internal_ai import app


class VerifiedClientProtocol(H11Protocol):
    """Set the private flag only after TLS verifies a client certificate."""

    def connection_made(self, transport):
        super().connection_made(transport)
        tls = transport.get_extra_info("ssl_object")
        if (
            tls is None
            or tls.context.verify_mode != ssl.CERT_REQUIRED
            or not tls.getpeercert(binary_form=True)
        ):
            transport.close()
            return
        downstream = self.app

        async def verified(scope, receive, send):
            scope["sakhi.mtls_verified"] = True
            await downstream(scope, receive, send)

        self.app = verified


def main() -> None:
    settings = get_settings()
    if not settings.synthetic_ai_enabled:
        raise RuntimeError("private integration requires synthetic test mode")
    cert = os.environ.get("SAKHI_PRIVATE_SERVER_CERT", "")
    key = os.environ.get("SAKHI_PRIVATE_SERVER_KEY", "")
    ca = os.environ.get("SAKHI_PRIVATE_CLIENT_CA", "")
    if not all((cert, key, ca)):
        raise RuntimeError("private integration TLS configuration is incomplete")
    host = os.environ.get("SAKHI_PRIVATE_BIND_HOST", "127.0.0.1")
    if host not in {"127.0.0.1", "0.0.0.0"}:
        raise RuntimeError("invalid private listener address")
    port = int(os.environ.get("SAKHI_PRIVATE_BIND_PORT", "8443"))
    if not 1 <= port <= 65535:
        raise RuntimeError("invalid private listener port")
    uvicorn.run(
        app,
        host=host,
        port=port,
        http=VerifiedClientProtocol,
        ssl_certfile=cert,
        ssl_keyfile=key,
        ssl_ca_certs=ca,
        ssl_cert_reqs=ssl.CERT_REQUIRED,
        proxy_headers=False,
        access_log=False,
        server_header=False,
    )


if __name__ == "__main__":
    main()
