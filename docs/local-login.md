# Local Carmen login

`LoginSaved(profile="carmen", submit=true)` fills the OSU username and password
and presses Login once. Use `submit=false` to fill without submitting. It works
in the Chrome opened by QuickControl's `OpenBrowser`, with the normal Windows MCP
control lease. It requires the OSU login page reached from `https://carmen.osu.edu`.
Check the result with `Observe`; complete Duo/MFA yourself.

From the QuickControl directory, save or update the credential locally:

```powershell
uv run python local_login.py save carmen --username YOUR_OSU_USERNAME
```

The password prompt does not echo. The encrypted file is stored under
`%USERPROFILE%\.quickcontrol\credentials\carmen.dpapi`, outside the repository.
Windows DPAPI encrypts it for the current Windows user. Programs running as that
user can decrypt it; this is storage encryption, not isolation from those programs.
The credential is sent to the OSU form when logging in. It is never returned by
the tool or saved as a routine. Browser password-field observations are redacted.

The helper pins the HTTPS origin `webauth.service.ohio-state.edu`, checks the form
destination, masked password field, and unique login controls, then fills and
optionally submits in one browser task. It does not retry an uncertain submission.
Only the `carmen` profile is currently supported.

Existing MCP connections need to reconnect to discover the new tool. The local
fallback client can load it immediately:

```powershell
uv run --with mcp python "$env:USERPROFILE\.codex\tools\windows-mcp-client.py" LoginSaved
```

Remove the saved credential:

```powershell
uv run python local_login.py delete carmen
```
