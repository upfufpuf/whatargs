#!/usr/bin/env python3
"""whatargs - see what a program really receives when you run a command in cmd, PowerShell and bash.

The same line can mean different things in different shells: quotes vanish, a backslash swallows the next
option, a variable gets a trailing space. whatargs runs your line through every shell it finds and shows
the arguments each one passes on. Your program is NOT run: a stand-in that only reports takes its place.

  whatargs.py              then paste the command and press Enter
  whatargs.py FILE         read the command from the first line of FILE
  whatargs.py --json       machine readable output (can be combined with FILE)
  whatargs.py --scripts package.json     warn about npm scripts that break on Windows; runs nothing

Do not pass the command as an argument: your own shell would change it before whatargs sees it.
Exit code: 0 = every shell passes the same thing, 1 = they differ or one fails, 2 = the line was not run.
No dependencies. Python 3.8 or newer.
"""
import base64
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

WINDOWS = os.name == "nt"
ME = os.path.abspath(__file__)
NAME = r"[A-Za-z_]\w*"
PREFIX = re.compile(r"((?:%s=(?:'[^']*'|\"[^\"]*\"|[^\s'\"]*)\s+)+)(?=\S)" % NAME)     # X=1 Y=2 program
SET = re.compile(r"set\s+\"?(%s)=.*" % NAME, re.I | re.S)                              # cmd
EXPORT = re.compile(r"export\s+(%s)=.*" % NAME, re.S)                                  # bash, zsh
PSENV = re.compile(r"\$env:(%s)\s*=\s*(?:'[^']*'|\"[^\"]*\")\s*" % NAME, re.I)          # PowerShell
TIMEOUT = 60


class Refused(Exception):
    pass


def split(line):
    """The line as [(separator before it, text)]. Refuses whatever could start a second real program: each
    shell quotes differently, so these characters are refused even inside quotes."""
    line = line.strip()
    if not line:
        raise Refused("nothing to check")
    if "\n" in line or "\r" in line:
        raise Refused("one line at a time, please")
    bad = sorted(set(re.findall(r"[|<>()`&]", line.replace("&&", ""))))
    if bad:
        raise Refused("the line contains %s, which can start another program or write a file in some shells; "
                      "check the part without it" % " ".join(bad))
    bits = re.split(r"(&&|;)", line)
    parts = [("", bits[0])] + list(zip(bits[1::2], bits[2::2]))
    if len(parts) > 1 and any(t.count('"') % 2 or t.count("'") % 2 for _, t in parts):
        raise Refused("&& or ; inside quotes is not supported")
    if any(not t.strip() for _, t in parts):
        raise Refused("there is an empty command around && or ;")
    return parts


def kind(text):
    """What one part of the line is: set, export, psenv, prefix or program."""
    t = text.strip()
    for name, rx in (("set", SET), ("export", EXPORT), ("psenv", PSENV)):
        if rx.fullmatch(t):
            return name
    if t.lower().startswith("$env:"):
        raise Refused("write $env:NAME = 'value' with quotes; without them PowerShell runs the value as a command")
    return "prefix" if PREFIX.match(t) else "program"


def names(parts):
    """The environment variables the line tries to set."""
    out = []
    for _, text in parts:
        t, k = text.strip(), kind(text)
        if k == "prefix":
            out += re.findall(r"(?:^|\s)(%s)=" % NAME, PREFIX.match(t).group(1))
        elif k != "program":
            out.append({"set": SET, "export": EXPORT, "psenv": PSENV}[k].fullmatch(t).group(1))
    return list(dict.fromkeys(out))


def refusal(shell, parts):
    """Why this shell cannot run the line at all, for forms that would make it start something else."""
    ps = shell in ("powershell", "pwsh")
    for _, text in parts:
        k = kind(text)
        if k == "prefix" and (ps or shell == "cmd"):
            return "NAME=value in front of a program does not work here; %s looks for a program with that name" % shell
        if k == "export" and (ps or shell == "cmd"):
            return "export is not a command here"
        if k == "psenv" and not ps:
            return "$env:NAME = 'value' only works in PowerShell"
    return ""


def rewrite(shell, parts):
    """The line with every program replaced by the stand-in; everything else stays as typed."""
    exe, me = sys.executable, ME
    if shell in ("bash", "zsh"):
        stand = " ".join("'" + p.replace("\\", "/").replace("'", "'\\''") + "'" for p in (exe, me))
    elif shell == "cmd":
        stand = '"%s" "%s"' % (exe, me)
    else:
        stand = "& " + " ".join("'" + p.replace("'", "''") + "'" for p in (exe, me))
    out = ""
    for sep, text in parts:
        k, body = kind(text), text.lstrip()
        lead = text[:len(text) - len(body)]
        if k in ("program", "prefix"):
            pre = PREFIX.match(body).group(1) if k == "prefix" else ""
            word = re.match(r"\"[^\"]*\"|'[^']*'|\S+", body[len(pre):]).group(0)
            body = pre + stand + body[len(pre) + len(word):]
        out += sep + lead + body
    return out


def find():
    """{shell: path} of the shells on this computer."""
    out = {}
    for s in ("cmd", "powershell", "pwsh", "bash", "zsh"):
        if s == "powershell" and not WINDOWS:      # elsewhere it is only another name for pwsh
            continue
        p = shutil.which(s)
        if s == "bash" and WINDOWS:      # System32 and WindowsApps hold the WSL launcher, which runs Linux programs
            git = shutil.which("git")
            root = os.path.dirname(os.path.dirname(git)) if git else ""
            tries = [p, os.path.join(root, "bin", "bash.exe"), os.path.join(os.path.dirname(root), "bin", "bash.exe"),
                     r"C:\Program Files\Git\bin\bash.exe"]
            p = next((t for t in tries if t and os.path.isfile(t)
                      and not re.search(r"system32|windowsapps", t, re.I)), None)
        if p:
            out[s] = p
    return out


def plain(said):
    """PowerShell wraps its errors in XML when nobody is at the keyboard; keep only the message itself."""
    if "#< CLIXML" not in said:
        return said
    text = html.unescape("".join(re.findall(r'<S S="Error">(.*?)</S>', said, re.S)))
    text = re.sub(r"_x([0-9A-Fa-f]{4})_", lambda m: chr(int(m.group(1), 16)), text)
    keep = [x.strip() for x in text.splitlines() if x.strip() and not re.match(r"\s*(\+|At line:)", x)]
    return "\n".join(keep) or said


def run(shell, path, parts):
    """{"runs": [{"args", "env"}], "error": text} for one shell."""
    why = refusal(shell, parts)
    if why:
        return {"runs": [], "error": why}
    wanted, line = names(parts), rewrite(shell, parts)
    fd, report_file = tempfile.mkstemp(prefix="whatargs_")
    os.close(fd)
    env = {k: v for k, v in os.environ.items() if k not in wanted}
    env.update(WHATARGS_REPORT=report_file, WHATARGS_NAMES=",".join(wanted))
    feed = {"stdin": subprocess.DEVNULL}
    if shell == "cmd":
        cmd = '"%s" /d /s /c "%s"' % (path, line)
    elif shell in ("powershell", "pwsh"):
        script = "$ProgressPreference='SilentlyContinue'\n" + line
        cmd = [path, "-NoProfile", "-NonInteractive", "-OutputFormat", "Text", "-EncodedCommand",
               base64.b64encode(script.encode("utf-16-le")).decode()]
    else:
        cmd, feed = [path, "-s"], {"input": (line + "\n").encode("utf-8")}
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, timeout=TIMEOUT, **feed)
        said = r.stdout.decode("utf-8", "replace").strip()
        with open(report_file, encoding="utf-8") as f:
            runs = [json.loads(x) for x in f if x.strip()]
    except subprocess.TimeoutExpired:
        runs, said = [], "no answer in %d seconds" % TIMEOUT
    finally:
        os.unlink(report_file)
    return {"runs": runs, "error": "" if runs else (plain(said) or "the program was never started")}


def hints(result):
    out = []
    for r in result["runs"]:
        for k, v in r["env"].items():
            if v is None:
                out.append("%s is not set for the program" % k)
            elif v != v.strip():
                out.append('%s has a space at its start or end; in cmd write set "%s=%s"' % (k, k, v.strip()))
        for a in r["args"]:
            if re.search(r'"\s', a):
                out.append("an argument contains a quote followed by a space: a \\ right before a closing quote "
                           "may have joined several arguments")
            elif len(a) > 1 and a[0] == "'":
                out.append("single quotes were passed on as text; use double quotes here")
    return list(dict.fromkeys(out))


def report(results):
    lines = []
    for shell, r in results.items():
        lines.append(shell)
        if r["error"]:
            lines += ["  DOES NOT RUN"] + ["    " + x for x in r["error"].splitlines()[:6]]
        for one in r["runs"]:
            lines += ["  %s = %s" % (k, "(not set)" if v is None else "[%s]" % v) for k, v in one["env"].items()]
            lines += ["  %d: [%s]" % (i, a) for i, a in enumerate(one["args"], 1)] or ["  (no arguments)"]
        lines += ["  ! " + h for h in hints(r)] + [""]
    n = len(results)
    lines.append("SAME in %d shell%s" % (n, "" if n == 1 else "s") if same(results) else "DIFFERENT: see above")
    return "\n".join(lines)


def same(results):
    seen = {json.dumps(r["runs"], sort_keys=True) for r in results.values()}
    return len(seen) == 1 and not any(r["error"] for r in results.values())


def check(line, shells=None):
    parts = split(line)
    if all(kind(t) in ("set", "export", "psenv") for _, t in parts):
        raise Refused("the line only sets variables; add the program that reads them")
    shells = find() if shells is None else shells
    with ThreadPoolExecutor(max(1, len(shells))) as pool:
        jobs = {s: pool.submit(run, s, p, parts) for s, p in shells.items()}
        return {s: j.result() for s, j in jobs.items()}


def script_problems(text):
    """What goes wrong when npm on Windows hands this script to cmd. Reads the text only; nothing is run."""
    out = []
    bare = re.sub(r'"(?:\\.|[^"\\])*"', '""', text)      # inside double quotes the rest is safe
    for part in re.split(r"&&|\|\|?|&", bare):
        part = part.strip()
        if re.match(r"%s=\S*\s+\S" % NAME, part):
            out.append("NAME=value in front of a program does not work in cmd: %s" % part.split()[0])
        if EXPORT.match(part):
            out.append("export is not a command in cmd")
        if re.search(r"(?:^|\s)cross-env\s", part):      # it removes single quotes and fills in $NAME itself
            continue
        if part.startswith("echo "):      # shows the quotes, breaks nothing
            continue
        for q in re.findall(r"(?:^|(?<=[\s=]))'[^']*'", part):
            out.append("cmd passes single quotes on as text: %s" % q
                       + (" (a pattern like this matches no files; node --test then runs 0 tests and still passes)"
                          if "*" in q else ""))
        for v in re.findall(r"\$\{?%s\}?" % NAME, part):
            out.append("cmd does not fill in %s" % v)
    return list(dict.fromkeys(out))


def scripts(path):
    """Prints the npm scripts that break on Windows. 0 = none, 1 = some, 2 = the file cannot be read."""
    path = os.path.join(path, "package.json") if os.path.isdir(path) else path
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
        found = {k: v for k, v in (data.get("scripts") or {}).items() if isinstance(v, str)}
    except (OSError, ValueError, AttributeError) as e:
        print("cannot read %s: %s" % (path, e))
        return 2
    manager = str(data.get("packageManager") or "")
    if re.match(r"yarn@([2-9]|\d\d)|bun@", manager):
        print("%s runs scripts in its own shell, not in cmd; not checked" % manager.split("+")[0])
        return 0
    bad = {k: p for k, p in ((k, script_problems(v)) for k, v in found.items()) if p}
    for k, problems in bad.items():
        print("%s: %s" % (k, found[k]))
        for x in problems:
            print("  ! " + x)
    print("%d of %d scripts break on Windows" % (len(bad), len(found)))
    return 1 if bad else 0


def stand_in():
    """Write down what arrived and do nothing else."""
    wanted = [n for n in os.environ.get("WHATARGS_NAMES", "").split(",") if n]
    with open(os.environ["WHATARGS_REPORT"], "a", encoding="utf-8") as f:
        f.write(json.dumps({"args": sys.argv[1:], "env": {n: os.environ.get(n) for n in wanted}}) + "\n")
    return 0


def main():
    if os.environ.get("WHATARGS_REPORT"):
        return stand_in()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    if len(sys.argv) == 3 and sys.argv[1] == "--scripts":
        return scripts(sys.argv[2])
    args = [a for a in sys.argv[1:] if a != "--json"]
    if args and (len(args) > 1 or not os.path.isfile(args[0])):
        print(__doc__)
        return 0 if args[0] in ("-h", "--help") else 2
    if args:
        with open(args[0], encoding="utf-8-sig") as f:
            line = f.readline()
    else:
        if sys.stdin.isatty():
            print("Paste the command and press Enter (your program will not be run):")
        line = sys.stdin.readline()
    try:
        results = check(line)
    except Refused as e:
        print("NOT RUN: %s" % e)
        return 2
    print(json.dumps(results, indent=2) if "--json" in sys.argv else report(results))
    return 0 if same(results) else 1


if __name__ == "__main__":
    sys.exit(main())
