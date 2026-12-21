# Copyright (c) 2026 Creative Artistic Technology Camp
# SPDX-License-Identifier: MIT
"""Cross-check the binaric-log library against an independent Python implementation.

Isolation: every store-backed run uses a temporary store that is deleted on exit, so the
project's .binaric/ is never touched. The `binaric` CLI is invoked from PATH.
The emitter checks run the built dist/binaric-log-io.bnr bundle with `binaric run`.
Run from anywhere:  python3 test/oracle.py   (needs `binaric` on PATH)
"""
import datetime
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
LIB = PROJECT / "lib"
IO_BNR = PROJECT / "dist" / "binaric-log-io.bnr"
EPOCH = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc)
LEVELS = ["TRACE", "DEBUG", "INFO", "WARN", "ERROR"]
PINNED_MS = 1700000000123
PINNED_TS = "2023-11-14T22:13:20.123Z"

failures = []
counts = {}


def check(group, ok, label, detail=""):
    counts[group] = counts.get(group, 0) + 1
    if not ok:
        failures.append(f"[{group}] {label}: {detail}")


def binaric(*args, check_rc=True):
    p = subprocess.run(["binaric", *args], capture_output=True)
    if check_rc and p.returncode != 0:
        raise RuntimeError(f"binaric {args[0]} failed rc={p.returncode}: {p.stderr.decode(errors='replace')[-1500:]}")
    return p


# ---------- independent reference implementations ----------

def ref_ts(ms):
    dt = EPOCH + datetime.timedelta(milliseconds=ms)
    return (f"{dt.year:04d}-{dt.month:02d}-{dt.day:02d}T{dt.hour:02d}:{dt.minute:02d}:"
            f"{dt.second:02d}.{dt.microsecond // 1000:03d}Z")


def ref_level(level):
    return LEVELS[level] if 0 <= level < len(LEVELS) else "UNKNOWN"


def ref_escape_char(b):
    """Escape one byte (as an int) following the library rules."""
    if b == 0x22:
        return b'\\"'
    if b == 0x5C:
        return b"\\\\"
    if b == 0x0A:
        return b"\\n"
    if b == 0x0D:
        return b"\\r"
    if b == 0x09:
        return b"\\t"
    if b < 0x20:
        return b"\\u%04x" % b
    return bytes([b])


def ref_escape(s):
    return b"".join(ref_escape_char(b) for b in s.encode("utf-8")).decode("utf-8")


def ref_kv(key, val):
    raw = val.encode("utf-8")
    needs_quote = len(raw) == 0 or any(not (0x21 <= b <= 0x7E) or b in (0x22, 0x5C, 0x3D) for b in raw)
    if needs_quote:
        return f"{key}=\"{ref_escape(val)}\""
    return f"{key}={val}"


def ref_fmt_line(ms, level, msg, extra):
    line = f"{ref_kv('ts', ref_ts(ms))} {ref_kv('level', ref_level(level))} {ref_kv('msg', msg)}"
    if extra:
        line += " " + extra
    return line


def ref_jsonl(ms, level, msg, extra):
    base = f'{{"ts":"{ref_ts(ms)}","level":"{ref_level(level)}","msg":"{ref_escape(msg)}"'
    if extra:
        base += "," + extra
    return base + "}"


# ---------- store-backed runners ----------

def write_wrappers(wrap_dir):
    wrappers = {
        "w_ts": ("[io] ((%out (cap stdout)) (%ms i64))", "(%s (call @log_format_ts %ms))", "%s"),
        "w_level": ("[io] ((%out (cap stdout)) (%lv i64))", "(%s (call @log_level_name %lv))", "%s"),
        "w_kv": ("[io] ((%out (cap stdout)) (%k str) (%v str))", "(%s (call @log_fmt_kv %k %v))", "%s"),
        "w_line": ("[io] ((%out (cap stdout)) (%ms i64) (%lv i64) (%m str) (%x str))",
                   "(%s (call @log_fmt_line %ms %lv %m %x))", "%s"),
        "w_jsonl": ("[io] ((%out (cap stdout)) (%ms i64) (%lv i64) (%m str) (%x str))",
                    "(%s (call @log_jsonl_line %ms %lv %m %x))", "%s"),
    }
    paths = {}
    for name, (sig, body, _) in wrappers.items():
        text = (
            f"; oracle wrapper: writes one result line to stdout\n"
            f"(program {sig} -> ((cap stdout))\n"
            f"  {body}\n"
            f"  (%o2 (bedrock stdout_write %out %s))\n"
            f"  (results %o2))\n"
        )
        path = wrap_dir / f"{name}.sexpr"
        path.write_text(text, encoding="utf-8")
        paths[name] = path
    return paths


def run_wrapper(store, path, *args):
    p = binaric("run", str(path), "--store", str(store), "--fuel", "unlimited", "--", *args, check_rc=False)
    if p.returncode != 0:
        raise RuntimeError(f"wrapper {path.name} failed: {p.stderr.decode(errors='replace')[-1500:]}")
    out = p.stdout
    if not out.endswith(b"\n"):
        raise RuntimeError(f"wrapper {path.name} printed no line terminator")
    return out[:-1].decode("utf-8")


def run_emitter(entry, min_level, level, msg, extra):
    p = binaric("run", str(IO_BNR), "--root", entry, "--clock-ms", str(PINNED_MS), "--fuel", "unlimited",
                "--", str(min_level), str(level), msg, extra, check_rc=False)
    if p.returncode != 0:
        raise RuntimeError(f"emitter {entry} failed: {p.stderr.decode(errors='replace')[-1500:]}")
    text = p.stdout.decode("utf-8")
    lines = text.split("\n")
    if lines[-1] != "":
        raise RuntimeError("emitter stdout did not end with a newline")
    lines = lines[:-1]
    result = lines[-1]
    return lines[:-1], result


# ---------- test groups ----------

TS_FIXED = [
    0, -1, 1, 999, 1000, 1700000000123, -86400001,
    946684799999,                 # 1999-12-31T23:59:59.999Z
    946684800000,                 # 2000-01-01
    951782400000,                 # 2000-02-29 (leap day)
    1709164800000,                # 2024-02-29 (leap day)
    4107542400000,                # 2100-03-01 (non-leap century)
    4102444799999,                # 2099-12-31T23:59:59.999Z
    -2208988800000,               # 1900-01-01 (earliest leap-free century check)
    -62135596800000,              # 0001-01-01T00:00:00.000Z
    253402300799999,              # 9999-12-31T23:59:59.999Z
    1798761600123,
]


def test_timestamps(store, wrap):
    rng = random.Random(20260421)
    cases = list(TS_FIXED) + [rng.randrange(-62135596800000, 253402300799999) for _ in range(120)]
    for ms in cases:
        got = run_wrapper(store, wrap["w_ts"], str(ms))
        exp = ref_ts(ms)
        check("ts", got == exp, f"ts({ms})", f"got {got!r} expected {exp!r}")
        if ms % 1000 == 0 and -62135596800000 < ms < 253402300799999:
            # Cross-check against datetime.fromtimestamp where the float is exact.
            fromts = datetime.datetime.fromtimestamp(ms / 1000, tz=datetime.timezone.utc)
            fexp = fromts.strftime("%Y-%m-%dT%H:%M:%S") + ".000Z"
            check("ts", got == fexp, f"fromtimestamp({ms})", f"got {got!r} fromtimestamp {fexp!r}")


def test_levels(store, wrap):
    for lv in [-1, 0, 1, 2, 3, 4, 5, 9, 2**40]:
        got = run_wrapper(store, wrap["w_level"], str(lv))
        check("level", got == ref_level(lv), f"level({lv})", f"got {got!r}")


JSONL_MSGS = [
    "plain message",
    "",
    'quote " inside',
    "back\\slash",
    "line1\nline2",
    "cr\rtab\tend",
    "controls \x01\x02\x08\x0c\x1f",
    "del \x7f stays raw",
    "emoji 🎉 héllo 日本語",
    'mix \\"\n\r\t\x01 "',
    "a" * 4095 + '"',
    "b" * 4096 + '\\',
    "c" * 4097 + "\n",
    "d" * 8192 + '"' + "e" * 8193,
    '"\\' * 40000,           # ~80 KiB of escapable characters
    "x" * 81921 + "\u00e9\n" * 3000,   # > 80 KiB, mixed
]


def jsonl_checks(store, wrap, ms, lv, msg, extra):
    out = run_wrapper(store, wrap["w_jsonl"], str(ms), str(lv), msg, extra)
    group = "jsonl"
    check(group, "\n" not in out and "\r" not in out, "single line", repr(out[:80]))
    check(group, all(ord(c) >= 0x20 for c in out), "no raw control bytes", repr(out[:80]))
    check(group, out == ref_jsonl(ms, lv, msg, extra), "exact match vs reference",
          f"len got {len(out)} exp {len(ref_jsonl(ms, lv, msg, extra))}")
    try:
        obj = json.loads(out)
    except json.JSONDecodeError as e:
        check(group, False, "json.loads", str(e))
        return
    check(group, obj["ts"] == ref_ts(ms), "ts field", obj["ts"])
    check(group, obj["level"] == ref_level(lv), "level field", obj["level"])
    check(group, obj["msg"] == msg, "msg round-trips", f"len {len(obj['msg'])} vs {len(msg)}")
    if extra:
        extra_obj = json.loads("{" + extra + "}")
        for k, v in extra_obj.items():
            check(group, obj.get(k) == v, f"extra key {k}", repr(obj.get(k)))
    check(group, set(obj) == {"ts", "level", "msg"} | set(json.loads("{" + extra + "}") if extra else {}),
          "no stray keys", repr(sorted(obj)))


def test_jsonl(store, wrap):
    for i, msg in enumerate(JSONL_MSGS):
        jsonl_checks(store, wrap, PINNED_MS, 2, msg, "")
    jsonl_checks(store, wrap, PINNED_MS, 4, "with extra", '"user":"bob","n":1')
    jsonl_checks(store, wrap, 0, 0, 'k "quoted" \\ back', '"a":"x\\"y"')
    jsonl_checks(store, wrap, -1, 9, "unknown level", '"z":true')
    rng = random.Random(7)
    alphabet = 'ab "\\\n\r\t\x01\x1f=é🎉'
    for _ in range(60):
        msg = "".join(rng.choice(alphabet) for _ in range(rng.randrange(0, 60)))
        jsonl_checks(store, wrap, rng.randrange(-10**12, 10**12), rng.randrange(-1, 6), msg, "")


KV_CASES = [
    ("user", "alice"),
    ("user", ""),
    ("msg", "a b"),
    ("q", "x=y"),
    ("q", 'say "hi"'),
    ("p", "back\\slash"),
    ("c", "ctl\x01\x1f"),
    ("t", "tab\tnl\ncr\r"),
    ("u", "héllo"),
    ("del", "a\x7fb"),
    ("tilde", "~!#$%&'()*+,-./:;<>?@[]^_`{|}"),
    ("sp", " "),
    ("eq", "="),
]


def test_kv(store, wrap):
    for k, v in KV_CASES:
        got = run_wrapper(store, wrap["w_kv"], k, v)
        exp = ref_kv(k, v)
        check("kv", got == exp, f"kv({k!r},{v!r})", f"got {got!r} expected {exp!r}")
    rng = random.Random(11)
    alphabet = 'ab"\\= \t\n\r\x01é'
    for _ in range(80):
        v = "".join(rng.choice(alphabet) for _ in range(rng.randrange(0, 20)))
        got = run_wrapper(store, wrap["w_kv"], "k", v)
        check("kv", got == ref_kv("k", v), f"kv fuzz {v!r}", f"got {got!r}")


LINE_CASES = [
    (PINNED_MS, 2, "hi there", "user=bob"),
    (0, 0, "", ""),
    (-1, 4, 'q "x"\n', "a=1 b=2"),
    (PINNED_MS, 3, "back\\slash", ""),
    (951782400000, 1, "leap", "k=v"),
]


def test_fmt_line(store, wrap):
    for ms, lv, msg, extra in LINE_CASES:
        got = run_wrapper(store, wrap["w_line"], str(ms), str(lv), msg, extra)
        exp = ref_fmt_line(ms, lv, msg, extra)
        check("fmt_line", got == exp, f"line({ms},{lv})", f"got {got!r} expected {exp!r}")
        check("fmt_line", "\n" not in got, "single line", repr(got[:60]))


def test_emitters():
    msg_big = "x" * 81921 + '"'
    emit_cases = [
        # (min_level, level, msg, extra, expect_emit)
        (3, 2, "suppressed", "", False),
        (2, 1, "suppressed below min", "k=v", False),
        (2, 2, "emitted at min", "", True),
        (0, 4, "emitted above min", '"user":"bob"', True),
        (2, 3, 'q "x" \\ \n', "", True),
        (0, 0, msg_big, "", True),
    ]
    for entry in ("log_emit_json", "log_emit_fmt"):
        for min_lv, lv, msg, extra, emit in emit_cases:
            prog_lines, result = run_emitter(entry, min_lv, lv, msg, extra)
            want = "true" if emit else "false"
            check("emit", result == want, f"{entry} bool ({min_lv},{lv})", f"got {result!r}")
            if not emit:
                check("emit", prog_lines == [], f"{entry} suppressed writes nothing",
                      f"stdout lines {len(prog_lines)}")
                continue
            check("emit", len(prog_lines) == 1, f"{entry} one line", f"got {len(prog_lines)}")
            if len(prog_lines) != 1:
                continue
            line = prog_lines[0]
            if entry == "log_emit_json":
                exp = ref_jsonl(PINNED_MS, lv, msg, extra)
                check("emit", line == exp, "json line exact", f"got len {len(line)} exp {len(exp)}")
                obj = json.loads(line)
                check("emit", obj["ts"] == PINNED_TS, "pinned timestamp", obj["ts"])
                check("emit", obj["level"] == ref_level(lv), "level", obj["level"])
                check("emit", obj["msg"] == msg, "msg round-trips", "")
            else:
                exp = ref_fmt_line(PINNED_MS, lv, msg, extra)
                check("emit", line == exp, "fmt line exact", f"got {line[:80]!r}")
                check("emit", line.startswith(f"ts={PINNED_TS} "), "pinned timestamp", line[:40])


def main():
    if shutil.which("binaric") is None:
        print("binaric not found on PATH", file=sys.stderr)
        return 2
    tmp = Path(tempfile.mkdtemp(prefix="binaric-log-oracle-"))
    try:
        store = tmp / ".binaric"
        binaric("project", "import-dir", str(LIB), "--store", str(store))
        wrap = write_wrappers(tmp)
        # Build the IO bundle from the project so dist/ reflects the current sources.
        binaric("project", "build", "--all", "--path", str(PROJECT / "binaric.json"))
        test_timestamps(store, wrap)
        test_levels(store, wrap)
        test_jsonl(store, wrap)
        test_kv(store, wrap)
        test_fmt_line(store, wrap)
        test_emitters()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    total = sum(counts.values())
    print(json.dumps({"checks": total, "by_group": counts, "failures": len(failures)}, indent=2))
    for f in failures[:50]:
        print("FAIL", f)
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
