"""Exercise the configured AI client against the private backend listener."""

from __future__ import annotations

import asyncio
from uuid import uuid4

import httpx

from app.integration_config import RuntimeIntegrationSettings


async def verify() -> None:
    integration = RuntimeIntegrationSettings.from_env()
    if integration is None:
        raise SystemExit("AI runtime integration is not configured")

    client = integration.build_backend_client()
    try:
        token = integration.backend.service_tokens["authorization:lease"]
        response = await client._client.get(
            "/_private/transport-check",
            headers={"Authorization": f"Bearer {token}"},
        )
        if response.status_code != 200 or response.json() != {
            "authenticated_transport": "mutual_tls"
        }:
            raise SystemExit("valid AI mTLS identity was not accepted")

        missing_lease = await client._client.post(
            "/internal/v1/platform/authorization/leases/resolve",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "request_id": str(uuid4()),
                "delegation_jti": str(uuid4()),
                "subject": str(uuid4()),
                "conversation_id": str(uuid4()),
            },
        )
        if missing_lease.status_code != 403:
            raise SystemExit("private lease handler did not fail closed")

        denied = await client._client.get(
            "/_private/transport-check",
            headers={"Authorization": "Bearer invalid-service-credential"},
        )
        if denied.status_code != 403:
            raise SystemExit("invalid service credential was not denied")
    finally:
        await client.aclose()

    for cert in (
        None,
        (
            "/run/sakhi-mtls/invalid-client.crt",
            "/run/sakhi-mtls/invalid-client.key",
        ),
    ):
        async with httpx.AsyncClient(
            base_url=integration.backend.base_url,
            verify=integration.backend.ca_bundle,
            cert=cert,
            timeout=httpx.Timeout(integration.backend.timeout_seconds),
            follow_redirects=False,
            trust_env=False,
        ) as untrusted_client:
            try:
                await untrusted_client.get("/_private/transport-check")
            except httpx.HTTPError:
                continue
            raise SystemExit("missing or untrusted client certificate was accepted")

    async with httpx.AsyncClient(
        base_url="http://backend-private:8443",
        timeout=httpx.Timeout(integration.backend.timeout_seconds),
        follow_redirects=False,
        trust_env=False,
    ) as plaintext_client:
        try:
            await plaintext_client.get(
                "/_private/transport-check",
                headers={
                    "Authorization": (
                        "Bearer "
                        + integration.backend.service_tokens["authorization:lease"]
                    ),
                    "X-Forwarded-Proto": "https",
                    "X-Client-Certificate-Verified": "true",
                },
            )
        except httpx.HTTPError:
            pass
        else:
            raise SystemExit("caller-supplied TLS headers bypassed the TLS listener")

    print("valid client certificate: accepted")
    print("lease resolve handler: reached; nonexistent synthetic lease denied")
    print("invalid service credential: denied with HTTP 403")
    print("missing client certificate: TLS handshake rejected")
    print("untrusted client certificate: TLS handshake rejected")
    print("plaintext with forged TLS headers: rejected")


if __name__ == "__main__":
    asyncio.run(verify())
