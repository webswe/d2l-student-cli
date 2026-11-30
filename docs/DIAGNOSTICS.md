# Offline diagnostics contract v1

`d2l diagnostics [--json]` reports local application and configuration facts.
It does not read credential storage, inspect a saved session, make a network
request, or claim provider compatibility. It is safe to use before login.

JSON stdout is one object with exactly these fields:

| Field | Meaning |
| --- | --- |
| `schema_version` | Integer `1`. |
| `application_version` | Installed package version string, or `unknown`. |
| `python_version` | Local interpreter version string. |
| `configuration_valid` | Boolean result of local base-URL validation. |
| `configuration_error_code` | `invalid_base_url` or null. No URL is echoed. |
| `dependencies` | Boolean availability map for certifi, httpx, keyring, playwright, typer. |
| `local_capabilities` | Static CLI feature names, not provider verification. |
| `session_presence` | Always `not_checked` in v1. |
| `provider_verification` | Always `not_performed` in v1. |
| `known_limitations` | Static evidence limitations. |

The command exits 0 after producing local diagnostics even when configuration
is invalid; the `configuration_valid` field carries that result. It does not
offer `auth status` or session-validity claims. A future verified session
indicator would require separate authorization to access authentication
storage and, for provider validity, a permitted live request.

## Extended diagnostics (schema v2, opt-in)

`d2l diagnostics --json --extended` emits `schema_version` `2`: every v1 field
with identical meaning, plus `platform` (`system`, `machine`),
`configuration_source` (`environment` when `D2L_CLI_BASE_URL` is set, even if
invalid; otherwise `default`), `python_supported` (3.11 or newer),
`browser_dependency_present` (the `playwright` import resolves; no browser is
launched and no browser binary is checked) and `command_groups` (static names).
The default `diagnostics` output remains v1. The extended mode is equally
offline: it does not read credential storage, sessions, cookies or tokens, never
echoes the configured URL, and does not claim authentication or provider
compatibility.

## First-run guidance: `d2l setup`

`d2l setup [--base-url <https-origin>]` is offline guidance. It validates the
candidate with the same rules as the HTTP client (https only, no credentials,
path, query, fragment or invalid port), prints PowerShell and cmd.exe commands
for `D2L_CLI_BASE_URL`, and lists next steps. It writes no file, asks for no
password or MFA code, and makes no network request. A rejected value exits 2 and
is not echoed. No configuration file exists by design: persisting a site choice
in a file would need its own permission, overwrite and Windows-portability
review. Configuration precedence is the `D2L_CLI_BASE_URL` environment variable,
then the built-in default.

## Next steps in text output

The text form of `d2l diagnostics` (with or without `--extended`) ends with a "Next steps" list. It is
guidance for a person and is not part of the JSON contract: `--json` output is unchanged and carries no
hint text. The list says how to fix an invalid `D2L_CLI_BASE_URL` (without echoing the rejected value),
which dependency to reinstall, that Python 3.11 or newer and Windows are required, that the Chromium browser
is not checked here (run `uv run playwright install chromium` if login cannot start a browser), and that a
stored or still-valid session and site compatibility are **not verified** by this command. It never prints a
local path, credential or stored value, and it makes no network or credential-store access.
