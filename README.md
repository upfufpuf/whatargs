# whatargs

**What does your program really receive when someone runs that command in cmd, PowerShell or bash?**

A command that works in your README can fail on someone else's computer because their shell reads it
differently. Paste the line into whatargs. It runs it through every shell it finds and shows what each one
passes on. Your program is not run: a stand-in that only reports takes its place.

One Python file. No dependencies, nothing leaves your computer.

## Install

```sh
pip install git+https://github.com/upfufpuf/whatargs
```

That gives you the command `whatargs`. Or skip the install: download `whatargs.py` and run it with Python.

## Use

```sh
python whatargs.py        # then paste the command and press Enter
python whatargs.py FILE   # or read it from the first line of a file
```

Do not pass the command as an argument: your own shell would change it before whatargs sees it.

## Example

For `set MINIMAL=True && pip install -e .` on Windows:

```
cmd
  MINIMAL = [True ]
  1: [install]
  2: [-e]
  3: [.]
  ! MINIMAL has a space at its start or end; in cmd write set "MINIMAL=True"

powershell
  DOES NOT RUN
    The token '&&' is not a valid statement separator in this version.

bash
  MINIMAL = (not set)
  1: [install]
  2: [-e]
  3: [.]
  ! MINIMAL is not set for the program

DIFFERENT: see above
```

It also shows `"my docs\" --quiet` arriving as one argument, and JSON losing its quotes.

The exit code is 0 when every shell passes the same thing, 1 when they differ or one fails, and 2 when the
line was not run. `--json` gives machine readable output.

## Check npm scripts

```sh
python whatargs.py --scripts package.json
```

```
test: node --test 'dist/test/**/*.test.js'
  ! cmd passes single quotes on as text: 'dist/test/**/*.test.js' (a pattern like this matches no files; node --test then runs 0 tests and still passes)
1 of 7 scripts break on Windows
```

npm on Windows runs scripts through cmd, whatever shell you use yourself. This reads the scripts and runs nothing.
It warns about single quotes, `NAME=value` in front of a program, `export` and `$NAME`. It exits with 1 if it finds
any, so it fits in CI. It does not know about Unix-only programs such as `rm`, or a `script-shell` setting in `.npmrc`.

## Limits

- It only tests the shells on this computer: cmd, Windows PowerShell, PowerShell 7, bash (Git Bash on Windows) and zsh.
- Lines containing `|`, `<`, `>`, `(`, `)`, a backtick or a single `&` are refused, even inside quotes, because in
  some shell they could start another program or write a file. Check the part without them.
- It shows what an ordinary `.exe` receives. A `.cmd` or `.bat` wrapper can change the arguments once more.
- `%NAME%` and `$NAME` are filled in with this computer's values.

## Test

```sh
python test_whatargs.py
```

## Other small tools

- [skipcheck](https://github.com/upfufpuf/skipcheck): find out whether a reminder actually works: skip half of them at random and compare.
- [touchlog](https://github.com/upfufpuf/touchlog): see what your Python tests really touch: network, programs and files, with the line that did it.

MIT license.
