# 🪟 Windows Local Hardware Testing (`G5` / `G6`)

Repeatable procedure for running physical-hardware Windows release gates (`G5` frozen binary, `G6` live `hid` suite, `G7` download) from Linux over SSH against a Windows `8.1+` x64 test host (`docs/RELEASE_PLAN.md` §3a `D4`).

---

## 1. 🔑 SSH Setup (`~/.ssh/config`)

Keep machine-specific hostnames and usernames in `~/.ssh/config` (never in tracked docs):

```sshconfig
Host fiedle400-win
  HostName <windows-host-ip-or-name>
  User <windows-user>
  IdentityFile ~/.ssh/fiedle400_win_ed25519
  IdentitiesOnly yes
```

Quick connectivity check:

```bash
ssh -o BatchMode=yes fiedle400-win "echo OK && ver && py -3.11 --version && git --version"
```

---

## 2. 🧭 Windows Shell & Environment Quirks

- **Default SSH shell is `cmd.exe`** (not PowerShell or bash):
  - Chain commands with `&` or `&&` (not `;`).
  - Use `cd /d %USERPROFILE%\fiedle400-repo` when switching directories.
  - Set environment variables with `set VAR=1 && ...` (not `VAR=1 ...`).
  - Invoke PowerShell explicitly via `powershell -Command "..."`.
- **Older Windows TLS 1.2 quirk:** On Windows 8.1 / older .NET, `Invoke-WebRequest` fails with an SSL/TLS error unless TLS 1.2 is forced first:
  ```powershell
  [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
  ```
- **Repository & `.venv`:**
  - Git clone lives at `%USERPROFILE%\fiedle400-repo` (leave any older scratch/capture folders such as `%USERPROFILE%\po400` or `%USERPROFILE%\fiedle400` untouched).
  - Always use **64-bit Python `3.11+`** (`py -3.11`, not legacy 32-bit interpreters).
  - Bootstrap or refresh `.venv` if needed:
    ```cmd
    cd /d %USERPROFILE%\fiedle400-repo
    py -3.11 -m venv --clear .venv
    .venv\Scripts\python -m pip install -e ".[dev]"
    ```

---

## 3. ✅ Running Release Gates over SSH

### Sync to Exact Release Commit & Run Unit Tests (`G1`)

```bash
ssh fiedle400-win "cd /d %USERPROFILE%\fiedle400-repo && git fetch origin && git checkout master && git pull --ff-only && py -3.11 -m unittest discover -s tests -t ."
```

### Build & Verify Frozen Binary (`G5`, PO-400 connected & awake)

```bash
ssh fiedle400-win "cd /d %USERPROFILE%\fiedle400-repo && .venv\Scripts\python -m PyInstaller --clean -y fiedle400.spec && dist\fiedle400.exe --version && dist\fiedle400.exe info && dist\fiedle400.exe sessions"
```

### Live Hardware Suite (`G6`, `hid` backend, PO-400 connected & awake)

```bash
ssh fiedle400-win "cd /d %USERPROFILE%\fiedle400-repo && set FIEDLE400_LIVE=1 && .venv\Scripts\python -m unittest tests.test_device_live -v"
```

### Read-Only Quick Check (`selftest`)

```bash
ssh fiedle400-win "cd /d %USERPROFILE%\fiedle400-repo && dist\fiedle400.exe selftest"
```
