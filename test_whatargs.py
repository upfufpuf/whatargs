"""python test_whatargs.py - the rules, then the real shells found on this computer."""
import os
import tempfile

import whatargs as w

FAILED = []


def ck(name, ok, got=""):
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else "  got: %r" % (got,)))
    if not ok:
        FAILED.append(name)


def refused(line):
    try:
        w.check(line, {})
        return False
    except w.Refused:
        return True


for bad in ("", "a | b", "a > f", "a & b", "a $(b)", "a `b`", "a (b)", "a 'x & del y'", 'a "x && y"', "a 'x; y'",
            "a && ", "&& a", "$env:X=notepad; a", "set X=1"):
    ck("refused: %r" % bad, refused(bad))
got = w.rewrite("cmd", w.split("a 1 && del x ; del y"))
ck("every program is replaced", "del" not in got and got.count("whatargs.py") == 3, got)
got = w.names(w.split("A=1 B='2 3' prog C=4"))
ck("only the variables in front count", got == ["A", "B"], got)
for sh in ("cmd", "powershell", "pwsh"):
    ck("%s never runs NAME=value as a program" % sh, bool(w.refusal(sh, w.split("format=json prog"))))

for script, want in (
        ("node --test 'dist/test/**/*.test.js'", "matches no files"), ("mocha 'a b'", "single quotes"),
        ("NODE_ENV=test mocha", "NAME=value"), ("tsc && A=1 mocha", "NAME=value"), ("export A=1 && x", "export"),
        ("echo $npm_package_version", "fill in $npm_package_version")):
    got = w.script_problems(script)
    ck("script warned: " + script, len(got) == 1 and want in got[0], got)
for script in ('node --test "dist/**/*.test.js"', "cross-env A=1 node --test '**/*.js'", "eslint src/ test/ --max-warnings=0",
               "node -e \"console.log('hi')\"", "vite build --mode=production", "tsc || exit 1",
               "echo 'use the new command' && exit 1"):
    got = w.script_problems(script)
    ck("script fine: " + script, got == [], got)
with tempfile.TemporaryDirectory() as d:
    f = os.path.join(d, "package.json")
    for text, code in (('{"scripts": {"test": "node --test \'a/*.js\'"}}', 1), ('{"scripts": {"test": "node --test"}}', 0),
                       ('{"packageManager": "yarn@4.1.0", "scripts": {"test": "A=1 x"}}', 0), ("{", 2)):
        with open(f, "w", encoding="utf-8") as h:
            h.write(text)
        ck("--scripts exit code %d" % code, w.scripts(d) == code)

shells = w.find()
print("shells here:", ", ".join(shells) or "none")
cache = {}


def seen(shell, line):
    """(runs, whole result) of one line in one shell; each line is run once in all shells."""
    if line not in cache:
        cache[line] = w.check(line, shells)
    return cache[line][shell]["runs"], cache[line][shell]


PLAIN, CMDSET, PRE = 'prog one "two three" --x=4', "set X=True && prog go", "X=True prog go"
PSSET, SLASH, JS = "$env:X = 'True'; prog go", 'prog "my docs\\" --quiet', "prog -d '{\"a\": 1}'"
for s in shells:
    runs, r = seen(s, PLAIN)
    ck(s + ": plain arguments", runs == [{"args": ["one", "two three", "--x=4"], "env": {}}], r)
ck("plain arguments are the SAME", w.same(cache[PLAIN]))
if "cmd" in shells:
    runs, r = seen("cmd", CMDSET)
    ck("cmd: the trailing space is seen", runs == [{"args": ["go"], "env": {"X": "True "}}] and w.hints(r), r)
    runs, r = seen("cmd", SLASH)
    ck("cmd: a backslash before a closing quote swallows the next option",
       runs and runs[0]["args"] == ['my docs" --quiet'] and w.hints(r), r)
    runs, r = seen("cmd", JS)
    ck("cmd: JSON in single quotes breaks", runs and runs[0]["args"] != ["-d", '{"a": 1}'], r)
for s in ("bash", "zsh"):
    if s in shells:
        runs, r = seen(s, PRE)
        ck(s + ": NAME=value prefix", runs == [{"args": ["go"], "env": {"X": "True"}}], r)
        runs, r = seen(s, JS)
        ck(s + ": JSON in single quotes arrives whole", runs and runs[0]["args"] == ["-d", '{"a": 1}'], r)
        runs, r = seen(s, CMDSET)
        ck(s + ": set does not set a variable", runs == [{"args": ["go"], "env": {"X": None}}], r)
for s in ("powershell", "pwsh"):
    if s in shells:
        runs, r = seen(s, PSSET)
        ck(s + ": $env:", runs == [{"args": ["go"], "env": {"X": "True"}}], r)
if "powershell" in shells:
    runs, r = seen("powershell", CMDSET)
    ck("Windows PowerShell: && is an error", not runs and "'&&'" in r["error"] and "<" not in r["error"], r)

print("%d failed" % len(FAILED))
raise SystemExit(bool(FAILED))
