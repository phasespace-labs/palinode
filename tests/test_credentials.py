"""Credential values: what the detector finds, what it leaves alone, and how it reports.

The detector (``palinode/core/credentials.py``) is precision-first: a false
positive refuses a save the user meant to make. So this file pins both halves:

* one sample per pattern, each found with its kind and position, and each
  replaced by its marker on redaction;
* no finding on ordinary prose, git SHAs, SHA-256 hashes, UUIDs, base64 content
  hashes in frontmatter, placeholders and AWS's sample keys, a seeded corpus of
  random hashes and encodings, and this repository's own docs and source,
  which talk about key formats.

Every sample is assembled at runtime from split pieces, so no file in the
repository holds a string a secret scanner would read as a live credential.
"""
from __future__ import annotations

import base64
import hashlib
import json
import random
import string
import uuid
from pathlib import Path

import pytest

from palinode.core.credentials import (
    PATTERNS,
    CredentialFinding,
    credential_refusal,
    find_credentials,
    redact_credentials,
    redaction_marker,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
ALNUM = string.ascii_letters + string.digits


def rand(n: int, alphabet: str = ALNUM, seed: int = 0) -> str:
    rng = random.Random(f"{seed}-{n}-{alphabet}")
    return "".join(rng.choice(alphabet) for _ in range(n))


def _b64url(obj: object) -> str:
    return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")


def _pem(label: str) -> str:
    rng = random.Random(label)
    lines = [base64.b64encode(rng.randbytes(48)).decode() for _ in range(6)]
    return "\n".join(
        ["-----BEGIN " + label + " KEY-----", *lines, "-----END " + label + " KEY-----"]
    )


#: One sample per entry of ``PATTERNS``, in the same order. Built from pieces.
SAMPLES: list[tuple[str, str]] = [
    ("private key block", _pem("OPENSSH " + "PRIVATE")),
    ("JWT", _b64url({"alg": "HS256", "typ": "JWT"}) + "."
     + _b64url({"sub": "1234567890", "iat": 1700000000}) + "." + rand(43, ALNUM + "-_")),
    ("Anthropic API key", "sk-" + "ant-" + "api03-" + rand(93, ALNUM + "-_") + "AA"),
    ("OpenAI API key", "sk-" + "proj-" + rand(156, ALNUM + "-_")),
    ("OpenAI API key", "sk-" + rand(20, seed=1) + "T3Blbk" + "FJ" + rand(20, seed=2)),
    ("GitHub token", "gh" + "p_" + rand(36)),
    ("GitHub token", "github" + "_pat_" + rand(22) + "_" + rand(59)),
    ("GitLab token", "gl" + "pat-" + rand(20, ALNUM + "-_")),
    ("AWS access key ID", "AK" + "IA" + rand(16, string.ascii_uppercase + string.digits)),
    ("AWS secret access key", "aws_secret_access_key = " + rand(40, ALNUM + "/+")),
    ("Slack token", "xo" + "xb-" + rand(12, string.digits) + "-"
     + rand(13, string.digits, seed=1) + "-" + rand(24)),
    ("Stripe live key", "sk" + "_live_" + rand(99)),
    ("Google API key", "AI" + "za" + rand(35, ALNUM + "-_")),
    ("Hugging Face token", "hf" + "_" + rand(34, string.ascii_letters)),
    ("npm token", "np" + "m_" + rand(36)),
    ("PyPI token", "pypi-" + "AgEIcHlw" + "aS5vcmc" + rand(80, ALNUM + "-_")),
    ("bearer token", "Authorization: Bearer " + rand(43, ALNUM + "-_")),
]


def test_every_pattern_has_a_sample():
    assert [kind for kind, _ in SAMPLES] == [p.kind for p in PATTERNS]


@pytest.mark.parametrize(
    "index", range(len(SAMPLES)), ids=[f"{i}-{k}" for i, (k, _) in enumerate(SAMPLES)],
)
def test_each_pattern_finds_its_credential(index):
    kind, sample = SAMPLES[index]
    text = f"Notes from the deploy.\nThe value was {sample} and then we moved on."

    pattern = PATTERNS[index]
    assert any(pattern.check is None or pattern.check(m) for m in pattern.regex.finditer(text))
    # A labelled pattern (bearer, AWS secret) reports the value after the label.
    value = sample.split()[-1] if "secret" in pattern.regex.groupindex else sample
    findings = find_credentials(text)
    assert [f.kind for f in findings] == [kind]
    assert (findings[0].line, findings[0].column) == (2, len("The value was ") + 1
                                                      + len(sample) - len(value))

    redacted, _ = redact_credentials(text)
    assert redaction_marker(kind) in redacted
    assert value not in redacted
    assert redacted.startswith("Notes from the deploy.\nThe value was ")
    assert redacted.endswith(" and then we moved on.")


def test_a_bearer_token_keeps_its_scheme_and_loses_its_value():
    _, sample = SAMPLES[-1]
    redacted, _ = redact_credentials(sample)
    assert redacted == "Authorization: Bearer " + redaction_marker("bearer token")


def test_a_jwt_after_bearer_is_reported_once_as_a_jwt():
    jwt = SAMPLES[1][1]
    assert [f.kind for f in find_credentials("Authorization: Bearer " + jwt)] == ["JWT"]


def test_a_private_key_with_armour_headers_is_one_finding():
    body = "\n".join(base64.b64encode(random.Random(3).randbytes(48)).decode() for _ in range(4))
    text = (
        "-----BEGIN RSA " + "PRIVATE KEY-----\n"
        "Proc-Type: 4,ENCRYPTED\nDEK-Info: AES-128-CBC,0123456789ABCDEF\n\n"
        f"{body}\n-----END RSA PRIVATE KEY-----\nafter"
    )
    redacted, findings = redact_credentials(text)
    assert [f.kind for f in findings] == ["private key block"]
    assert redacted == redaction_marker("private key block") + "\nafter"


def test_a_private_key_cut_off_before_its_end_line_is_still_found():
    text = "\n".join(_pem("EC " + "PRIVATE").splitlines()[:4])
    assert [f.kind for f in find_credentials(text)] == ["private key block"]


def test_several_values_are_all_found_in_order():
    gh, aws = SAMPLES[5][1], SAMPLES[8][1]
    findings = find_credentials(f"first {gh}\nsecond {aws}")
    assert [(f.kind, f.line, f.column) for f in findings] == [
        ("GitHub token", 1, 7), ("AWS access key ID", 2, 8),
    ]


# ── Nothing reports a value ──────────────────────────────────────────────────


def test_a_finding_holds_no_part_of_the_value():
    sample = SAMPLES[5][1]
    (finding,) = find_credentials(sample)
    assert isinstance(finding, CredentialFinding)
    for rendered in (repr(finding), str(finding), finding.describe()):
        assert sample not in rendered
        assert sample[4:12] not in rendered


def test_the_refusal_names_kind_and_position_and_never_the_value():
    sample = SAMPLES[2][1]
    text = f"line one\nkey: {sample}"
    refusal = credential_refusal(("content", f) for f in find_credentials(text))
    assert refusal == (
        "credential value refused: content: an Anthropic API key at line 2, column 6. "
        "Memory is committed to git and may be pushed to a remote, so a credential "
        "value is never saved. Remove it, or refer to the credential by name or by "
        "where it is stored, and send again. Nothing was written."
    )
    assert sample[:16] not in refusal


def test_a_refusal_names_five_findings_and_counts_the_rest():
    text = "\n".join(SAMPLES[5][1][:-2] + f"{i:02d}" for i in range(7))
    refusal = credential_refusal(("content", f) for f in find_credentials(text))
    assert refusal.count("GitHub token") == 5
    assert "and 2 more" in refusal


def test_no_findings_no_refusal():
    assert credential_refusal([]) is None
    assert redact_credentials("plain text") == ("plain text", [])


# ── Precision: what must never match ─────────────────────────────────────────


PROSE = [
    "We rotated the API keys after the audit and moved them to the vault.",
    "GitHub classic tokens start with ghp_ and are 40 characters long.",
    "Anthropic keys look like sk-ant-api03-... and live in ANTHROPIC_API_KEY.",
    "export OPENAI_API_KEY=sk-...  # set this in your shell, never in a note",
    "An AWS access key ID begins with AKIA; the secret is 40 base64 characters.",
    "A JWT starts with eyJ because every header is base64 of a JSON object.",
    "Bearer tokens are sent in the Authorization header.",
    "Send `Authorization: Bearer <token>` on every request.",
    'curl -H "Authorization: Bearer $PALINODE_API_TOKEN" http://localhost:6340/list',
    '"headers": {"Authorization": "Bearer ${PALINODE_API_TOKEN}"}',
    "Authorization: Bearer your-api-token-goes-here-please",
    "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
    "Bearer /run/secrets/palinode_api_token_2026",
    "-----BEGIN RSA PRIVATE KEY----- marks where the key file starts.",
    "-----BEGIN OPENSSH PRIVATE KEY-----\n...\n-----END OPENSSH PRIVATE KEY-----",
    "-----BEGIN PRIVATE KEY-----\n<base64 key material>\n-----END PRIVATE KEY-----",
    "-----BEGIN PRIVATE KEY-----\nthe key material follows here as base64 lines until the end\n",
    "-----BEGIN PUBLIC KEY-----\n" + base64.b64encode(random.Random(9).randbytes(64)).decode()
    + "\n-----END PUBLIC KEY-----",
    "-----BEGIN CERTIFICATE-----\n" + base64.b64encode(random.Random(8).randbytes(64)).decode()
    + "\n-----END CERTIFICATE-----",
    "postgres://user:password@localhost:5432/app is the dev database URL.",
    "gh" + "p_" + "x" * 36,
    "gh" + "p_" + "X" * 36,
    "AK" + "IA" + "IOSFODNN7" + "EXAMPLE",
    "aws_secret_access_key = " + "wJalrXUtnFEMI/K7MDENG/" + "bPxRfiCYEXAMPLEKEY",
    "aws_secret_access_key = " + "x" * 40,
    "sk_test_ keys are for the sandbox; use one from the dashboard.",
    "The slug is project-status-2026-12-11 and the branch is feat/m11.",
    "snake_case_identifier_names_like_hf_tokenizer_configuration are fine.",
]


@pytest.mark.parametrize("text", PROSE)
def test_prose_about_credentials_is_not_a_credential(text):
    assert find_credentials(text) == []


def _hash_corpus(count: int) -> list[str]:
    rng = random.Random(2026)
    corpus = []
    for _ in range(count):
        raw = rng.randbytes(32)
        corpus += [
            hashlib.sha1(raw).hexdigest(),
            hashlib.sha256(raw).hexdigest(),
            "sha256:" + hashlib.sha256(raw).hexdigest(),
            "sha256-" + base64.b64encode(hashlib.sha256(raw).digest()).decode(),
            str(uuid.UUID(bytes=raw[:16], version=4)),
            base64.b64encode(raw).decode(),
            base64.urlsafe_b64encode(raw).decode(),
            base64.b64encode(rng.randbytes(96)).decode(),
        ]
    return corpus


def test_hashes_uuids_and_encodings_are_not_credentials():
    corpus = _hash_corpus(2000)
    assert [s for s in corpus if find_credentials(s)] == []
    # Joined, so a value could only appear across a boundary between two of them.
    assert find_credentials(" ".join(corpus)) == []


def test_content_hashes_in_frontmatter_are_not_credentials():
    raw = random.Random(5).randbytes(32)
    text = (
        "---\n"
        f"id: decisions-{hashlib.sha1(raw).hexdigest()[:12]}\n"
        f"content_hash: {hashlib.sha256(raw).hexdigest()}\n"
        f"quote_hash: sha256:{hashlib.sha256(raw[::-1]).hexdigest()}\n"
        f"integrity: sha256-{base64.b64encode(hashlib.sha256(raw).digest()).decode()}\n"
        f"session_id: {uuid.UUID(bytes=raw[:16], version=4)}\n"
        f"commit: {hashlib.sha1(raw[::-1]).hexdigest()}\n"
        f"embedding_digest: {base64.b64encode(raw * 3).decode()}\n"
        "---\n\nWe chose the hybrid ranker.\n"
    )
    assert find_credentials(text) == []


def _repo_text_files() -> list[Path]:
    skip = {".git", ".claude", "node_modules", ".venv", "dist", "build", "__pycache__"}
    files = []
    for path in REPO_ROOT.rglob("*"):
        rel = path.relative_to(REPO_ROOT)
        if skip.intersection(rel.parts) or not path.is_file():
            continue
        if path.suffix == ".md" or (rel.parts[0] == "palinode" and path.suffix == ".py"):
            files.append(path)
    return files


def test_this_repositorys_docs_and_source_hold_no_credential():
    """The docs and the package talk about key formats (auth setup, the log
    redactor, this detector); none of that may read as a credential."""
    files = _repo_text_files()
    assert len(files) > 50
    hits = [
        f"{path.relative_to(REPO_ROOT)}:{f.line} {f.kind}"
        for path in files
        for f in find_credentials(path.read_text(encoding="utf-8", errors="replace"))
    ]
    assert hits == []
