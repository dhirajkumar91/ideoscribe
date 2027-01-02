"""Turn the small LaTeX subset that writers use for equations into styled text runs.

Exports have no TeX engine, so ``H(W) = -\\sum_{w \\in V} p(w) \\log_2 p(w)`` becomes runs of plain
Unicode text marked as italic / subscript / superscript, which both the PDF (HTML) and DOCX
renderers can typeset. Unknown commands degrade to their name instead of failing.
"""

from __future__ import annotations

import re

Run = tuple[str, frozenset[str]]

SYMBOLS: dict[str, str] = {
    # Greek
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε", "zeta": "ζ",
    "eta": "η", "theta": "θ", "vartheta": "ϑ", "iota": "ι", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν",
    "xi": "ξ", "pi": "π", "rho": "ρ", "sigma": "σ", "tau": "τ", "upsilon": "υ", "phi": "φ", "varphi": "φ",
    "chi": "χ", "psi": "ψ", "omega": "ω", "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ",
    "Pi": "Π", "Sigma": "Σ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
    # operators and relations
    "sum": "Σ", "prod": "∏", "int": "∫", "oint": "∮", "partial": "∂", "nabla": "∇", "infty": "∞",
    "cdot": "·", "times": "×", "div": "÷", "pm": "±", "mp": "∓", "ast": "∗", "circ": "∘", "star": "⋆",
    "leq": "≤", "le": "≤", "geq": "≥", "ge": "≥", "neq": "≠", "ne": "≠", "approx": "≈", "equiv": "≡",
    "sim": "∼", "simeq": "≃", "propto": "∝", "ll": "≪", "gg": "≫", "in": "∈", "notin": "∉", "ni": "∋",
    "subset": "⊂", "subseteq": "⊆", "supset": "⊃", "cup": "∪", "cap": "∩", "emptyset": "∅", "forall": "∀",
    "exists": "∃", "neg": "¬", "land": "∧", "lor": "∨", "wedge": "∧", "vee": "∨", "oplus": "⊕", "otimes": "⊗",
    "to": "→", "rightarrow": "→", "leftarrow": "←", "Rightarrow": "⇒", "Leftarrow": "⇐", "leftrightarrow": "↔",
    "Leftrightarrow": "⇔", "mapsto": "↦", "uparrow": "↑", "downarrow": "↓",
    "ldots": "…", "cdots": "⋯", "dots": "…", "vdots": "⋮", "prime": "′", "|": "‖", "Vert": "‖", "mid": "|",
    "vert": "|", "langle": "⟨", "rangle": "⟩", "lfloor": "⌊", "rfloor": "⌋", "lceil": "⌈", "rceil": "⌉",
    "{": "{", "}": "}", "_": "_", "%": "%", "#": "#", "&": "&", "$": "$",
    # spacing
    ",": " ", ";": " ", ":": " ", "!": "", "quad": "  ", "qquad": "   ", " ": " ",
}
FUNCTIONS = {
    "log", "ln", "exp", "max", "min", "arg", "argmax", "argmin", "sin", "cos", "tan", "tanh", "sigmoid",
    "softmax", "sup", "inf", "lim", "det", "dim", "deg", "mod", "Pr", "var", "Var", "Cov", "sgn", "relu",
}
_SCRIPT = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "𝒜ℬ𝒞𝒟ℰℱ𝒢ℋℐ𝒥𝒦ℒℳ𝒩𝒪𝒫𝒬ℛ𝒮𝒯𝒰𝒱𝒲𝒳𝒴𝒵"))
_BLACKBOARD = {"R": "ℝ", "N": "ℕ", "Z": "ℤ", "Q": "ℚ", "C": "ℂ", "E": "𝔼", "P": "ℙ", "1": "𝟙"}
_ACCENTS = {"hat": "\u0302", "widehat": "\u0302", "bar": "\u0304", "overline": "\u0304", "tilde": "\u0303",
            "widetilde": "\u0303", "vec": "\u20d7", "dot": "\u0307", "ddot": "\u0308"}
_TEXTLIKE = {"text", "mathrm", "textrm", "operatorname", "textit", "mathit", "mathbf", "boldsymbol", "mathsf",
             "textbf", "mathtt", "texttt", "bm"}
_DROP = {"left", "right", "big", "Big", "bigg", "Bigg", "bigl", "bigr", "Bigl", "Bigr", "displaystyle",
         "textstyle", "limits", "nolimits", "label", "nonumber", "notag", "tag"}

# (text, position, upright) — position is "" / "sub" / "sup".
_Tok = tuple[str, str, bool]


class _Parser:
    def __init__(self, src: str) -> None:
        self.s = src
        self.i = 0

    def _command(self) -> str:
        self.i += 1  # backslash
        if self.i >= len(self.s):
            return ""
        if not self.s[self.i].isalpha():
            ch = self.s[self.i]
            self.i += 1
            return ch
        start = self.i
        while self.i < len(self.s) and self.s[self.i].isalpha():
            self.i += 1
        return self.s[start:self.i]

    def _raw_group(self) -> str:
        """The next argument as raw source: {...} or a single token."""
        while self.i < len(self.s) and self.s[self.i] == " ":
            self.i += 1
        if self.i >= len(self.s):
            return ""
        if self.s[self.i] == "{":
            depth, start = 0, self.i
            while self.i < len(self.s):
                if self.s[self.i] == "{":
                    depth += 1
                elif self.s[self.i] == "}":
                    depth -= 1
                    if depth == 0:
                        self.i += 1
                        return self.s[start + 1 : self.i - 1]
                self.i += 1
            return self.s[start + 1 :]
        if self.s[self.i] == "\\":
            start = self.i
            self._command()
            return self.s[start:self.i]
        ch = self.s[self.i]
        self.i += 1
        return ch

    def parse(self, pos: str = "", upright: bool = False) -> list[_Tok]:
        out: list[_Tok] = []
        while self.i < len(self.s):
            ch = self.s[self.i]
            if ch == "\\":
                if self.s.startswith("\\\\", self.i):
                    self.i += 2
                    out.append(("  ", pos, True))
                    continue
                name = self._command()
                out.extend(self._apply(name, pos, upright))
            elif ch in "^_":
                self.i += 1
                inner = self._raw_group()
                sub_pos = pos or ("sup" if ch == "^" else "sub")
                out.extend(_Parser(inner).parse(sub_pos, upright))
            elif ch == "{":
                inner = self._raw_group()
                out.extend(_Parser(inner).parse(pos, upright))
            elif ch == "}":
                self.i += 1
            elif ch == "&":
                self.i += 1
                out.append((" ", pos, True))
            elif ch == "~":
                self.i += 1
                out.append((" ", pos, True))
            else:
                self.i += 1
                out.append((ch, pos, upright))
        return out

    def _apply(self, name: str, pos: str, upright: bool) -> list[_Tok]:
        if name in _DROP:
            if name in {"label", "tag"}:
                self._raw_group()
            if name in {"left", "right"} and self.s[self.i : self.i + 1] == ".":
                self.i += 1
            return []
        if name in {"frac", "dfrac", "tfrac"}:
            num, den = self._raw_group(), self._raw_group()
            return [*_wrap(_Parser(num).parse(pos, upright), pos), ("/", pos, True), *_wrap(_Parser(den).parse(pos, upright), pos)]
        if name == "sqrt":
            arg = self._raw_group()
            return [("√(", pos, True), *_Parser(arg).parse(pos, upright), (")", pos, True)]
        if name in _TEXTLIKE:
            arg = self._raw_group()
            keep_upright = name not in {"textit", "mathit"}
            return _Parser(arg).parse(pos, keep_upright)
        if name == "mathcal" or name == "mathscr":
            arg = self._raw_group()
            return [("".join(_SCRIPT.get(c, c) for c in arg), pos, True)]
        if name == "mathbb":
            arg = self._raw_group()
            return [("".join(_BLACKBOARD.get(c, c) for c in arg), pos, True)]
        if name in _ACCENTS:
            arg = _Parser(self._raw_group()).parse(pos, upright)
            if arg:
                text, p, u = arg[-1]
                arg[-1] = (text + _ACCENTS[name], p, u)
            return arg
        if name in FUNCTIONS:
            return [(name, pos, True)]
        if name in SYMBOLS:
            return [(SYMBOLS[name], pos, True)]
        return [(name, pos, True)]


def _wrap(toks: list[_Tok], pos: str) -> list[_Tok]:
    text = "".join(t[0] for t in toks).strip()
    if len(text) <= 1 or re.fullmatch(r"[\w.′\u0300-\u036f]+", text):
        return toks
    return [("(", pos, True), *toks, (")", pos, True)]


def _italicize(toks: list[_Tok]) -> list[Run]:
    """Math italic for single-letter variables; function names, numbers and text stay upright."""
    runs: list[Run] = []
    for text, pos, upright in toks:
        base = {pos} if pos else set()
        if upright:
            runs.append((text, frozenset(base)))
            continue
        for part in re.split(r"([A-Za-z]+)", text):
            if not part:
                continue
            part = part.replace("-", "−")  # typographic minus in formulas
            italic = part.isalpha() and part.isascii() and (len(part) == 1 or part not in FUNCTIONS) and len(part) <= 2
            runs.append((part, frozenset(base | ({"i"} if italic else set()))))
    return _merge(runs)


def _merge(runs: list[Run]) -> list[Run]:
    merged: list[Run] = []
    for text, flags in runs:
        if merged and merged[-1][1] == flags:
            merged[-1] = (merged[-1][0] + text, flags)
        else:
            merged.append((text, flags))
    return merged


def math_runs(latex: str) -> list[Run]:
    """Styled runs for one formula. Spacing around binary operators is normalised."""
    src = (latex or "").strip()
    src = re.sub(r"\\begin\{[a-z*]+\}|\\end\{[a-z*]+\}", "", src)
    toks = _Parser(src).parse()
    runs = _italicize(toks)
    spaced: list[Run] = []
    for text, flags in runs:
        if not flags & {"sub", "sup"}:
            text = re.sub(r"\s*([=<>≤≥≈≠∈→∝±×+])\s*", r" \1 ", text)
            text = re.sub(r"\s{2,}", " ", text)
        spaced.append((text, flags))
    while spaced and not spaced[0][0].strip():
        spaced.pop(0)
    if spaced:
        spaced[0] = (spaced[0][0].lstrip(), spaced[0][1])
        spaced[-1] = (spaced[-1][0].rstrip(), spaced[-1][1])
    return [r for r in spaced if r[0]]


def math_plain(latex: str) -> str:
    """Single-string fallback (e.g. Markdown export)."""
    out = []
    for text, flags in math_runs(latex):
        if "sub" in flags:
            out.append(f"_{text}" if len(text) == 1 else f"_({text})")
        elif "sup" in flags:
            out.append(f"^{text}" if len(text) == 1 else f"^({text})")
        else:
            out.append(text)
    return "".join(out)
