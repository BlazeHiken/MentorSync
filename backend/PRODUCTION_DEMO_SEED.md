# Production demo data provisioning

The `seed_production_demo_data` command provisions only the three existing
accounts and roles:

| Username | Role |
| --- | --- |
| `admin` | ADMIN |
| `mentor_priya` | MENTOR |
| `student_aarav` | STUDENT |

Set these process or Render environment variables before invoking the command:

- `DEMO_ADMIN_PASSWORD`
- `DEMO_MENTOR_PRIYA_PASSWORD`
- `DEMO_STUDENT_AARAV_PASSWORD`

The values must match the existing quick-fill credentials in
`frontend/src/pages/Login.jsx`. The backend command validates that all three
variables are present and non-blank before it performs any database reads or
writes. It does not read frontend source at runtime and does not hardcode
passwords. A separate optional `LocalDemoCredentialConsistencyTests` test in
`api/test_seed_production_demo_data.py` compares configured environment values
with the frontend quick-fill entries when run from a full repository checkout.
That local check is skipped if the variables or frontend source are unavailable;
it is not part of production command execution.

To run only this optional local check from the repository root after setting the
three environment variables, use:

```powershell
.\venv\Scripts\python.exe .\backend\manage.py test api.test_seed_production_demo_data.LocalDemoCredentialConsistencyTests
```

This check reports success or a generic mismatch message; it does not display
password values.

The current quick-fill credential is shared, predictable, and public in the
client bundle. The admin account is a Django superuser. These accounts must be
used **only with a disposable demo database containing synthetic data**. Do not
point this command at a database containing real or sensitive production data.
For a publicly accessible demo, restrict access to the frontend and backend or
remove public quick-fill credentials before launch. The command intentionally
preserves the existing UI credentials and does not provide that access control.

## Safeguards and records

The command requires `DEBUG=False` and `--allow-production`. It has no reset or
delete behavior. It fails before writes if a target username, demo email,
Aarav's roll number, or Division B already exists. Existing records are never
adopted or updated. All writes, including profiles created by the `post_save`
signal, are in one atomic transaction. `--dry-run` validates credentials and
collisions and reports planned counts without saving records.
If an operation fails inside `transaction.atomic()`, Django rolls back the
transaction. A nonzero process exit by itself does not guarantee rollback if
the transaction already committed before the later failure.

Provisioned records:

- 3 users and their 3 role profiles.
- Division B mentored by Priya, with Aarav assigned to it.
- 3 Aarav issue examples.
- 1 mentoring session between Aarav and Priya.
- 1 Aarav feedback record and 1 satisfaction survey.

Division A and sample data involving Rahul, Sneha, or Rohan are omitted because
those accounts are not part of the approved three-account set.

## PowerShell from the repository root

Open a disposable PowerShell session. For a local run, enter the Render
PostgreSQL external connection URL at the hidden prompt; from a host inside
Render's network, use the internal connection URL. Verify the target database
in Render before proceeding. This script saves and restores pre-existing process
environment values without displaying them.

```powershell
function Set-ProcessSecretFromPrompt {
    param([Parameter(Mandatory = $true)][string]$Name)

    $secureValue = Read-Host -Prompt $Name -AsSecureString
    $pointer = [Runtime.InteropServices.Marshal]::SecureStringToGlobalAllocUnicode($secureValue)
    try {
        $plainValue = [Runtime.InteropServices.Marshal]::PtrToStringUni($pointer)
        [Environment]::SetEnvironmentVariable($Name, $plainValue, 'Process')
    }
    finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeGlobalAllocUnicode($pointer)
        $secureValue.Dispose()
    }
}

$secretNames = @(
    'DATABASE_URL',
    'DJANGO_SECRET_KEY',
    'DEMO_ADMIN_PASSWORD',
    'DEMO_MENTOR_PRIYA_PASSWORD',
    'DEMO_STUDENT_AARAV_PASSWORD',
    'DEBUG'
)
$previousEnvironment = @{}
foreach ($name in $secretNames) {
    $previousEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}

try {
    Set-ProcessSecretFromPrompt 'DATABASE_URL'
    Set-ProcessSecretFromPrompt 'DJANGO_SECRET_KEY'
    Set-ProcessSecretFromPrompt 'DEMO_ADMIN_PASSWORD'
    Set-ProcessSecretFromPrompt 'DEMO_MENTOR_PRIYA_PASSWORD'
    Set-ProcessSecretFromPrompt 'DEMO_STUDENT_AARAV_PASSWORD'
    $env:DEBUG = 'False'

    .\venv\Scripts\python.exe .\backend\manage.py seed_production_demo_data --allow-production --dry-run
    if ($LASTEXITCODE -ne 0) { throw 'Dry run failed; no seed was applied.' }

    $confirmation = Read-Host 'Review the dry-run result and type APPLY to write the demo data'
    if ($confirmation -ne 'APPLY') { throw 'Provisioning cancelled; no seed was applied.' }

    .\venv\Scripts\python.exe .\backend\manage.py seed_production_demo_data --allow-production
    if ($LASTEXITCODE -ne 0) { throw 'Seed command exited with an error; inspect the result before retrying.' }
}
finally {
    foreach ($name in $secretNames) {
        [Environment]::SetEnvironmentVariable($name, $previousEnvironment[$name], 'Process')
    }
}
```

The prompts hide entered values. They are temporarily converted to process
environment strings so Django can read them, but are not printed. Previous
process values are restored after success, cancellation, or error. Both
management-command invocations run with `DEBUG=False`.

When the backend Render service uses `Root Directory = backend`, the command
does not need sibling frontend files and can run from that service root. Keep the
local consistency test in the full repository checkout; it is not required on
Render.

If preflight reports a collision, stop and inspect it through an approved
administrative process. Do not use `seed_demo_data --reset` as a workaround.
