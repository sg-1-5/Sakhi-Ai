"""Environment configuration for the private backend integration boundary."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.backend_integration import (
    BackendAuthorizationRechecker,
    BackendCitationEligibilityChecker,
    BackendLeaseIdResolver,
    BackendOrchestratorFactory,
    BackendServiceClient,
    BackendServiceConfig,
)
from app.delegation import DelegationVerifier
from app.replay import create_postgres_replay_store


def _unique_json(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("Duplicate integration configuration member.")
        result[name] = value
    return result


class RuntimeIntegrationSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    replay_database_url: str = Field(min_length=1, repr=False)
    replay_table: str = "integration.ai_replay_reservations"
    delegation_public_keys: dict[str, bytes]
    backend: BackendServiceConfig

    @classmethod
    def from_env(cls) -> RuntimeIntegrationSettings | None:
        required_names = (
            "SAKHI_AI_REPLAY_DATABASE_URL",
            "SAKHI_BACKEND_SERVICE_URL",
            "SAKHI_BACKEND_SERVICE_TOKENS_JSON",
        )
        key_json = os.getenv("SAKHI_DELEGATION_PUBLIC_KEYS_JSON")
        key_directory = os.getenv("SAKHI_DELEGATION_PUBLIC_KEYS_DIR")
        integration_names = (
            *required_names,
            "SAKHI_DELEGATION_PUBLIC_KEYS_JSON",
            "SAKHI_DELEGATION_PUBLIC_KEYS_DIR",
        )
        if not any(name in os.environ for name in integration_names):
            return None
        missing = [name for name in required_names if not os.getenv(name)]
        if bool(key_json) == bool(key_directory):
            missing.append("one delegation public-key source")
        if missing:
            raise ValueError("Incomplete AI runtime integration configuration.")
        try:
            if key_json:
                raw_keys = json.loads(key_json, object_pairs_hook=_unique_json)
                if not isinstance(raw_keys, dict) or not 1 <= len(raw_keys) <= 4:
                    raise ValueError
                keys = {
                    kid: pem.replace("\\n", "\n").encode("ascii")
                    for kid, pem in raw_keys.items()
                    if isinstance(kid, str) and isinstance(pem, str)
                }
                if len(keys) != len(raw_keys):
                    raise ValueError
            else:
                key_path = Path(key_directory or "")
                if key_path.is_symlink() or not key_path.is_dir():
                    raise ValueError
                files = sorted(key_path.glob("*.pem"))
                if not 1 <= len(files) <= 4:
                    raise ValueError
                keys = {}
                for path in files:
                    if (
                        path.is_symlink()
                        or not path.is_file()
                        or re.fullmatch(r"[A-Za-z0-9_-]{1,64}", path.stem) is None
                    ):
                        raise ValueError
                    if path.stat().st_size > 8192:
                        raise ValueError
                    pem = path.read_bytes()
                    if not pem or len(pem) > 8192:
                        raise ValueError
                    keys[path.stem] = pem
            tokens = json.loads(
                os.environ["SAKHI_BACKEND_SERVICE_TOKENS_JSON"],
                object_pairs_hook=_unique_json,
            )
            if not isinstance(tokens, dict) or any(
                not isinstance(scope, str) or not isinstance(token, str)
                for scope, token in tokens.items()
            ):
                raise ValueError
            backend = BackendServiceConfig(
                base_url=os.environ["SAKHI_BACKEND_SERVICE_URL"],
                service_tokens=tokens,
                timeout_seconds=float(
                    os.getenv("SAKHI_BACKEND_SERVICE_TIMEOUT_SECONDS", "2")
                ),
                ca_bundle=os.getenv("SAKHI_BACKEND_CA_BUNDLE"),
                client_certificate=os.getenv("SAKHI_BACKEND_CLIENT_CERT"),
                client_key=os.getenv("SAKHI_BACKEND_CLIENT_KEY"),
                allow_private_http=os.getenv("SAKHI_BACKEND_ALLOW_PRIVATE_HTTP") == "1",
            )
            return cls(
                replay_database_url=os.environ["SAKHI_AI_REPLAY_DATABASE_URL"],
                replay_table=os.getenv(
                    "SAKHI_AI_REPLAY_TABLE", "integration.ai_replay_reservations"
                ),
                delegation_public_keys=keys,
                backend=backend,
            )
        except (KeyError, OSError, TypeError, ValueError, UnicodeError):
            raise ValueError("Invalid AI runtime integration configuration.") from None

    def build_delegation_verifier(self) -> DelegationVerifier:
        replay_store = create_postgres_replay_store(
            self.replay_database_url, table=self.replay_table
        )
        return DelegationVerifier(self.delegation_public_keys, replay_store)

    def build_backend_client(self) -> BackendServiceClient:
        return BackendServiceClient(self.backend)

    def build_chat_runtime(self, provider):
        """Connect signed chat to fail-closed backend adapters.

        This can be activated only with the mock provider in the synthetic MVP.
        Missing backend lease/context/citation routes return unavailable and
        cannot fall back to stateless inference.
        """
        from app.runtime_adapter import OrchestratedChatRuntime

        client = self.build_backend_client()
        lease_ids = BackendLeaseIdResolver(client)
        runtime = OrchestratedChatRuntime(
            BackendOrchestratorFactory(client, lease_ids, provider),
            BackendAuthorizationRechecker(client, lease_ids),
            citation_validator=BackendCitationEligibilityChecker(client),
        )
        return runtime, client
