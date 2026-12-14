"""Credential values in text bound for the memory store.

Every memory file is committed to git, and a store is often pushed to a remote.
A credential that lands in one is copied into history and into every clone, and
taking it back out is a history rewrite (``docs/DATA-LIFECYCLE.md``). So the save
path looks for credential *values* before it writes: an explicit save that holds
one is refused, and an automatic capture has each value replaced by a marker.

Precision comes before recall. A pattern that refuses a legitimate note costs
the user a save they meant to make; a miss costs a value a pattern-based check
was never going to catch reliably anyway. So every pattern here needs something
a random string or ordinary prose does not have:

* a provider prefix that is part of the issued format (``ghp_``, ``sk-ant-``,
  ``AKIA``, ``xoxb-`` and the like) together with the body length that format
  has, or
* a structure only a credential has: a PEM private-key header followed by
  base64 body lines, a JWT's two ``eyJ`` JSON segments plus a signature, or a
  value after ``Bearer`` or ``aws_secret_access_key=``.

A prefixed match must start a token: the character before it may not be one a
base64 or hex string is built from, so text inside a hash, a UUID or a base64
blob never matches. A random body must also look random (two character classes,
and ten distinct characters or half its length), which leaves out placeholders such
as ``ghp_xxxx…``. AWS's published sample keys, which contain ``EXAMPLE``, are
left alone. Bare hex, UUIDs, git SHAs and unlabelled base64 are never matched:
without a prefix or a label they cannot be told apart from content hashes.

Deliberately not covered: passwords in URLs (``postgres://user:pass@host`` is
how half the database docs in a store spell a placeholder), generic
``api_key = …`` assignments, and unprefixed provider secrets. Each is a
false-positive source larger than the risk it would remove.

Nothing here returns, logs or formats a matched value. A
:class:`CredentialFinding` carries the kind and the position only, so callers
cannot leak a value through an error, a log line or an audit record by
accident. ``palinode/api/server.py``'s log filter is a separate, broader
redactor: a false positive there costs a log line, not a save.

Pure functions; nothing here reads the disk.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass

#: Characters a base64, base64url or hex string is built from. A prefixed
#: match may not be preceded by one, so it matches only at the start of a
#: token and never in the middle of a hash or an encoded blob. Checked in
#: Python after the match rather than as a leading lookbehind: a pattern that
#: opens with its literal prefix lets the regex engine skip ahead to it, about
#: thirty times faster over a large save.
_TOKEN_CHARS = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/_-"
)
_WORD_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_")
_TOKEN_END = r"(?![A-Za-z0-9_-])"


@dataclass(frozen=True)
class CredentialFinding:
    """One credential value found in a text: what kind, and where.

    Holds no part of the value. ``start``/``end`` are offsets into the scanned
    text, for redaction; ``line``/``column`` are 1-based, for messages.
    """

    kind: str
    start: int
    end: int
    line: int
    column: int

    def describe(self) -> str:
        """``"a GitHub token at line 2, column 7"``."""
        article = "an" if self.kind[0].lower() in "aeiou" else "a"
        return f"{article} {self.kind} at line {self.line}, column {self.column}"


def _looks_random(body: str) -> bool:
    """Two of upper/lower/digit and enough distinct characters: an issued
    secret, not a placeholder like ``xxxxxxxx`` or ``XXXXXXXX``."""
    classes = sum((
        any(c.isupper() for c in body),
        any(c.islower() for c in body),
        any(c.isdigit() for c in body),
    ))
    return classes >= 2 and len(set(body)) >= min(10, len(body) // 2)


def _random_body(match: re.Match[str]) -> bool:
    return _looks_random(match.group("body"))


def _aws_key(match: re.Match[str]) -> bool:
    """Not one of AWS's documentation keys, which contain ``EXAMPLE``, and not a
    placeholder. Real key IDs can lack a digit, so only variety is asked of
    their 16 characters."""
    body = match.group("body")
    return "EXAMPLE" not in body and len(set(body)) >= 8


def _aws_secret(match: re.Match[str]) -> bool:
    body = match.group("secret")
    return "EXAMPLE" not in body and _looks_random(body)


def _pem_has_key_body(match: re.Match[str]) -> bool:
    """A private-key header is a credential only when key material follows it.

    Real PEM bodies are lines of 64 (OpenSSH: 70) base64 characters. Asking for
    one unbroken run of 40 keeps a header quoted in prose, or followed by
    ``...`` or a ``<base64>`` placeholder, from matching: prose words are
    never 40 characters long.
    """
    return re.search(r"[A-Za-z0-9+/=]{40,}", match.group("body")) is not None


def _bearer_value(match: re.Match[str]) -> bool:
    """A value after ``Bearer`` that is an issued token, not a placeholder.

    Placeholders (``<token>``, ``$PALINODE_API_TOKEN``, ``${TOKEN}``) never
    reach this check: the pattern's character class has no ``<``, ``$`` or
    ``{``. What remains to rule out is a word-like placeholder, a truncated
    example (``eyJhbGciOi...``) and a path.
    """
    value = match.group("secret")
    return (
        ".." not in value
        and value[0] not in "./~"
        and any(c.isdigit() for c in value)
        and any(c.isalpha() for c in value)
        and len(set(value)) >= 10
    )


@dataclass(frozen=True)
class _Pattern:
    kind: str
    #: A ``secret`` group, when present, is the span reported and redacted;
    #: otherwise the whole match is.
    regex: re.Pattern[str]
    #: Judges a match the regex accepted; ``None`` keeps every match.
    check: Callable[[re.Match[str]], bool] | None = None
    #: Characters that may not come right before the match.
    not_after: frozenset[str] = frozenset()


def _prefixed(kind: str, prefix: str, body: str) -> _Pattern:
    """A token that starts with a provider ``prefix`` and has a random ``body``."""
    regex = re.compile(f"{prefix}(?P<body>{body}){_TOKEN_END}")
    return _Pattern(kind, regex, _random_body, _TOKEN_CHARS)


#: The patterns, most specific first. Where two match overlapping text, the
#: earlier one names it: a JWT after ``Bearer`` is reported as a JWT.
PATTERNS: tuple[_Pattern, ...] = (
    _Pattern(
        "private key block",
        re.compile(
            r"-----BEGIN (?P<label>(?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?)-----"
            r"(?P<body>\s*"
            # RFC 1421 / OpenPGP armour headers (Proc-Type, DEK-Info, Version).
            r"(?:[A-Za-z][A-Za-z0-9-]*:[^\r\n]*\r?\n)*"
            r"[\sA-Za-z0-9+/=]*[A-Za-z0-9+/=])"
            r"(?:\s*-----END (?P=label)-----)?"
        ),
        _pem_has_key_body,
    ),
    _Pattern(
        "JWT",
        re.compile(
            r"eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{16,}" + _TOKEN_END
        ),
        not_after=_TOKEN_CHARS,
    ),
    _prefixed("Anthropic API key", r"sk-ant-[a-z]{2,8}[0-9]{2}-", r"[A-Za-z0-9_-]{32,}"),
    _prefixed("OpenAI API key", r"sk-(?:proj|svcacct|admin)-", r"[A-Za-z0-9_-]{40,}"),
    # The legacy format carries "T3BlbkFJ" (base64 of "OpenAI") in the middle,
    # which is what makes a bare `sk-` prefix safe to match here.
    _prefixed("OpenAI API key", "sk-", r"[A-Za-z0-9]{20}T3BlbkFJ[A-Za-z0-9]{20}"),
    _prefixed("GitHub token", "gh[pousr]_", r"[A-Za-z0-9]{36,251}"),
    _prefixed("GitHub token", "github_pat_", r"[A-Za-z0-9]{22}_[A-Za-z0-9]{59,}"),
    _prefixed("GitLab token", "glpat-", r"[A-Za-z0-9_-]{20,}"),
    _Pattern(
        "AWS access key ID",
        re.compile(r"A[KS]IA(?P<body>[A-Z0-9]{16})(?![A-Za-z0-9])"),
        _aws_key,
        _TOKEN_CHARS,
    ),
    _Pattern(
        "AWS secret access key",
        re.compile(
            r"(?i:aws_?secret_?access_?key)[\"']?\s*[:=]\s*[\"']?"
            r"(?P<secret>[A-Za-z0-9/+]{40})(?![A-Za-z0-9/+=])"
        ),
        _aws_secret,
    ),
    _prefixed("Slack token", "xox[abposr]-", r"[0-9]{6,}-[A-Za-z0-9-]{10,}"),
    _prefixed("Stripe live key", "[sr]k_live_", r"[A-Za-z0-9]{24,}"),
    _prefixed("Google API key", "AIza", r"[A-Za-z0-9_-]{35}"),
    _prefixed("Hugging Face token", "hf_", r"[A-Za-z]{34}"),
    _prefixed("npm token", "npm_", r"[A-Za-z0-9]{36}"),
    # "AgEIcHlwaS5vcmc" is the base64 macaroon header naming pypi.org.
    _prefixed("PyPI token", "pypi-AgEIcHlwaS5vcmc", r"[A-Za-z0-9_-]{50,}"),
    _Pattern(
        "bearer token",
        re.compile(
            r"[Bb]earer[ \t]+(?P<secret>[A-Za-z0-9._~+/-]{24,}=*)(?![A-Za-z0-9._~+/=-])"
        ),
        _bearer_value,
        _WORD_CHARS,
    ),
)


def _position(text: str, offset: int) -> tuple[int, int]:
    line = text.count("\n", 0, offset) + 1
    column = offset - (text.rfind("\n", 0, offset) + 1) + 1
    return line, column


def find_credentials(text: str) -> list[CredentialFinding]:
    """Every credential value in ``text``, in order, with no two overlapping."""
    if not text:
        return []
    candidates: list[tuple[int, int, int, str]] = []
    for priority, pattern in enumerate(PATTERNS):
        for match in pattern.regex.finditer(text):
            if match.start() and text[match.start() - 1] in pattern.not_after:
                continue
            if pattern.check and not pattern.check(match):
                continue
            group = "secret" if "secret" in pattern.regex.groupindex else 0
            start, end = match.span(group)
            candidates.append((start, priority, end, pattern.kind))
    findings: list[CredentialFinding] = []
    covered_to = -1
    for start, _priority, end, kind in sorted(candidates):
        if start < covered_to:
            continue
        line, column = _position(text, start)
        findings.append(CredentialFinding(kind, start, end, line, column))
        covered_to = end
    return findings


def redaction_marker(kind: str) -> str:
    """What a removed value is replaced with. It is also the note a reader sees."""
    return f"[credential removed: {kind}]"


def redact_credentials(text: str) -> tuple[str, list[CredentialFinding]]:
    """``text`` with every credential value replaced by its marker, and the findings.

    Positions in the findings refer to the original text.
    """
    findings = find_credentials(text)
    if not findings:
        return text, []
    pieces: list[str] = []
    cursor = 0
    for finding in findings:
        pieces.append(text[cursor:finding.start])
        pieces.append(redaction_marker(finding.kind))
        cursor = finding.end
    pieces.append(text[cursor:])
    return "".join(pieces), findings


#: How many findings a refusal names before summarising the rest.
_MAX_NAMED = 5


def describe_findings(found: Iterable[tuple[str, CredentialFinding]]) -> str:
    """``"content: a GitHub token at line 2, column 7; title: …"``, capped."""
    found = list(found)
    named = [f"{field}: {finding.describe()}" for field, finding in found[:_MAX_NAMED]]
    more = len(found) - _MAX_NAMED
    if more > 0:
        named.append(f"and {more} more")
    return "; ".join(named)


def finding_rows(found: Iterable[tuple[str, CredentialFinding]]) -> list[dict[str, object]]:
    """``(field, finding)`` pairs as response rows: field, kind, line, column."""
    return [
        {"field": field, "kind": f.kind, "line": f.line, "column": f.column}
        for field, f in found
    ]


def credential_refusal(found: Iterable[tuple[str, CredentialFinding]]) -> str | None:
    """The save refusal for ``(field, finding)`` pairs, or ``None`` when there are none.

    Names each finding's field, kind and position, never its value, and says
    what to send instead.
    """
    found = list(found)
    if not found:
        return None
    return (
        f"credential value refused: {describe_findings(found)}. Memory is committed "
        "to git and may be pushed to a remote, so a credential value is never "
        "saved. Remove it, or refer to the credential by name or by where it is "
        "stored, and send again. Nothing was written."
    )
