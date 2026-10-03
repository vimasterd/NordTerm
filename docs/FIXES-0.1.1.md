# SSH fixes in 0.1.1

## Causes

The AppImage supplied Ubuntu 22.04's OpenSSH 8.9, while its SSH process read Fedora/Bazzite's system SSH configuration and crypto policy. The system policy uses algorithms and options supported by its own OpenSSH 10.2 but not that bundled client. A regression against a disposable localhost sshd reproduced the exact `mlkem768x25519-sha256` and `RequiredRSASize` failures in 0.1.0.

The new-session dialog defaulted to `local` and silently accepted a remote host. The affected second saved profile had this combination, which launched a local shell inside the tab. No external terminal launcher was involved.

## Changes

- Select the system SSH/SFTP executable and give VTE children a complete clean environment with `VTE_SPAWN_NO_PARENT_ENVV`. Remove AppImage Python/GTK/linker paths and AppRun environment-tracking variables. Preserve SSH agent and display access.
- Removing only APPDIR/LD variables is insufficient: AppRun 2.0's execve hook can crash when retained APPRUN tracking records reference removed variables. Regression tests also cover removal of those records.
- Do not disable crypto policy, host-key verification, or weaken key exchange settings. The system OpenSSH client is now a host prerequisite for AppImage SSH/SFTP.
- Keep authentication prompts in the controlling PTY (`SSH_ASKPASS_REQUIRE=never`).
- Interpret legacy `local` profiles with a non-empty host as SSH on load. Preserve the original JSON until a normal save. Explicit local profiles without a host remain local.
- Default new profiles to SSH; reject Local plus a remote host. Show the protocol in tab titles.
- Decode wait status: exit 255 is displayed as 255 instead of 65280.
- Isolate package self-tests from the user's running application instance; test both PTY execution and the system SSH configuration parser.

## Validation

- 12 unit tests passed, including legacy profile conversion, clean child environments and wait-status decoding.
- GUI smoke passed, including interactive input and rejection of Local profiles containing a remote host.
- The original AppImage reproduced the reported SSH crypto-policy failure.
- The fixed extracted AppImage authenticated to an isolated localhost sshd, executed a command with a remote PTY inside its VTE tab, and reported the expected exit code 7. It used a temporary known_hosts file with strict host-key verification enabled.
- Final package results and hashes are recorded in VALIDATION.md.

The user's actual router and VPS were not contacted by these tests. Close the old application instance before launching 0.1.1.
