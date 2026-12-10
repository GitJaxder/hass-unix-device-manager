"""Pending-reboot detection and the reboot command."""
from __future__ import annotations

from dataclasses import dataclass, field

# Read-only checks, combined in Python. Each prints one tagged line:
#   flag <file>            a distro "reboot required" marker exists
#   pkg <name>             a package that asked for it (Debian/Ubuntu marker
#                          file, or the list needs-restarting prints)
#   needs_restarting <rc>  dnf/yum needs-restarting -r: 1 = reboot, 0 = none
#   kernel <run> <newest>  running kernel vs newest installed of the same flavor
#   kernel_missing <run>   the running kernel's modules were removed (Arch, Alpine)
REBOOT_CMD = r"""
for f in /run/reboot-required /var/run/reboot-required /run/reboot-needed; do
  if [ -e "$f" ]; then
    echo "flag $f"
    [ -r "$f.pkgs" ] && sed 's/^/pkg /' "$f.pkgs"
    break
  fi
done
nr=
if command -v needs-restarting >/dev/null 2>&1; then
  nr="needs-restarting -r"
elif command -v dnf >/dev/null 2>&1 && dnf needs-restarting --help >/dev/null 2>&1; then
  nr="dnf -C -q needs-restarting -r"
fi
if [ -n "$nr" ]; then
  # Lists the updated packages as "  * name" lines when a reboot is needed.
  out=$($nr 2>/dev/null); rc=$?
  [ "$rc" = 1 ] && printf '%s\n' "$out" | sed -n 's/^[[:space:]]*\*[[:space:]]*/pkg /p'
  echo "needs_restarting $rc"
fi
run=$(uname -r)
flavor=$(printf '%s' "$run" | sed 's/^[0-9.-]*//')
for d in /lib/modules /usr/lib/modules; do
  [ -d "$d" ] || continue
  [ -n "$(ls -A "$d" 2>/dev/null)" ] || continue
  if [ ! -d "$d/$run" ]; then echo "kernel_missing $run"; break; fi
  newest=$(for m in $(ls -1 "$d"); do
    case "$m" in *"$flavor")
      case "${m%"$flavor"}" in *[!0-9.-]*) ;; *) echo "$m";; esac;;
    esac
  done | sort -V 2>/dev/null | tail -n 1)
  echo "kernel $run $newest"
  break
done
true
"""

# Checks sudo first so a missing NOPASSWD rule is reported, then reboots in
# the background after a second so the SSH command can return cleanly.
REBOOT_NOW_CMD = (
    "{sudo}true || exit 1; "
    "if command -v shutdown >/dev/null 2>&1; then c='shutdown -r now'; else c=reboot; fi; "
    'nohup sh -c "sleep 1; {sudo}$c" >/dev/null 2>&1 </dev/null &'
)

MAX_LISTED = 50


@dataclass
class RebootStatus:
    """Whether the host needs a reboot. None means it couldn't be told."""

    required: bool | None = None
    reasons: list[str] = field(default_factory=list)
    packages: list[str] = field(default_factory=list)
    running_kernel: str | None = None
    newest_kernel: str | None = None


def parse_reboot(out: str) -> RebootStatus:
    status = RebootStatus()
    kernel_update: str | None = None

    def vote(required: bool, reason: str | None = None) -> None:
        status.required = bool(status.required) or required
        if required and reason:
            status.reasons.append(reason)

    for line in out.splitlines():
        tag, _, rest = line.strip().partition(" ")
        rest = rest.strip()
        if tag == "flag":
            vote(True, f"{rest} exists")
        elif tag == "pkg" and rest and rest not in status.packages:
            status.packages.append(rest)
        elif tag == "needs_restarting":
            # Other exit codes are errors (no cache, plugin missing): ignore.
            if rest == "1":
                vote(True, "needs-restarting reports core libraries were updated")
            elif rest == "0":
                vote(False)
        elif tag == "kernel_missing" and rest:
            status.running_kernel = rest
            vote(True, f"running kernel {rest} is no longer installed")
        elif tag == "kernel":
            run, _, newest = rest.partition(" ")
            newest = newest.strip()
            if not run or not newest:
                continue  # no `sort -V`, or no kernel of this flavor listed
            status.running_kernel, status.newest_kernel = run, newest
            if newest != run:
                vote(True, f"kernel {newest} is installed but {run} is running")
                kernel_update = f"kernel {newest}"
            else:
                vote(False)
    # Only the kernel check fired: name the kernel as the update to reboot for.
    if kernel_update and not status.packages:
        status.packages.append(kernel_update)
    status.packages = status.packages[:MAX_LISTED]
    return status
