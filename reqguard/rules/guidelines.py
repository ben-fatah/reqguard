"""Company-guideline rules (G1-G4). Pure functions, no I/O.

Every company writes its requirement guidelines differently, so most of a guideline
document is read by the Guidelines agent (AI, advisory). The lines below follow a few
common, unambiguous forms; those are turned into deterministic checks so the same SRS
and the same guidelines always give the same rule findings (ADR-002, ADR-006).

A checkable guideline line names its terms in quotes:

    G1  forbidden term     Do not use "user-friendly", "fast" or "etc".
    G2  required term      Every requirement must use "shall".
    G3  word limit         A requirement must be at most 30 words.
    G4  required opening   Each requirement must start with "The system".

Lines that do not match one of these forms are left to the AI agent.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..models import Finding, Requirement
from .common import find_terms, span_of

# "term", “term” or 'term' (a single quote only when it is not an apostrophe inside a word)
_QUOTED = re.compile(r"\"([^\"\n]{1,60})\"|“([^”\n]{1,60})”|(?<![A-Za-z])'([^'\n]{1,60})'(?![A-Za-z])")
_FORBID = re.compile(r"\b(do not use|don't use|must not (?:use|contain|include)|shall not (?:use|contain)|"
                     r"never use|avoid|forbidden|prohibited|not allowed|banned)\b", re.IGNORECASE)
_START = re.compile(r"\b(start|starts|begin|begins|open|opens) with\b", re.IGNORECASE)
_REQUIRE = re.compile(r"\b(must|shall|should always|always) (?:use|contain|include)\b|\buse the (?:word|keyword|term)\b",
                      re.IGNORECASE)
_LIMIT = re.compile(r"\b(?:at most|no more than|not more than|maximum of|max\.?|not exceed|up to|fewer than)\s+"
                    r"(\d{1,3})\s+words\b", re.IGNORECASE)
_NUMBERING = re.compile(r"^(?:\d+|[A-Za-z])[.)]\s+")
_WORD = re.compile(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*")


@dataclass(frozen=True)
class GuidelineRule:
    rule_id: str          # G1..G4
    line: int             # 1-based line in the guideline document
    quote: str            # the guideline line, trimmed, for the finding text
    terms: tuple[str, ...] = ()
    limit: int = 0

    def describe(self) -> str:
        if self.rule_id == "G1":
            return "Forbidden: " + ", ".join(f'"{t}"' for t in self.terms)
        if self.rule_id == "G2":
            return "Must use: " + " or ".join(f'"{t}"' for t in self.terms)
        if self.rule_id == "G3":
            return f"At most {self.limit} words"
        return "Must start with: " + " or ".join(f'"{t}"' for t in self.terms)


def parse(guidelines: str) -> list[GuidelineRule]:
    """Turn the checkable lines of a guideline document into rules, in document order."""
    rules: list[GuidelineRule] = []
    for n, raw in enumerate((guidelines or "").splitlines(), start=1):
        line = _NUMBERING.sub("", raw.strip().lstrip("-*•").strip())
        if not line:
            continue
        quote = line if len(line) <= 160 else line[:157] + "..."
        found = ("".join(groups).strip() for groups in _QUOTED.findall(line))
        terms = tuple(dict.fromkeys(t for t in found if t))
        limit = _LIMIT.search(line)
        if limit and int(limit.group(1)) > 0:
            rules.append(GuidelineRule("G3", n, quote, limit=int(limit.group(1))))
        if not terms:
            continue
        if _FORBID.search(line):
            rules.append(GuidelineRule("G1", n, quote, terms))
        elif _START.search(line):
            rules.append(GuidelineRule("G4", n, quote, terms))
        elif _REQUIRE.search(line):
            rules.append(GuidelineRule("G2", n, quote, terms))
    return rules


def word_count(text: str) -> int:
    return len(_WORD.findall(text))


def _lines(rules: list[GuidelineRule]) -> str:
    return "; ".join(f"line {g.line} (“{g.quote}”)" for g in rules)


def _quoted(terms) -> str:
    return " or ".join(f'"{t}"' for t in dict.fromkeys(terms))


def check(requirements: list[Requirement], guidelines: str) -> list[Finding]:
    """At most one finding per requirement and rule id; several guideline lines of one kind are merged."""
    rules = parse(guidelines)
    by_id = {rid: [g for g in rules if g.rule_id == rid] for rid in ("G1", "G2", "G3", "G4")}
    out: list[Finding] = []
    for r in requirements:
        hits, broken = [], []
        for g in by_id["G1"]:
            h = find_terms(r.text, g.terms)
            if h:
                hits += h
                broken.append(g)
        if broken:
            hits.sort()
            used = ", ".join(dict.fromkeys(f'"{h[2].lower()}"' for h in hits))
            out.append(Finding(r.id, "guidelines", "rule", "medium",
                               f"Uses the forbidden term {used}, against company guideline {_lines(broken)}.",
                               "G1", span=span_of(hits)))

        broken = [g for g in by_id["G2"] if not find_terms(r.text, g.terms)]
        if broken:
            need = _quoted(t for g in broken for t in g.terms)
            out.append(Finding(r.id, "guidelines", "rule", "medium",
                               f"Does not use the required term {need}, against company guideline "
                               f"{_lines(broken)}.", "G2"))

        n = word_count(r.text)
        broken = [g for g in by_id["G3"] if n > g.limit]
        if broken:
            limit = min(g.limit for g in broken)
            out.append(Finding(r.id, "guidelines", "rule", "low",
                               f"Has {n} words; the limit is {limit}, set by company guideline "
                               f"{_lines(broken)}.", "G3"))

        broken = [g for g in by_id["G4"] if not any(r.text.lower().startswith(t.lower()) for t in g.terms)]
        if broken:
            need = _quoted(t for g in broken for t in g.terms)
            out.append(Finding(r.id, "guidelines", "rule", "medium",
                               f"Does not start with {need}, against company guideline {_lines(broken)}.", "G4"))
    return out
