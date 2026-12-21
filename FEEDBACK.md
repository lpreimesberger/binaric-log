# Feedback: compiler and skill friction (binaric-log build)

Recorded while building binaric-log with the `binaric` CLI. Items are ordered by how much
time they cost.

## Compiler / language

1. **No `div_floor` / `mod_floor` primop.** The task names them, but the primop table only has
   `div_s`/`rem_s` (truncating toward zero) and `div_u`/`rem_u`. Floor division for `b > 0` is
   a helper, `lg_fdiv`: `q = div_s(a,b)`, `r = a - q*b`, `q - 1` when `r < 0`. The same helper
   handles the Hinnant `era` computation for negative days.
2. **Multi-output primops cannot be nested.** `div_s`, `bytes_at`, `bytes_slice`, and every
   `buf_*` must sit at statement level, so each division becomes its own binding or helper call.
   Expression-heavy code (civil date math) gets long. A nested single-output `call` form would help.
3. **`theta` runs its body at least once.** Any loop over possibly-empty input needs an `if`
   guard or a body that is correct for zero iterations. The escape loop is guarded by
   `if (0 < n)`. `lg_needs_quote` initializes its accumulator to `(n == 0)` and relies on
   `bytes_at` returning `(false, 0)` past the end.
4. **Default fuel of 10,000 steps is too small for real data.** Any message over a few bytes
   needs `--fuel unlimited` on `binaric run` and `store run`. `binaric project test` has no fuel
   setting in `binaric.json`, so the manifest tests stay small and the long-message checks live
   in `test/oracle.py`.
5. **`binaric run` echoes a bool return as a bare `true`/`false` line on stdout.** Program
   stdout and the returned bool share one stream, so the oracle has to strip the last line.
   The skill says results go to stderr, but for a bool they also appear on stdout.
6. **`store run` prints `Str` results with Rust `Debug` escaping** (`\"`, `\\`, `\n`, `\u{..}`),
   so exact string comparison needs unescaping. The oracle uses small wrapper programs that
   `stdout_write` the value raw instead.
7. **No `str` length or slice primop.** Byte length goes through `str_as_bytes` then
   `bytes_len`, and slicing goes through `bytes_slice`. Concatenation is variadic `str_concat`,
   which is convenient.
8. **`buf_new` is capped at 65535 bytes**, as the skill says. The per-piece design keeps output
   buffers at 6 x 4096 = 24576 bytes.

## Skill / tooling

9. **`binaric git init` writes its own `.gitignore` entries.** It adds `target/binaric/`,
   `.binaric/provenance/`, `.binaric/mirrors.json`, and `.binaric/pkg-heads.json`, which the
   task's list does not include. The shipped `.gitignore` keeps both sets.
10. **`binaric git init` creates `.binaric/debug/`** with one `*.names.json` per object. The
    skill does not mention it. It is not scratch data, but it is unexpected in the store.
11. **Argv cannot carry NUL.** Messages with a `\x00` byte cannot be passed to `binaric run`
    as arguments, so NUL escaping (`\u0000`) is only checked by the reference, not end to end.
12. **Unused multi-output bindings are accepted silently.** `((%ok %q) (prim div_s ...))` with
    `%ok` unused checks fine, which made the helpers shorter.

## Spec deviations (deliberate, all valid JSON / logfmt)

- **`\b` and `\f`** are escaped as `\u0008` and `\u000c`, not their short forms. The spec asks
  for `\u00xx` for other control bytes, so this follows the rule as written.
- **`0x7F` (DEL)** passes through raw. The spec's rule is "< 0x20", so it is not escaped. In
  logfmt it still forces quoting because it is outside `0x21..0x7e`.
- **Timestamp oracle.** `datetime.fromtimestamp(ms / 1000)` rounds through float: for example
  `.123` can come out as `.122999`. The oracle uses `epoch + timedelta(milliseconds=ms)` as the
  exact reference, and checks `fromtimestamp` only where `ms % 1000 == 0`.
- **Years outside 0..9999 are not supported.** `log_format_ts` can print the year with more
  or fewer digits, and negative years print garbage. `log_format_ts` documents this. The
  oracle covers 0001 through 9999.
- **`log_fmt_kv` keys are not escaped or quoted.** The spec describes only the value rules.
