from app.private_server import trusted_transport_scope


def test_trusts_only_server_owned_https_scheme_and_overwrites_forged_marker():
    https_scope = trusted_transport_scope(
        {
            "type": "http",
            "scheme": "https",
            "headers": [(b"x-forwarded-proto", b"http")],
            "sakhi.mtls_verified": False,
        }
    )
    http_scope = trusted_transport_scope(
        {
            "type": "http",
            "scheme": "http",
            "headers": [
                (b"x-forwarded-proto", b"https"),
                (b"x-client-certificate-verified", b"true"),
            ],
            "sakhi.mtls_verified": True,
        }
    )

    assert https_scope["sakhi.mtls_verified"] is True
    assert http_scope["sakhi.mtls_verified"] is False
