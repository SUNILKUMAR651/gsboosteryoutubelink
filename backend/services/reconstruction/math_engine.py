from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional

import sympy as sp
from sympy.parsing.sympy_parser import (
    implicit_multiplication_application,
    parse_expr,
    standard_transformations,
)

TRANSFORMS = standard_transformations + (implicit_multiplication_application,)

FRACTION_RE = re.compile(r"(?<![A-Za-z0-9_\\])(\d+|[A-Za-z])\s*/\s*(\d+|[A-Za-z])(?![A-Za-z0-9_])")
SQRT_RE = re.compile(r"(?:√|sqrt)\s*\(([^)]+)\)")
SQRT_SIMPLE_RE = re.compile(r"√\s*([A-Za-z0-9]+)")
SUPERSCRIPT_MAP = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")
UNICODE_REPLACEMENTS = {
    "×": r" \times ",
    "÷": r" \div ",
    "≤": r" \le ",
    "≥": r" \ge ",
    "≠": r" \neq ",
    "≈": r" \approx ",
    "⇒": r" \Rightarrow ",
    "→": r" \rightarrow ",
    "∴": r" \therefore ",
    "∵": r" \because ",
    "±": r" \pm ",
    "∞": r" \infty ",
    "π": r"\pi ",
    "θ": r"\theta ",
    "α": r"\alpha ",
    "β": r"\beta ",
    "γ": r"\gamma ",
    "Δ": r"\Delta ",
    "δ": r"\delta ",
    "∑": r"\sum ",
    "∫": r"\int ",
    "−": "-",
    "–": "-",
}


@dataclass
class MathAnalysisResult:
    latex: str
    is_equation: bool
    sympy_status: str  # verified, warning, unchecked
    sympy_warning: Optional[str] = None


def convert_to_latex(raw_text: str) -> str:
    """Convert extracted math text into clean KaTeX-compatible LaTeX while preserving original steps."""
    text = raw_text.strip()
    if not text:
        return ""

    # Replace superscript unicode digits like x² -> x^2
    out = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch in "⁰¹²³⁴⁵⁶⁷⁸⁹":
            sup_run = []
            while i < len(text) and text[i] in "⁰¹²³⁴⁵⁶⁷⁸⁹":
                sup_run.append(text[i].translate(SUPERSCRIPT_MAP))
                i += 1
            out.append(f"^{{{''.join(sup_run)}}}")
            continue
        out.append(ch)
        i += 1
    latex = "".join(out)

    latex = SQRT_RE.sub(r"\\sqrt{\1}", latex)
    latex = SQRT_SIMPLE_RE.sub(r"\\sqrt{\1}", latex)
    latex = FRACTION_RE.sub(r"\\frac{\1}{\2}", latex)

    for uni, tex in UNICODE_REPLACEMENTS.items():
        latex = latex.replace(uni, tex)

    latex = re.sub(r"\s{2,}", " ", latex).strip()
    return latex


def _parse_equation_side(expr_str: str) -> Optional[sp.Expr]:
    cleaned = expr_str.strip()
    cleaned = cleaned.replace("−", "-").replace("–", "-").replace("×", "*").replace("÷", "/")
    cleaned = cleaned.replace("^", "**")
    cleaned = re.sub(r"√\s*\(([^)]+)\)", r"sqrt(\1)", cleaned)
    cleaned = re.sub(r"√\s*([A-Za-z0-9]+)", r"sqrt(\1)", cleaned)
    if not cleaned or any(ch in cleaned for ch in ("?", "[", "]", "\\")):
        return None
    try:
        return parse_expr(cleaned, transformations=TRANSFORMS)
    except Exception:
        return None


def _extract_equality(raw_text: str) -> Optional[sp.Eq]:
    # Strip step prefixes like "Step 1:", "(1)", "=>"
    cleaned = re.sub(r"^(?:Step\s*\d+\s*[:.\-]?|\(\d+\)|⇒|=>|∴|Hence|Therefore)\s*", "", raw_text.strip(), flags=re.IGNORECASE)
    if "=" not in cleaned or any(op in cleaned for op in ("<", ">", "≤", "≥", "≠")):
        return None
    parts = cleaned.split("=")
    if len(parts) != 2:
        return None
    lhs = _parse_equation_side(parts[0])
    rhs = _parse_equation_side(parts[1])
    if lhs is None or rhs is None:
        return None
    return sp.Eq(lhs, rhs)


def verify_equation_chain(raw_steps: List[str]) -> List[MathAnalysisResult]:
    """
    Analyze a chronological list of math lines.
    - Converts each step to LaTeX without omitting intermediate steps.
    - Optionally runs SymPy consistency checking between consecutive equalities.
    - Never rewrites or drops teacher steps; emits non-destructive warning when inconsistent.
    """
    results: List[MathAnalysisResult] = []
    prev_eq: Optional[sp.Eq] = None
    prev_solutions: Optional[set] = None

    for step in raw_steps:
        latex = convert_to_latex(step)
        eq = _extract_equality(step)
        if eq is None:
            results.append(MathAnalysisResult(latex=latex, is_equation=("=" in step), sympy_status="unchecked"))
            continue

        status = "verified"
        warning: Optional[str] = None
        free_syms = sorted(eq.free_symbols, key=lambda s: s.name)
        cur_solutions: Optional[set] = None

        if len(free_syms) == 1:
            try:
                sols = sp.solve(eq, free_syms[0])
                cur_solutions = {sp.simplify(s) for s in sols}
                if prev_solutions is not None and prev_eq is not None and eq.free_symbols == prev_eq.free_symbols:
                    if cur_solutions != prev_solutions and not (cur_solutions & prev_solutions):
                        status = "warning"
                        expected_str = ", ".join(str(s) for s in sorted(prev_solutions, key=str))
                        actual_str = ", ".join(str(s) for s in sorted(cur_solutions, key=str))
                        warning = (
                            f"Possible algebraic mismatch vs previous step "
                            f"(previous implies {free_syms[0]} = {expected_str}, current gives {actual_str}). "
                            "Original teacher content preserved."
                        )
            except Exception:
                status = "unchecked"
        elif len(free_syms) == 0:
            try:
                is_true = bool(sp.simplify(eq.lhs - eq.rhs) == 0)
                if not is_true:
                    status = "warning"
                    warning = f"Numerical equality '{step}' appears unequal; original teacher text preserved."
            except Exception:
                status = "unchecked"

        if status == "verified" and cur_solutions is not None:
            prev_solutions = cur_solutions
        elif cur_solutions is not None and prev_solutions is None:
            prev_solutions = cur_solutions
        prev_eq = eq

        results.append(
            MathAnalysisResult(
                latex=latex,
                is_equation=True,
                sympy_status=status,
                sympy_warning=warning,
            )
        )

    return results
