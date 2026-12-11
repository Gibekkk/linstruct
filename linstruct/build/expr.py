"""Parser for Construct 2 expressions -> the runtime's expression node arrays.

Node types (the runtime's numbering):
  0 int  1 float  2 string  3 unary minus  4 +  5 -  6 *  7 /  8 %  9 ^
  10 &  11 |  12 =  13 <>  14 <  15 <=  16 >  17 >=  18 ?:
  19 system expression  20 object expression  21 instance variable
  22 behavior expression  23 event variable

Precedence, lowest first: ?:  |  &  comparisons  + -  * / %  ^  unary -
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

BINOPS = [
    [("|", 11)],
    [("&", 10)],
    [("=", 12), ("<>", 13), ("!=", 13), ("<=", 15), (">=", 17), ("<", 14), (">", 16)],
    [("+", 4), ("-", 5)],
    [("*", 6), ("/", 7), ("%", 8)],
    [("^", 9)],
]

_TOKEN = re.compile(r"""
    (?P<ws>\s+)
  | (?P<id2>\d+[A-Za-z_][A-Za-z0-9_]*)         # object names may start with a digit ("9patch")
  | (?P<num>(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)
  | (?P<str>"(?:[^"]|"")*")
  | (?P<id>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<op><>|!=|<=|>=|[-+*/%^&|=<>?:(),.≠≤≥])
""", re.X)


class ExprError(ValueError):
    pass


@dataclass
class Tok:
    kind: str
    text: str
    pos: int


def tokenize(src: str) -> list[Tok]:
    out, i = [], 0
    while i < len(src):
        m = _TOKEN.match(src, i)
        if not m:
            raise ExprError(f"Unexpected character {src[i]!r} at {i + 1}")
        k = m.lastgroup
        t = m.group()
        if k == "id2":
            if re.fullmatch(r"\d+[eE]\d*", t) or re.fullmatch(r"\d+[eE][+-]?\d+", t):
                m = re.compile(r"(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?").match(src, i)
                k, t = "num", m.group()
            else:
                k = "id"
        if k != "ws":
            if k == "op":
                t = {"≠": "<>", "≤": "<=", "≥": ">="}.get(t, t)
            out.append(Tok(k, t, i))
        i = m.end()
    out.append(Tok("end", "", len(src)))
    return out


class Resolver:
    """What names mean; provided by the compiler."""

    def system_exp(self, name: str, nargs: int):           # -> objref index or None
        raise NotImplementedError

    def event_var(self, name: str):                         # -> declared name or None
        raise NotImplementedError

    def object_type(self, name: str):                       # -> type index or None ("Self" handled by caller)
        raise NotImplementedError

    def instance_var(self, type_index: int, name: str):    # -> (var index, is_string) or None
        raise NotImplementedError

    def behavior(self, type_index: int, name: str):        # -> behavior name (canonical) or None
        raise NotImplementedError

    def object_exp(self, type_index: int, name: str):      # -> (objref, return_string) or None
        raise NotImplementedError

    def behavior_exp(self, type_index: int, beh: str, name: str):   # -> (objref, return_string) or None
        raise NotImplementedError


class Parser:
    def __init__(self, src: str, res: Resolver, self_type: int | None = None):
        self.src = src
        self.toks = tokenize(src)
        self.i = 0
        self.res = res
        self.self_type = self_type

    # helpers
    def peek(self, k: int = 0) -> Tok:
        return self.toks[min(self.i + k, len(self.toks) - 1)]

    def take(self) -> Tok:
        t = self.toks[self.i]
        self.i += 1
        return t

    def accept(self, text: str) -> bool:
        if self.peek().kind == "op" and self.peek().text == text:
            self.i += 1
            return True
        return False

    def expect(self, text: str) -> None:
        if not self.accept(text):
            t = self.peek()
            raise ExprError(f"Expected '{text}' at {t.pos + 1} in: {self.src}")

    # grammar
    def parse(self):
        if self.peek().kind == "end":
            raise ExprError("Empty expression")
        n = self.conditional()
        if self.peek().kind != "end":
            t = self.peek()
            raise ExprError(f"Unexpected '{t.text}' at {t.pos + 1} in: {self.src}")
        return n

    def conditional(self):
        c = self.binary(0)
        if self.accept("?"):
            a = self.conditional()
            self.expect(":")
            b = self.conditional()
            return [18, c, a, b]
        return c

    def binary(self, level: int):
        if level == len(BINOPS):
            return self.unary()
        left = self.binary(level + 1)
        while True:
            t = self.peek()
            op = next((code for sym, code in BINOPS[level] if t.kind == "op" and t.text == sym), None)
            if op is None:
                return left
            self.i += 1
            right = self.binary(level + 1)
            left = [op, left, right]

    def unary(self):
        if self.accept("-"):
            inner = self.unary()
            if inner[0] in (0, 1):   # fold literals like C2 does
                return [inner[0], -inner[1]]
            return [3, inner]
        if self.accept("+"):
            return self.unary()
        return self.primary()

    def args(self) -> list:
        out = []
        if self.accept(")"):
            return out
        while True:
            out.append(self.conditional())
            if self.accept(")"):
                return out
            self.expect(",")

    def primary(self):
        t = self.take()
        if t.kind == "num":
            if re.fullmatch(r"\d+", t.text):
                return [0, int(t.text)]
            v = float(t.text)
            return [1, v]
        if t.kind == "str":
            return [2, t.text[1:-1].replace('""', '"')]
        if t.kind == "op" and t.text == "(":
            n = self.conditional()
            self.expect(")")
            return n
        if t.kind == "id":
            return self.identifier(t)
        raise ExprError(f"Unexpected '{t.text}' at {t.pos + 1} in: {self.src}")

    def identifier(self, t: Tok):
        name = t.text
        # object reference? Name[(instance)].Something
        tidx = self.self_type if name.lower() == "self" and self.self_type is not None else None
        if tidx is None and name.lower() != "self":
            tidx = self.res.object_type(name)
        is_obj_ref = tidx is not None and (self.peek().text == "." or
                                           (self.peek().text == "(" and self._dot_after_paren()))
        if is_obj_ref:
            inst = None
            if self.accept("("):
                inst = self.conditional()
                self.expect(")")
            self.expect(".")
            m = self.take()
            if m.kind != "id":
                raise ExprError(f"Expected an expression name after '{name}.' in: {self.src}")
            # behavior expression: Obj.Behavior.Exp(...)
            beh = self.res.behavior(tidx, m.text)
            if beh is not None and self.peek().text == ".":
                self.take()
                e = self.take()
                ref = self.res.behavior_exp(tidx, beh, e.text)
                if ref is None:
                    raise ExprError(f"'{name}.{beh}' has no expression '{e.text}'")
                node = [22, tidx, beh, ref[0], ref[1], inst]
                if self.accept("("):
                    node.append(self.args())
                return node
            iv = self.res.instance_var(tidx, m.text)
            if iv is not None and self.peek().text != "(":
                return [21, tidx, iv[1], inst, iv[0]]
            ref = self.res.object_exp(tidx, m.text)
            if ref is None:
                raise ExprError(f"'{name}' has no expression or instance variable '{m.text}'")
            node = [20, tidx, ref[0], ref[1], inst]
            if self.accept("("):
                node.append(self.args())
            return node
        # system expression or event variable
        if self.peek().text == "(":
            self.take()
            a = self.args()
            ref = self.res.system_exp(name, len(a))
            if ref is None:
                raise ExprError(f"Unknown system expression '{name}'")
            return [19, ref, a] if a else [19, ref]
        v = self.res.event_var(name)
        if v:
            return [23, v]
        ref = self.res.system_exp(name, 0)
        if ref is not None:
            return [19, ref]
        raise ExprError(f"Unknown name '{name}' in: {self.src}")

    def _dot_after_paren(self) -> bool:
        """Obj(…).Exp — find the matching ')' and check a '.' follows."""
        depth, j = 0, self.i
        while j < len(self.toks):
            t = self.toks[j]
            if t.text == "(":
                depth += 1
            elif t.text == ")":
                depth -= 1
                if depth == 0:
                    return j + 1 < len(self.toks) and self.toks[j + 1].text == "."
            j += 1
        return False


def parse(src: str, res: Resolver, self_type: int | None = None):
    return Parser(src, res, self_type).parse()
