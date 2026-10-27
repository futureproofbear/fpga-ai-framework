# Windows lab-host gotchas (vendor-agnostic)

Host-side traps that hit any FPGA/embedded project whose bench PC runs Windows, regardless of the
FPGA vendor. They cost time because the failure surfaces far from the cause: in Git, at commit
time, not in the tool that wrote the file.

## Never name a file after a Windows reserved device name, even with an extension

Windows reserves `CON`, `PRN`, `AUX`, `NUL`, `COM1`–`COM9` and `LPT1`–`LPT9` as device names, and
the reservation has historically applied with any extension too (`COM6.log` meant the serial port
`COM6`). The obvious name for a serial capture — the port it came from — is exactly one of these.

**The trap is that not every tool agrees.** On a current Windows 11 host, Python created and read
back `COM6.log` as an ordinary file, `ls` listed it, and nothing complained — but Git for Windows
refuses to index it:

```
error: open("COM6.log"): No such file or directory
error: unable to index file 'COM6.log'
fatal: adding files failed
```

So the capture tooling works, the logs look fine on disk, and the problem only appears when the
board-session evidence is committed. `nul.txt` fails the same way. Even if one host's tools all
accepted such a name, a repo containing it cannot be checked out cleanly on a Windows machine that
still treats the name as a device.

Verified 2026-10-11 by reproduction in a scratch repo: Windows 11 build 26200, Git for Windows
2.55.0.windows.5, `py -c "open('COM6.log','w')"` then `git add -A` (output above); renaming to
`uart_COM6.log` let the same `git add` stage it.

**Rule:** prefix or suffix port-derived names so the stem is never a bare device name —
`uart_COM6.log`, `COM6_capture.log` — in every script that writes captures, not by renaming
afterwards. If a file with a reserved name already exists, rename it before `git add` rather than
trying to make Git accept it.
