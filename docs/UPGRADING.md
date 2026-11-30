# Upgrading and verifying your installation

This project is installed from its repository; it is **not published on PyPI**. Never run
`pip install d2l-cli`: that name belongs to a different, unrelated project that also installs a
`d2l` command. The commands below are for Windows PowerShell; in cmd.exe use `findstr` where
PowerShell uses `Select-String`.

Everything here was observed on Windows with `uv` 0.11.32 using throw-away environments and a
temporary tool directory, never a real profile or credential.

## Which install do you have?

| You installed | Go to |
|---|---|
| A clone of the repository with `uv sync` (the documented way) | [Source checkout](#source-checkout-recommended) |
| A built wheel with `uv tool install <file>` | [uv tool](#uv-tool-from-a-local-wheel-or-path) |
| A built wheel in your own virtual environment | [Plain virtual environment](#plain-virtual-environment) |

## What changed in the rename

The Python **distribution** is now `d2l-student-cli` (it was `d2l-cli`). Nothing else changed: the
import package is still `d2l_cli`, the commands are still `d2l` and `d2l-student`, the version is
still `0.1.0`, and the stored login and configuration are untouched (the Windows Credential Manager
entry is still `d2l-student-cli`, and `D2L_CLI_BASE_URL` still works). `d2l --version` still prints
the product name `d2l-cli` followed by the version.

## Source checkout (recommended)

```powershell
git pull
uv sync --locked
```

Observed: `uv` replaces the old entry in the same `.venv`, and nothing needs deleting:

```text
 - d2l-cli==0.1.0 (from file:///.../d2l-student-cli)
 + d2l-student-cli==0.1.0 (from file:///.../d2l-student-cli)
```

Only one `d2l.exe` and one `d2l-student.exe` exist afterwards, and no old metadata is left behind.
You do not need to recreate the virtual environment. If anything looks wrong, delete the `.venv`
folder inside the clone and run `uv sync --locked` again.

## uv tool (from a local wheel or path)

The old and new distributions both provide `d2l` and `d2l-student`, so installing the new one while
the old one is installed stops with a clear message and changes nothing:

```text
error: Executables already exist: d2l-student.exe, d2l.exe (use `--force` to overwrite)
```

Remove the old tool first, then install the new one:

```powershell
uv tool uninstall d2l-cli
uv tool install <path-to-the-new-wheel-or-project>
```

Avoid `--force`: it works, but leaves **both** tools listed, with the old name still registered.

## Plain virtual environment

Do not install the new wheel on top of the old one. Observed: both distributions stay installed and
share the same `d2l_cli` files and launchers, and uninstalling the old name afterwards **deletes the
shared files**, so `d2l.exe` disappears and `import d2l_cli` fails with `ModuleNotFoundError`.

Either create a fresh environment, or uninstall the old name before installing the new wheel:

```powershell
uv pip uninstall d2l-cli
uv pip install <path-to-the-new-wheel>
```

If you already hit that damage, `uv pip install --reinstall <path-to-the-new-wheel>` repairs it
(verified).

## Verify what is installed

```powershell
uv run d2l --version
uv run d2l-student --version
uv pip list | Select-String d2l
```

Both commands should print `d2l-cli 0.1.0` (the product name and the version, never `unknown`), and
the list should show exactly one entry, `d2l-student-cli`. If it also shows `d2l-cli`, an old
install is still present: remove it as described above. To see which executable is running:

```powershell
Get-Command d2l -All | Select-Object Source
```

## After a Playwright update

The login browser is a separate download that is tied to the Playwright version. When `uv sync`
changes the Playwright version (for example 1.63 to 1.64), the matching browser build changes too, so
run this once afterwards:

```powershell
uv run playwright install chromium
```

Until you do, `d2l auth login` cannot start its browser, so no login is attempted. (Builds that
include the browser-launch fix print a short fixed message naming this command; earlier builds
print Playwright's own error, which can contain a local folder path, so do not paste it into an
issue.) Commands that do not log in (setup, diagnostics, snapshot comparison, content search and the
others that read an existing session) are unaffected, and offline commands never import or start
Playwright.
