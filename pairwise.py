"""
Pairwise Test Case Generator for PICT-format model files.

Usage:
    python pairwise.py test.txt --output output.csv
    python pairwise.py test.txt --validate "CQ=A00,IK=JGA"
"""

from __future__ import annotations

import argparse
import csv
import random
import re
import sys
from collections import defaultdict
from dataclasses import dataclass
from typing import Optional


# ---------------------------------------------------------------------------
# Data Classes
# ---------------------------------------------------------------------------

@dataclass
class EqPred:
    """[PARAM] = "VALUE"  or  [PARAM] <> "VALUE" (negated=True)"""
    param: str
    value: str
    negated: bool = False


@dataclass
class LikePred:
    """[PARAM] LIKE "PATTERN"  or  NOT ([PARAM] LIKE "PATTERN") (negated=True)
    NA never matches any LIKE pattern.
    """
    param: str
    pattern: str
    negated: bool = False


@dataclass
class Condition:
    """AND-conjunction of predicates (IF side)."""
    predicates: list


@dataclass
class Consequence:
    """Single predicate (THEN side)."""
    predicate: object


@dataclass
class Constraint:
    condition: Condition
    consequence: Consequence


@dataclass
class PICTModel:
    params: dict       # param_name -> list[str]  (first value is always "NA")
    param_order: list  # insertion order
    constraints: list  # list[Constraint]


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

# Tokeniser regex — order matters
_TOKEN_RE = re.compile(
    r'"[^"]*"'          # quoted string literal
    r'|\[[^\]]+\]'      # [PARAM]
    r'|<>'              # two-char not-equal operator
    r'|[=()*]'          # single-char tokens
    r'|[A-Za-z][A-Za-z0-9_]*'  # keywords: IF THEN AND LIKE NOT
)


def _tokenise(line: str) -> list:
    return _TOKEN_RE.findall(line.rstrip(";"))


def _parse_predicate(tokens: list, pos: int):
    param = tokens[pos][1:-1]  # strip [ ]
    pos += 1
    op = tokens[pos].upper()
    pos += 1
    val = tokens[pos][1:-1]    # strip " "
    pos += 1

    if op == "LIKE":
        return LikePred(param=param, pattern=val, negated=False), pos
    elif op == "<>":
        return EqPred(param=param, value=val, negated=True), pos
    else:  # "="
        return EqPred(param=param, value=val, negated=False), pos


def _parse_consequence(tokens: list, pos: int):
    """Parse the THEN side: either a predicate or NOT ( predicate )."""
    if pos < len(tokens) and tokens[pos].upper() == "NOT":
        pos += 1  # skip NOT
        assert tokens[pos] == "(", f"Expected '(' after NOT, got {tokens[pos]!r}"
        pos += 1
        pred, pos = _parse_predicate(tokens, pos)
        assert tokens[pos] == ")", f"Expected ')' after NOT predicate, got {tokens[pos]!r}"
        pos += 1
        pred.negated = True
        return Consequence(pred), pos
    else:
        pred, pos = _parse_predicate(tokens, pos)
        return Consequence(pred), pos


def _parse_condition(tokens: list, pos: int):
    """Parse the IF side: predicate (AND predicate)*"""
    preds = []
    pred, pos = _parse_predicate(tokens, pos)
    preds.append(pred)
    while pos < len(tokens) and tokens[pos].upper() == "AND":
        pos += 1
        pred, pos = _parse_predicate(tokens, pos)
        preds.append(pred)
    return Condition(preds), pos


def _parse_constraint(tokens: list) -> Optional[Constraint]:
    if not tokens or tokens[0].upper() != "IF":
        return None
    pos = 1
    condition, pos = _parse_condition(tokens, pos)
    if pos >= len(tokens) or tokens[pos].upper() != "THEN":
        raise ValueError(f"Expected THEN at pos {pos}, got {tokens[pos:]!r}")
    pos += 1
    consequence, pos = _parse_consequence(tokens, pos)
    return Constraint(condition, consequence)


def parse_pict_file(path: str) -> PICTModel:
    with open(path, encoding="utf-8") as f:
        lines = f.readlines()

    param_lines = []
    constraint_lines = []
    in_constraints = False

    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.upper().startswith("IF "):
            in_constraints = True
        if in_constraints:
            constraint_lines.append(stripped)
        else:
            param_lines.append(stripped)

    # Parse parameters
    params: dict = {}
    param_order: list = []
    for line in param_lines:
        name, _, rest = line.partition(":")
        name = name.strip()
        values = [v.strip() for v in rest.split(",") if v.strip()]
        params[name] = values
        param_order.append(name)

    # Parse constraints
    constraints: list = []
    for line in constraint_lines:
        tokens = _tokenise(line)
        if not tokens:
            continue
        try:
            c = _parse_constraint(tokens)
            if c:
                constraints.append(c)
        except Exception as e:
            print(f"Warning: could not parse constraint: {line!r} ({e})",
                  file=sys.stderr)

    return PICTModel(params=params, param_order=param_order,
                     constraints=constraints)


# ---------------------------------------------------------------------------
# Evaluator
# ---------------------------------------------------------------------------

def _like_matches(value: str, pattern: str) -> bool:
    """LIKE matching: NA never matches any pattern."""
    if value == "NA":
        return False
    if pattern == "*":
        return True
    if pattern.endswith("*") and not pattern.startswith("*"):
        return value.startswith(pattern[:-1])
    if pattern.startswith("*") and not pattern.endswith("*"):
        return value.endswith(pattern[1:])
    if pattern.startswith("*") and pattern.endswith("*"):
        return pattern[1:-1] in value
    return value == pattern


def _eval_pred(pred, row: dict) -> bool:
    val = row.get(pred.param, "NA")
    if isinstance(pred, EqPred):
        result = val == pred.value
        return not result if pred.negated else result
    else:  # LikePred
        result = _like_matches(val, pred.pattern)
        return not result if pred.negated else result


def _constraint_satisfied(c: Constraint, row: dict) -> bool:
    """True if constraint is satisfied."""
    if not all(_eval_pred(p, row) for p in c.condition.predicates):
        return True  # condition doesn't fire → vacuously satisfied
    return _eval_pred(c.consequence.predicate, row)


def _all_satisfied(constraints: list, row: dict) -> bool:
    return all(_constraint_satisfied(c, row) for c in constraints)


def _build_constraint_index(constraints: list) -> dict:
    """Maps each param name to the constraints that reference it."""
    idx: dict = defaultdict(list)
    for c in constraints:
        referenced = set()
        for p in c.condition.predicates:
            referenced.add(p.param)
        referenced.add(c.consequence.predicate.param)
        for param in referenced:
            idx[param].append(c)
    return idx


# ---------------------------------------------------------------------------
# Pairwise Generator
# ---------------------------------------------------------------------------

def _canonical_pair(p1: str, v1: str, p2: str, v2: str,
                    param_idx: dict) -> tuple:
    """Return (p1,v1,p2,v2) with p1-index < p2-index."""
    if param_idx[p1] < param_idx[p2]:
        return (p1, v1, p2, v2)
    return (p2, v2, p1, v1)


def _build_pair_universe(model: PICTModel, constraints: list) -> set:
    """All (p1,v1,p2,v2) pairs valid when tested with all others as NA."""
    universe = set()
    param_order = model.param_order
    n = len(param_order)
    base_row = {p: "NA" for p in param_order}

    for i in range(n):
        for j in range(i + 1, n):
            pi, pj = param_order[i], param_order[j]
            for vi in model.params[pi]:
                for vj in model.params[pj]:
                    row = dict(base_row)
                    row[pi] = vi
                    row[pj] = vj
                    if _all_satisfied(constraints, row):
                        universe.add((pi, vi, pj, vj))

    return universe


def _pick_seed(uncovered: set, value_freq: dict) -> tuple:
    """Pick the pair containing the rarest value (prevents starvation)."""
    return min(
        uncovered,
        key=lambda pair: min(
            value_freq.get((pair[0], pair[1]), 0),
            value_freq.get((pair[2], pair[3]), 0),
        ),
    )


def _update_value_freq(uncovered: set) -> dict:
    freq: dict = defaultdict(int)
    for p1, v1, p2, v2 in uncovered:
        freq[(p1, v1)] += 1
        freq[(p2, v2)] += 1
    return freq


def _get_covered_by_row(row: dict, all_pairs: set, param_idx: dict) -> set:
    """Return all pairs from all_pairs covered by this row."""
    params = list(row.keys())
    covered = set()
    n = len(params)
    for i in range(n):
        for j in range(i + 1, n):
            pi, pj = params[i], params[j]
            pair = _canonical_pair(pi, row[pi], pj, row[pj], param_idx)
            if pair in all_pairs:
                covered.add(pair)
    return covered


def _score_assignment(param: str, val: str,
                       current_row: dict,
                       value_to_pairs: dict,
                       uncovered: set) -> int:
    """Count new uncovered pairs this (param=val) assignment would cover."""
    candidate_pairs = value_to_pairs.get((param, val), set())
    score = 0
    for pair in candidate_pairs:
        if pair not in uncovered:
            continue
        p1, v1, p2, v2 = pair
        other_p = p2 if p1 == param else p1
        other_v = v2 if p1 == param else v1
        if current_row.get(other_p) == other_v:
            score += 1
    return score


def _build_row(seed_pair: tuple,
               model: PICTModel,
               constraint_idx: dict,
               value_to_pairs: dict,
               uncovered: set,
               max_non_na: int) -> dict:
    """Greedily build one test case row starting from seed_pair."""
    param_order = model.param_order
    p1s, v1s, p2s, v2s = seed_pair

    row: dict = {p: None for p in param_order}
    row[p1s] = v1s
    row[p2s] = v2s
    non_na_count = (0 if v1s == "NA" else 1) + (0 if v2s == "NA" else 1)
    assigned = {p1s, p2s}

    unassigned = [p for p in param_order if p not in assigned]

    for param in unassigned:
        if non_na_count >= max_non_na:
            candidate_values = ["NA"]
        else:
            # Values that appear in at least one uncovered pair
            active = [v for v in model.params[param]
                      if value_to_pairs.get((param, v), set()) & uncovered]
            if "NA" not in active:
                active.append("NA")
            candidate_values = active

        best_val = "NA"
        best_score = -1

        for val in candidate_values:
            row[param] = val
            full_row = {p: (row[p] if row[p] is not None else "NA")
                        for p in param_order}

            relevant = constraint_idx.get(param, [])
            if not all(_constraint_satisfied(c, full_row) for c in relevant):
                row[param] = None
                continue

            score = _score_assignment(param, val, row, value_to_pairs, uncovered)
            # Score * 2 + non-NA bonus: prefer non-NA when scores are equal
            effective = score * 2 + (0 if val == "NA" else 1)
            if effective > best_score:
                best_score = effective
                best_val = val

        row[param] = best_val
        if best_val != "NA":
            non_na_count += 1
        assigned.add(param)

    # Replace remaining None with NA
    for p in param_order:
        if row[p] is None:
            row[p] = "NA"

    return row


def generate_pairwise(model: PICTModel,
                       max_non_na: int = 20,
                       quiet: bool = False) -> list:
    """Generate all pairwise test cases satisfying constraints."""
    constraints = model.constraints
    param_order = model.param_order
    param_idx = {p: i for i, p in enumerate(param_order)}

    constraint_idx = _build_constraint_index(constraints)

    if not quiet:
        print("Building pair universe...", file=sys.stderr)
    all_pairs = _build_pair_universe(model, constraints)
    uncovered = set(all_pairs)

    if not quiet:
        print(f"Total valid pairs: {len(all_pairs)}", file=sys.stderr)

    # Inverted index: (param, val) -> set of pairs containing that value
    value_to_pairs: dict = defaultdict(set)
    for pair in all_pairs:
        p1, v1, p2, v2 = pair
        value_to_pairs[(p1, v1)].add(pair)
        value_to_pairs[(p2, v2)].add(pair)

    test_cases = []
    skipped = set()

    while uncovered:
        # Filter out already-skipped pairs
        available = uncovered - skipped
        if not available:
            break

        value_freq = _update_value_freq(available)
        seed = _pick_seed(available, value_freq)

        row = _build_row(
            seed_pair=seed,
            model=model,
            constraint_idx=constraint_idx,
            value_to_pairs=value_to_pairs,
            uncovered=uncovered,
            max_non_na=max_non_na,
        )

        # Full constraint check
        if not _all_satisfied(constraints, row):
            skipped.add(seed)
            uncovered.discard(seed)
            if not quiet:
                print(f"Warning: pair {seed} is infeasible, skipping.",
                      file=sys.stderr)
            continue

        newly_covered = _get_covered_by_row(row, uncovered, param_idx)
        if not newly_covered:
            skipped.add(seed)
            uncovered.discard(seed)
            continue

        uncovered -= newly_covered
        test_cases.append(row)

        if not quiet and len(test_cases) % 20 == 0:
            print(f"  {len(test_cases)} rows, {len(uncovered)} pairs remaining...",
                  file=sys.stderr)

    if not quiet:
        print(f"Done: {len(test_cases)} test cases generated.", file=sys.stderr)

    return test_cases


# ---------------------------------------------------------------------------
# Validation Mode
# ---------------------------------------------------------------------------

def validate(test_cases: list, query: dict) -> dict:
    """Check if a specific combination appears in test_cases."""
    result = {
        "query": query,
        "all_covered": False,
        "matching_rows": [],
        "pairwise_coverage": {},
        "individual_coverage": {},
    }

    for p, v in query.items():
        rows_with = [i for i, row in enumerate(test_cases) if row.get(p) == v]
        result["individual_coverage"][(p, v)] = rows_with

    for i, row in enumerate(test_cases):
        if all(row.get(p) == v for p, v in query.items()):
            result["all_covered"] = True
            result["matching_rows"].append(i)

    qlist = list(query.items())
    for i in range(len(qlist)):
        for j in range(i + 1, len(qlist)):
            p1, v1 = qlist[i]
            p2, v2 = qlist[j]
            covered = any(
                row.get(p1) == v1 and row.get(p2) == v2
                for row in test_cases
            )
            result["pairwise_coverage"][(p1, v1, p2, v2)] = covered

    return result


def _print_validation_result(result: dict, constraints: list) -> None:
    query = result["query"]
    print("\n=== Validation Mode ===")
    print(f"Query: {', '.join(f'{p}={v}' for p, v in query.items())}")

    print("\n[Individual value coverage]")
    for (p, v), rows in result["individual_coverage"].items():
        if rows:
            display = rows[:5]
            suffix = "..." if len(rows) > 5 else ""
            status = f"FOUND (rows: {display}{suffix}, total: {len(rows)})"
        else:
            status = "NOT FOUND"
        print(f"  {p}={v}: {status}")

    if result["pairwise_coverage"]:
        print("\n[Pairwise coverage within query]")
        for (p1, v1, p2, v2), covered in result["pairwise_coverage"].items():
            print(f"  ({p1}={v1}, {p2}={v2}): {'FOUND' if covered else 'NOT FOUND'}")

    print("\n[Full combination in single row]")
    if result["all_covered"]:
        print(f"  FOUND in rows: {result['matching_rows']}")
    else:
        print("  NOT FOUND")
        # Diagnose: find constraints that fire on the query values
        full_row = dict(query)
        violated = []
        for c in constraints:
            cond_params = {p.param for p in c.condition.predicates}
            if cond_params <= set(query.keys()):
                if all(_eval_pred(p, full_row) for p in c.condition.predicates):
                    if not _eval_pred(c.consequence.predicate, full_row):
                        violated.append(c)
        if violated:
            print("\n[Constraints violated by query]")
            for c in violated:
                cons_pred = c.consequence.predicate
                cond_desc = " AND ".join(
                    f"{p.param}{'<>' if isinstance(p, EqPred) and p.negated else '='}{p.value if isinstance(p, EqPred) else p.pattern}"
                    for p in c.condition.predicates
                )
                neg = "NOT " if cons_pred.negated else ""
                val = cons_pred.value if isinstance(cons_pred, EqPred) else cons_pred.pattern
                print(f"  IF {cond_desc} THEN {neg}{cons_pred.param}={val}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _parse_query(s: str) -> dict:
    result = {}
    for part in s.split(","):
        k, _, v = part.strip().partition("=")
        result[k.strip()] = v.strip()
    return result


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Pairwise test case generator for PICT model files"
    )
    ap.add_argument("model_file", help="PICT format model file (e.g. test.txt)")
    ap.add_argument("--output", "-o", default="-",
                    help="Output CSV file (default: stdout)")
    ap.add_argument("--max-non-na", type=int, default=20, metavar="N",
                    help="Max non-NA values per test case row (default: 20)")
    ap.add_argument("--seed", type=int, default=42,
                    help="Random seed for reproducibility (default: 42)")
    ap.add_argument("--validate", metavar="QUERY",
                    help='Validation mode. QUERY format: "P1=V1,P2=V2,..."')
    ap.add_argument("--quiet", action="store_true",
                    help="Suppress progress output")
    args = ap.parse_args()

    random.seed(args.seed)

    model = parse_pict_file(args.model_file)

    if not args.quiet:
        print(f"Loaded model: {len(model.param_order)} params, "
              f"{len(model.constraints)} constraints.", file=sys.stderr)

    test_cases = generate_pairwise(model, args.max_non_na, quiet=args.quiet)

    # Validation mode
    if args.validate:
        query = _parse_query(args.validate)
        result = validate(test_cases, query)
        _print_validation_result(result, model.constraints)

    # Write CSV
    if args.output == "-":
        out = sys.stdout
        close_out = False
    else:
        out = open(args.output, "w", newline="", encoding="utf-8")
        close_out = True

    try:
        writer = csv.DictWriter(out, fieldnames=model.param_order)
        writer.writeheader()
        writer.writerows(test_cases)
    finally:
        if close_out:
            out.close()

    if args.output != "-" and not args.quiet:
        print(f"Written {len(test_cases)} test cases to {args.output}",
              file=sys.stderr)


if __name__ == "__main__":
    main()
