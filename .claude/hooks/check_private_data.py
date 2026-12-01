#!/usr/bin/env python3
"""
PreToolUse-Hook fuer Claude Code: blockiert git commit / git push, wenn
persoenliche Daten im Repository landen wuerden.

Geprueft werden nur hinzugefuegte Zeilen:
- git commit: gestagter Diff (mit -a/--all auch ungestagte Aenderungen)
  plus die Commit-Nachricht (-m bzw. Heredoc)
- git push:   alle Commits, die noch auf keinem Remote liegen

Gesucht wird nach Windows-Benutzerordnern (auch Git-Bash-Schreibweise),
typischen API-Key-Mustern und eigenen Begriffen (z. B. Benutzername).
Die eigenen Begriffe stehen NIE in einer committeten Datei, sondern in der
ignorierten .claude/settings.local.json:
    { "env": { "PRIVATE_DATA_TERMS": "name1,name2" } }

Exit 0 = ok, Exit 2 = blockiert (Meldung auf stderr geht an Claude).
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

FIXED_PATTERNS = [
    ("Windows-Benutzerpfad", re.compile(r"[A-Za-z]:[\\/]+Users[\\/]", re.IGNORECASE)),
    ("Git-Bash-Benutzerpfad", re.compile(r"(?<![\w.])/[a-z]/Users/", re.IGNORECASE)),
    ("API-Key (sk-...)", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}")),
    ("GitHub-Token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})")),
    ("AWS-Key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Google-API-Key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("Slack-Token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("Privater Schluessel", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("Key/Token-Zuweisung", re.compile(
        r"(?i)\b(?:api[_-]?key|secret|token|passw(?:or)?d)\b\s*[:=]\s*[\"'][^\"'\s]{16,}[\"']")),
]

KEY_LABELS = {"API-Key (sk-...)", "GitHub-Token", "AWS-Key", "Google-API-Key",
              "Slack-Token", "Privater Schluessel", "Key/Token-Zuweisung"}

GIT_COMMIT = re.compile(r"\bgit\b[^\n;&|]*?\bcommit\b")
# Commit-Nachricht: -m "..." / -m '...' / -m wort sowie Heredoc-Text (<<'EOF' ... EOF)
MSG_ARG = re.compile(r"""(?:-m|--message)[=\s]+(?:"((?:[^"\\]|\\.)*)"|'([^']*)'|(\S+))""")
HEREDOC = re.compile(r"""<<-?\s*['"]?(\w+)['"]?[^\n]*\n(.*?)\n\s*\1\b""", re.DOTALL)
GIT_PUSH = re.compile(r"\bgit\b[^\n;&|]*?\bpush\b")
COMMIT_ALL = re.compile(r"(?:\s-[a-zA-Z]*a[a-zA-Z]*\b|\s--all\b)")


def project_dir():
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())


def private_terms():
    """Eigene Begriffe aus der Umgebung oder direkt aus settings.local.json."""
    raw = os.environ.get("PRIVATE_DATA_TERMS", "")
    if not raw:
        local = project_dir() / ".claude" / "settings.local.json"
        try:
            raw = json.loads(local.read_text(encoding="utf-8")).get("env", {}).get(
                "PRIVATE_DATA_TERMS", "")
        except (OSError, ValueError, AttributeError):
            raw = ""
    return [t.strip() for t in raw.split(",") if t.strip()]


def build_patterns():
    pats = list(FIXED_PATTERNS)
    for term in private_terms():
        pats.append(("Privater Begriff", re.compile(
            r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])", re.IGNORECASE)))
    return pats


def git(*args):
    res = subprocess.run(["git", "-c", "core.quotepath=off", *args],
                         cwd=project_dir(), capture_output=True,
                         encoding="utf-8", errors="replace")
    if res.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {res.stderr.strip()}")
    return res.stdout


def added_lines(diff):
    """(Datei, Zeilennummer, Text) fuer jede hinzugefuegte Zeile eines Diffs."""
    path, lineno = "?", 0
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else line[4:]
        elif line.startswith("@@"):
            m = re.search(r"\+(\d+)", line)
            lineno = int(m.group(1)) if m else 0
        elif line.startswith("+"):
            yield path, lineno, line[1:]
            lineno += 1
        elif line.startswith(" "):
            lineno += 1


def commit_messages(cmd):
    """Nur der Nachrichtentext aus dem Befehl, nicht der ganze Befehl
    (der kann harmlose lokale Pfade enthalten, die nie ins Repo gehen)."""
    parts = ["".join(g) for g in MSG_ARG.findall(cmd)]
    parts += [body for _, body in HEREDOC.findall(cmd)]
    return [line for p in parts for line in p.splitlines()]


def mask(text):
    return text[:4] + "..." + text[-2:] if len(text) > 8 else "***"


def scan(sources, patterns):
    hits = []
    for path, lineno, text in sources:
        for label, rx in patterns:
            m = rx.search(text)
            if m:
                shown = mask(m.group(0)) if label in KEY_LABELS else text.strip()[:120]
                hits.append(f"  {path}:{lineno}  [{label}]  {shown}")
    return hits


def main():
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return 0
    if data.get("tool_name") != "Bash":
        return 0
    cmd = (data.get("tool_input") or {}).get("command", "")
    is_commit, is_push = bool(GIT_COMMIT.search(cmd)), bool(GIT_PUSH.search(cmd))
    if not (is_commit or is_push):
        return 0

    patterns = build_patterns()
    sources = []
    try:
        if is_commit:
            sources += added_lines(git("diff", "--cached", "-U0"))
            if COMMIT_ALL.search(cmd):
                sources += added_lines(git("diff", "-U0"))
            sources += [("(Commit-Nachricht)", i + 1, l)
                        for i, l in enumerate(commit_messages(cmd))]
        if is_push:
            sources += added_lines(git("log", "-p", "-U0", "--format=", "HEAD",
                                       "--not", "--remotes"))
    except (RuntimeError, OSError) as e:
        print(f"BLOCKIERT: Pruefung auf persoenliche Daten fehlgeschlagen ({e}).",
              file=sys.stderr)
        return 2

    hits = scan(sources, patterns)
    if hits:
        what = "Commit" if is_commit else "Push"
        print(f"BLOCKIERT: {what} enthaelt moegliche persoenliche Daten:\n"
              + "\n".join(hits)
              + "\nBitte entfernen oder durch Platzhalter ersetzen "
                "(Regel in CLAUDE.md).", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
