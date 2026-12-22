#!/usr/bin/env python3
"""Print a worker transcript's tool calls in order, so a coordinator can read it.

The coordinator needs to answer one question: did the test exist and fail before
the code that makes it pass? The evidence is the ordered tool calls, and the
transcript already holds them. The only reason this script exists is SIZE — a
worker transcript is megabytes, nearly all of it tool RESULTS (test output, file
contents). The calls themselves are small: a long phase makes a hundred or two,
about 8k tokens at this script's default width.

🛑 It deliberately does NOT decide what a command did. An earlier version
classified every write as production or test and tried to prove which commands
were read-only; every bug it ever had was the same one — a real write it failed
to recognize and therefore silently omitted, which reports clean order over an
unexamined change. `sed -i`, `env cp` and `xargs -I {} cp` each defeated it in
turn. Printing the command verbatim cannot have that bug: the reader sees
`sed -i '' 's/a/b/' src/prod.py` and knows what it did. Judgement belongs to the
reader, who is a language model and is good at it; this script only makes the
evidence small enough to read.

The one exception is a test run's OUTCOME, which is parsed out of the result
because the result is the part that is too big to print and the verdict is a
single field. Failing test names come with it when the runner reports them.

Usage: transcript-order.py <transcript.jsonl> [--width N] [--grep PATTERN]
"""

import argparse
import json
import sys

WIDTH = 220


def salient(name, inp):
    """A tool's input, in full.

    🛑 Nothing here may summarise a mutation. `Write` and `Edit` carry the
    changed text in `content` / `old_string` / `new_string`, and reducing them
    to a path hides the change the reader is auditing. A long `Bash` heredoc
    hides it the same way: the line that changes production code can sit well
    past any sensible column.
    """
    if not isinstance(inp, dict):
        return str(inp)
    parts = []
    for key in ("file_path", "path", "command", "pattern", "url"):
        if isinstance(inp.get(key), str):
            parts.append(inp[key])
            break
    if isinstance(inp.get("extraArgs"), list):
        parts.append(" ".join(str(a) for a in inp["extraArgs"]))
    for key in ("content", "old_string", "new_string", "replace_all"):
        if key in inp:
            parts.append("%s=%s" % (key, inp[key]))
    if not parts:
        return json.dumps(inp, ensure_ascii=False)
    return "  ".join(str(x) for x in parts)


def outcome(text):
    """A run's verdict, when the result text states one."""
    if not text:
        return None
    # 🛑 The whole result, not a prefix. A runner can print kilobytes of
    # diagnostics before its `Test Failures` line, and a prefix search would
    # report no verdict for exactly the runs the audit exists to see.
    head = text
    for marker, verdict in (
        ('"failed":0', "PASSED"), ("CONSENSUS: APPROVED", "APPROVED"),
        ("❌", "FAILED"), ("Test Failures", "FAILED"),
        ('"status":"SUCCEEDED"', "PASSED"), ("BUILD FAILED", "BUILD FAILED"),
        ("BUILD SUCCEEDED", "BUILD OK"),
    ):
        if marker in head:
            return verdict
    return None


def failing_tests(text, limit=8):
    """Whatever the result names as failing, verbatim, deduplicated.

    🛑 Scan from the failure HEADER onward. The simulator runner prefixes its
    console diagnostics with the same "✗" it uses for failing tests, so a
    whole-text scan would return those log lines before any real assertion. The header is where the runner's
    own failure list starts.
    """
    body = text or ""
    for header in ("Test Failures", "FAILED TESTS", "failures:"):
        i = body.find(header)
        if i != -1:
            body = body[i:]
            break
    out = []
    for line in body.splitlines():
        s = line.strip()
        if s.startswith("✗") or s.startswith("FAIL:") or " XCTAssert" in s:
            s = s.lstrip("✗ ").strip()
            if s and s not in out:
                out.append(s)
        if len(out) >= limit:
            break
    return out


def result_text(block):
    c = block.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "\n".join(p.get("text", "") for p in c if isinstance(p, dict))
    return ""


def events(path):
    """(timestamp, kind, name, detail) per record, in file order."""
    results = {}
    rows = []
    for line in open(path, encoding="utf-8", errors="replace"):
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        ts = (rec.get("timestamp") or "")[11:19]
        msg = rec.get("message") or {}
        content = msg.get("content")
        # Claude: assistant tool_use blocks, user tool_result blocks.
        if isinstance(content, list):
            for b in content:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "tool_use":
                    rows.append([ts, "CALL", b.get("name", "?"),
                                 salient(b.get("name"), b.get("input")),
                                 b.get("id")])
                elif b.get("type") == "tool_result":
                    results[b.get("tool_use_id")] = result_text(b)
                elif b.get("type") == "text" and msg.get("role") == "assistant":
                    t = " ".join(b.get("text", "").split())
                    if t:
                        rows.append([ts, "SAY", "", t, None])
        # Codex: response_item payloads.
        payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else None
        if payload:
            ptype = payload.get("type")
            if ptype in ("custom_tool_call", "function_call"):
                rows.append([ts, "CALL", payload.get("name", "?"),
                             str(payload.get("input") or payload.get("arguments") or ""),
                             payload.get("call_id")])
            elif ptype in ("custom_tool_call_output", "function_call_output"):
                results[payload.get("call_id")] = str(payload.get("output") or "")
            elif ptype == "message" and payload.get("role") == "assistant":
                for p in payload.get("content") or []:
                    t = " ".join((p.get("text") or "").split()) if isinstance(p, dict) else ""
                    if t:
                        rows.append([ts, "SAY", "", t, None])
    return rows, results


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("transcript")
    ap.add_argument("--width", type=int, default=0,
                    help="truncate each line to N chars; 0 (the default) prints "
                         "inputs in full, because a hidden mutation defeats the "
                         "audit. Truncation is always marked with [+N chars].")
    ap.add_argument("--grep", default=None,
                    help="only print rows whose detail contains this substring")
    args = ap.parse_args(argv[1:])

    rows, results = events(args.transcript)
    for ts, kind, name, detail, call_id in rows:
        if args.grep and args.grep not in detail:
            continue
        detail = " ".join(detail.split())
        if args.width and len(detail) > args.width:
            detail = "%s [+%d chars]" % (detail[:args.width], len(detail) - args.width)
        if kind == "SAY":
            print("%s  say   %s" % (ts, detail))
            continue
        print("%s  %-28s %s" % (ts, name, detail))
        res = results.get(call_id)
        verdict = outcome(res)
        if verdict:
            print("%s  %-28s -> %s" % (" " * 8, "", verdict))
            for f in failing_tests(res):
                print("%s  %-28s    %s" % (" " * 8, "", f))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
