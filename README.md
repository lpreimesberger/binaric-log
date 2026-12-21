# binaric-log

Structured logging for [Binaric](https://github.com/) programs: JSONL and logfmt lines with
ISO-8601 UTC millisecond timestamps. Zero external dependencies. Everything is written in
Binaric `.sexpr` RVSDG source under `lib/`.

Two bundle targets keep effects separated:

| Target | Effects | Bundle | Roots |
| --- | --- | --- | --- |
| `binaric-log-pure` | `[]` (none) | `dist/binaric-log-pure.bnr` | 5 |
| `binaric-log-io` | `["io", "clock"]` | `dist/binaric-log-io.bnr` | 2 |

## Public API

### Pure (`binaric-log-pure`)

| Root | Signature | Notes |
| --- | --- | --- |
| `log_format_ts` | `(i64 epoch_ms) -> (str)` | `YYYY-MM-DDTHH:MM:SS.mmmZ`; floor-divides so pre-1970 instants are correct. |
| `log_level_name` | `(i64 level) -> (str)` | 0 TRACE, 1 DEBUG, 2 INFO, 3 WARN, 4 ERROR, else UNKNOWN. |
| `log_jsonl_line` | `(i64 epoch_ms, i64 level, str msg, str extra_kv_json) -> (str)` | `{"ts":..,"level":..,"msg":..[,extra]}`, no trailing newline. |
| `log_fmt_kv` | `(str key, str val) -> (str)` | `key=val`, quoted when needed; empty value is `key=""`. |
| `log_fmt_line` | `(i64 epoch_ms, i64 level, str msg, str extra_kvs) -> (str)` | `ts=.. level=.. msg=..[ extra]`, no trailing newline. |

### Effectful (`binaric-log-io`)

| Root | Signature | Notes |
| --- | --- | --- |
| `log_emit_json` | `((cap stdout), (cap clock), i64 min_level, i64 level, str msg, str extra_kv_json) -> ((cap stdout), (cap clock), bool emitted)` | Below `min_level`: writes nothing, reads no clock, returns `false`. Otherwise reads the clock, writes the JSONL line, returns `true`. |
| `log_emit_fmt` | `((cap stdout), (cap clock), i64 min_level, i64 level, str msg, str extra_kvs) -> ((cap stdout), (cap clock), bool emitted)` | Same gating, logfmt output. |

`stdout_write` appends the newline. Output is always a single line.

### Escaping rules

- **JSONL:** `"` -> `\"`, `\` -> `\\`, `\n` `\r` `\t` as their escapes, other bytes < 0x20 as `\u00xx`.
  Bytes 0x7F and UTF-8 multibyte sequences pass through raw. Long messages are escaped in 4096-byte
  pieces and joined, so there is no 64 KB buffer limit.
- **logfmt:** a value is bare when it is non-empty and every byte is in `0x21..0x7e` except `"`, `\`, `=`.
  Otherwise it is double-quoted with the same escapes as JSONL. The empty value formats as `key=""`.
  Keys are written as given.

## Layout

```text
lib/     internal helpers (lg_*) and the 7 public roots (log_*)
test/    oracle.py (Python cross-check) and test_*.sexpr pure test wrappers
dist/    built .bnr bundles (gitignored)
binaric.json
```

## Usage

```sh
binaric project check                 # static check, 0 errors expected
binaric project test                  # 19 pure tests
binaric project build --all           # writes dist/*.bnr
binaric bundle inspect dist/binaric-log-pure.bnr
binaric bundle inspect dist/binaric-log-io.bnr

# Emit one JSON line at level INFO (2) with min_level 2, pinned clock:
binaric run dist/binaric-log-io.bnr --root log_emit_json --clock-ms 1700000000123 -- 2 2 "hello" '"user":"bob"'
# -> {"ts":"2023-11-14T22:13:20.123Z","level":"INFO","msg":"hello","user":"bob"}

# Cross-check the library against Python (uses a temporary store, deleted on exit):
python3 test/oracle.py
```

Pure functions can be called from a program with `call @log_jsonl_line`, or run directly with
`binaric store run log_format_ts -- 0` (the store must hold the library, see `binaric project import-dir lib`).

## Published packages

The library ships as two signed packages in one catalog published at
<https://lpreimesberger.github.io/binaric-log>. Trust keys are committed in
[`keys/`](keys/).

| package | effects | bundle id |
| --- | --- | --- |
| `binaric-log-pure` | none (pure) | `1ae0c0a1bb468cce5b25d571b158bc63ab4f2783e5779e66733b098c6394683c` |
| `binaric-log-io` | `io`, `clock` | `284fe65a7a2c71da775fc3f4720d6940e26230bfa01d5f8fc9b02f9580269343` |

Both records are `seq` 1, license `MIT`, author fingerprint
`d330227ca04ca3303d74d0ba31b67f207725f0b8c671b6077db85fb6a218e023`.

```sh
binaric pkg search --index https://lpreimesberger.github.io/binaric-log \
  --trust keys/catalog.bpub.json
```

## Verification

`test/oracle.py` runs 861 checks: timestamps against `datetime` (epoch 0, -1, leap days 2000-02-29 and
2024-02-29, non-leap 2100-03-01, the 1999-12-31T23:59:59.999Z boundary, and random instants), JSONL
validity via `json.loads` (quotes, backslashes, newlines, control bytes, UTF-8 emoji, empty and populated
extras, and messages over 80 KiB), logfmt quoting, and both emitters in the suppressed and emitted paths.

## License

MIT. Copyright (c) 2026 Creative Artistic Technology Camp. See `LICENSE`.
