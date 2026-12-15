"""Merge one or two research responses. Evidence text is data; never open URLs or run it."""
import argparse
import datetime
import json
import os
import re
import stat
import sys
from urllib.parse import urlsplit

LEVELS = ("light", "selective", "full")
DIMENSIONS = {"dataset", "metric", "input", "hardware", "precision", "batch"}
FIELDS = {"key", "value", "url", "published", "checked", "locator", "conditions"}
FLAGS = {"critical", "uncertain"}
MAX_BYTES = 1024 * 1024


class EvidenceError(ValueError):
    """Only fixed schema diagnostics and local indices may be displayed."""


def require(valid, error):
    if not valid:
        raise EvidenceError(error)


def text(value, limit=4096):
    require(isinstance(value, str) and 0 < len(value) <= limit, "invalid text size")
    require(value.strip() and value.isprintable(), "empty or unsafe text")
    return value.strip()


def validate_url(url):
    """Restrict evidence to HTTPS DNS names. This does not verify host ownership or content."""
    require(not any(c.isspace() or c in '\\<>"' for c in url), "unsafe URL")
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    require(parsed.scheme == "https" and parsed.netloc.lower() in (host, host + ":443"),
            "expected HTTPS without credentials")
    labels = host.split(".")
    require(len(host) <= 253 and len(labels) >= 2 and re.fullmatch("[a-z]{2,63}", labels[-1]),
            "expected public hostname")
    require(labels[-1] not in {"local", "localhost", "internal", "lan", "home", "invalid",
                               "onion", "test", "corp", "arpa"}, "private hostname")
    for label in labels:
        require(re.fullmatch("[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label), "invalid hostname")


def day(value):
    require(isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value),
            "expected YYYY-MM-DD")
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        raise EvidenceError("invalid date") from None


def validate_claim(raw):
    require(isinstance(raw, dict) and FIELDS <= raw.keys() <= FIELDS | FLAGS, "claim fields")
    claim = {k: text(raw[k]) for k in ("key", "value", "url", "locator")}
    validate_url(claim["url"])
    checked = day(raw["checked"])
    require(checked <= datetime.date.today(), "future source check")
    if raw["published"] is not None:
        require(day(raw["published"]) <= checked, "source published after check")
    claim.update(checked=raw["checked"], published=raw["published"])
    conditions = raw["conditions"]
    require(isinstance(conditions, dict) and (not conditions or conditions.keys() == DIMENSIONS),
            "benchmark requires dataset, metric, input, hardware, precision, batch")
    claim["conditions"] = {k: text(v, 256) for k, v in conditions.items()}
    for flag in sorted(FLAGS):
        require(isinstance(raw.get(flag, False), bool), "invalid review flag")
        claim[flag] = raw.get(flag, False)
    return claim


def collect(results):
    require(isinstance(results, (list, tuple)) and 1 <= len(results) <= 2, "expected 1-2 results")
    claims, questions, limitations = [], [], []
    for index, result in enumerate(results, 1):
        require(isinstance(result, dict) and set(result) == {"question", "claims", "limitations"},
                "result fields")
        questions.append(text(result["question"]))
        limits = result["limitations"]
        require(isinstance(limits, list) and len(limits) <= 32, "invalid limitations")
        limitations.append([text(limit) for limit in limits])
        items = result["claims"]
        require(isinstance(items, list) and 1 <= len(items) <= 64, "expected 1-64 claims")
        for position, item in enumerate(items, 1):
            try:
                claims.append(dict(validate_claim(item), id=len(claims) + 1, result=index))
            except EvidenceError as exc:
                raise EvidenceError(f"result {index}, claim {position}: {exc}") from None
    return claims, questions, limitations


def relations(claims):
    conflicts, duplicates, incomparable = [], [], []
    sources = {}
    for i, claim in enumerate(claims):
        source = urlsplit(claim["url"])
        identity = (source.hostname, source.path or "/", source.query)
        sources.setdefault(identity, []).append(claim["id"])
        for other in claims[:i]:
            pair = [other["id"], claim["id"]]
            a, b = other["conditions"], claim["conditions"]
            same_key = other["key"].casefold() == claim["key"].casefold()
            if a != b and (same_key or (a and b)):
                incomparable.append(pair)
            elif same_key:
                if other["value"] != claim["value"]:
                    conflicts.append(pair)
                else:
                    duplicates.append(pair)
    return dict(conflicts=conflicts, duplicates=duplicates, incomparable=incomparable,
                repeated_sources=[ids for ids in sources.values() if len(ids) > 1])


def merge(level, results):
    """One-based claim IDs retain the source result index for opposite-provider review."""
    require(level in LEVELS, "unsupported review level")
    claims, questions, limitations = collect(results)
    links = relations(claims)
    disputed = {i for pair in links["conflicts"] for i in pair}
    review_ids = []
    for claim in claims:
        target = claim["id"] in disputed or claim["critical"] or claim["uncertain"]
        if level == "full" or (level == "selective" and target):
            review_ids.append(claim["id"])
    return dict(level=level, questions=questions, limitations=limitations, claims=claims,
                review_ids=review_ids, **links)


def unique_keys(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate JSON key")
    return obj


def read_result(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        require(stat.S_ISREG(os.fstat(fd).st_mode), "expected regular file")
        data = stream.read(MAX_BYTES + 1)
    require(len(data) <= MAX_BYTES, "response too large")
    return json.loads(data.decode("utf-8"), object_pairs_hook=unique_keys)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["merge"])
    parser.add_argument("level", choices=LEVELS)
    parser.add_argument("first")
    parser.add_argument("second", nargs="?")
    args = parser.parse_args()
    try:
        results = [read_result(path) for path in (args.first, args.second) if path is not None]
        print(json.dumps(merge(args.level, results), ensure_ascii=False, allow_nan=False))
    except (OSError, ValueError, RecursionError) as error:
        detail = str(error) if isinstance(error, EvidenceError) else type(error).__name__
        print("Invalid evidence:", detail, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
