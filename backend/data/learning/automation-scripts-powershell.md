title: Writing automation scripts in PowerShell
topics: automation, scripting, powershell, windows, scripts, parameters, error handling
level: beginner

## When PowerShell fits
PowerShell is built into Windows and works with objects rather than plain text, which makes it a good fit for automating Windows administration, files, services and REST APIs (`Invoke-RestMethod`).

## Parameters
Start a script with a `param()` block so inputs are named and typed, for example `param([Parameter(Mandatory)][string]$Path, [switch]$WhatIf)`. Mandatory parameters prompt when missing, and `Get-Help` can show comment-based help written at the top of the script.

## Errors that stop the script
Many cmdlet errors do not stop a script by default. Set `$ErrorActionPreference = "Stop"` at the top, or add `-ErrorAction Stop` to a command, and wrap risky steps in `try { } catch { }` so failures are handled on purpose. Check `$LASTEXITCODE` after running an external program.

## Pipelines and objects
Commands pass objects down the pipeline: `Get-ChildItem *.log | Where-Object Length -gt 1MB | Select-Object Name, Length`. Filter early in the pipeline so later steps handle less data.

## Safe changes
Use `-WhatIf` on commands that support it to preview changes, and `-Confirm` for destructive ones. Write scripts so a second run changes nothing that is already correct.

## Secrets
Do not store passwords in the script. Use environment variables, the SecretManagement module, or a credential prompt (`Get-Credential`) for interactive use.
