"""Fail closed with fixed diagnostics; never emit substituted Caddy errors."""

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

CADDY_BINARY = "/usr/local/bin/caddy"


def input_error(env, *, tester_auth=True):
    port = env.get("PORT", "")
    if not re.fullmatch(r"[0-9]{1,5}", port) or not 1 <= int(port) <= 65535:
        return "port_invalid"
    if int(port) in {3000, 8000}:
        return "port_conflicts_with_local_listener"
    if not tester_auth:
        return None
    if not re.fullmatch(r"[A-Za-z0-9_.@-]{1,64}", env.get("DEMO_BASIC_USER", "")):
        return "tester_username_invalid"
    hashed = env.get("DEMO_BASIC_HASH", "")
    if not re.fullmatch(
        r"\$2[aby]\$(?:0[4-9]|[12][0-9]|3[01])\$[./A-Za-z0-9]{53}", hashed
    ):
        return "tester_bcrypt_format_invalid"
    return None


def caddy_error(output):
    text = output.lower()
    if "permission denied" in text or "read-only file system" in text:
        return "filesystem_permission_denied"
    if "unrecognized directive" in text or "module not registered" in text:
        return "unsupported_config_directive_or_module"
    if "invalid port" in text or "invalid address" in text:
        return "listen_address_invalid"
    if "basic_auth" in text or "bcrypt" in text:
        return "tester_auth_configuration_invalid"
    if "parsing" in text or "adapting config" in text:
        return "caddyfile_syntax_invalid"
    return "caddy_validation_failed"


def validate(env, config=Path("/app/Caddyfile")):
    error = input_error(env, tester_auth=config != Path("/app/Caddyfile.public"))
    if error:
        return error
    try:
        config.read_bytes()
    except OSError:
        return "caddyfile_unreadable"
    for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME"):
        directory = env.get(name)
        if not directory:
            return "state_directory_unconfigured"
        try:
            Path(directory).mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryFile(dir=directory):
                pass
        except OSError:
            return "state_directory_unwritable"
    try:
        version = subprocess.run(
            [CADDY_BINARY, "version"],
            env=env,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=30,
            check=False,
        )
        if version.returncode:
            return "caddy_binary_start_failed"
        matched = re.match(r"v[0-9]+\.[0-9]+\.[0-9]+", version.stdout)
        print(
            f"startup component=proxy caddy_version={matched.group() if matched else 'unreported'} "
            f"uid={getattr(os, 'getuid', lambda: 'unreported')()}",
            file=sys.stderr,
        )
        result = subprocess.run(
            [
                CADDY_BINARY,
                "validate",
                "--config",
                str(config),
                "--adapter",
                "caddyfile",
            ],
            env=env,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=90,
            check=False,
        )
    except FileNotFoundError:
        return "caddy_binary_missing"
    except PermissionError:
        return "caddy_binary_not_executable"
    except subprocess.TimeoutExpired:
        return "caddy_validation_timeout"
    except OSError:
        return "caddy_execution_failed"
    if result.returncode:
        print(
            f"startup component=proxy phase=caddy_validate exit_code={result.returncode}",
            file=sys.stderr,
        )
        if result.returncode < 0:
            return "caddy_validation_terminated_by_signal"
        return caddy_error(result.stdout + result.stderr)
    return None


def main():
    config = Path(sys.argv[1]) if len(sys.argv) == 2 else Path("/app/Caddyfile")
    error = validate(dict(os.environ), config)
    print(
        f"startup component=proxy status={error or 'configuration_valid'}",
        file=sys.stderr,
    )
    return 1 if error else 0


if __name__ == "__main__":
    sys.exit(main())
