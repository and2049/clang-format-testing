"""Seeded generator of C++ that exercises namespaces together with configured
Macros. Each case carries the Macros list it was generated for."""

from __future__ import annotations

import random

from .model import Case, freeze

GENERATOR_ID = "macros-ns-v1"

MACROS = {
    "CASE": "CASE(action)=default: action",
    "STMT2": "STMT2(a, b)=a; b;",
    "NS_OPEN": "NS_OPEN=namespace mac {",
    "NS_CLOSE": "NS_CLOSE=}",
    "NS_BEGIN": "NS_BEGIN(n)=namespace n {",
    "NS_END": "NS_END(n)=}",
    "DECL_FN": "DECL_FN(name)=void name() {}",
    "DEF_CLASS": "DEF_CLASS(n)=class n { public: int x; };",
    "BLOCK": "BLOCK(body)={ body }",
    "WRAP_NS": "WRAP_NS(n, body)=namespace n { body }",
    "FOREVER": "FOREVER=for (;;)",
    "IF_OK": "IF_OK(x)=if (x)",
    "ID": "ID(x)=x",
    "CALL": "CALL(f, a)=f(a)",
    "EXTERN_C_BEGIN": 'EXTERN_C_BEGIN=extern "C" {',
    "EXTERN_C_END": "EXTERN_C_END=}",
    "MULTI": "MULTI=int ma; int mb; int mc;",
    "TWOFN": "TWOFN=void p() {} void q() {}",
    "LOCK": "LOCK(m)=Guard g(m);",
    "SEMI": "SEMI=;",
    "EMPTY": "EMPTY=",
    "FN_HEAD": "FN_HEAD(n)=void n()",
    "THREE": "THREE(a, b, c)=a; b; c;",
    "METHOD": "METHOD(T, N, P)=bool N(T x, P y)",
    "CLASS": "CLASS=class C {",
}


class _Builder:
    def __init__(self, rng: random.Random, macros: list[str]):
        self.r = rng
        self.m = set(macros)
        self.n = 0

    def ident(self, prefix: str = "v") -> str:
        self.n += 1
        return f"{prefix}{self.n}"

    def has(self, *names: str) -> bool:
        return all(name in self.m for name in names)

    def close(self, name: str, is_namespace: bool) -> str:
        r = self.r.random()
        semi = ";" if is_namespace and self.r.random() < 0.05 else ""
        if is_namespace:
            if r < 0.70:
                return "}" + semi
            if r < 0.80:
                return f"}}{semi} // namespace {name}".rstrip()
            if r < 0.90:
                return f"}}{semi} // namespace wrong"
            if r < 0.94:
                return f"}}{semi} // end"
            return f"}}{semi} /* namespace {name} */"
        if r < 0.03:
            return "} // namespace bogus"
        if r < 0.06:
            return "} // done"
        return "}"

    def stmts(self, depth: int, count: int | None = None) -> list[str]:
        out: list[str] = []
        for _ in range(count if count is not None else self.r.randint(0, 3)):
            out.extend(self.stmt(depth))
        return out

    def stmt(self, depth: int) -> list[str]:
        r = self.r
        choices = ["assign", "assign", "call", "ret"]
        if depth < 3:
            choices += ["if", "switch", "loop", "lambda"]
            if self.has("CASE"):
                choices += ["mswitch", "mswitch"]
            if self.has("FOREVER"):
                choices.append("forever")
            if self.has("IF_OK"):
                choices.append("ifok")
            if self.has("BLOCK"):
                choices.append("block")
        for name in ("STMT2", "LOCK", "ID", "CALL", "THREE", "MULTI", "SEMI", "EMPTY"):
            if self.has(name):
                choices.append(name)
        c = r.choice(choices)
        v = self.ident()
        if c == "assign":
            return [f"int {v} = {r.randint(0, 99)};"]
        if c == "call":
            return [f"use({v});"]
        if c == "ret":
            return ["if (flag) return;"]
        if c == "if":
            body = self.stmts(depth + 1)
            if r.random() < 0.4:
                return [f"if ({v}) {{"] + body + ["} else {"] + self.stmts(depth + 1) + [self.close("", False)]
            return [f"if ({v}) {{"] + body + [self.close("", False)]
        if c == "loop":
            return [f"while ({v}) {{"] + self.stmts(depth + 1) + [self.close("", False)]
        if c == "lambda":
            return [f"auto {v} = [&] {{"] + self.stmts(depth + 1) + ["};"]
        if c == "switch":
            return [f"switch ({v}) {{", "case 1:"] + self.stmts(depth + 1) + ["break;", "default:", "break;", "}"]
        if c == "mswitch":
            inner = r.choice(
                ["(void)x; break", "use(x); use(y); break", "break", "{ use(x); } break", "if (x) return; use(x); use(y); use(z); break"]
            )
            pre = ["case 2:", "use(1);", "break;"] if r.random() < 0.5 else []
            call = f"CASE({inner});" if r.random() < 0.7 else f"CASE(\n{inner});"
            return [f"switch ({v}) {{"] + pre + [call, "}"]
        if c == "forever":
            return ["FOREVER {"] + self.stmts(depth + 1) + ["break;", "}"]
        if c == "ifok":
            return [f"IF_OK({v}) {{"] + self.stmts(depth + 1) + ["}"]
        if c == "block":
            return [f"BLOCK(use({v}); use({v});)"]
        if c == "STMT2":
            return [f"STMT2(use({v}), use({v}))"]
        if c == "THREE":
            return [f"THREE(use({v}), int {v} = 1, use({v}))"]
        if c == "LOCK":
            return [f"LOCK({v})"]
        if c == "ID":
            return [f"ID(int {v}) = 3;"]
        if c == "CALL":
            return [f"CALL(use, {v});"]
        if c == "MULTI":
            return ["MULTI"]
        if c == "SEMI":
            return [f"use({v}) SEMI"]
        return [f"EMPTY use({v});"]

    def func(self) -> list[str]:
        name = self.ident("f")
        head = f"void {name}()"
        roll = self.r.random()
        if self.has("FN_HEAD") and roll < 0.25:
            head = f"FN_HEAD({name})"
        elif self.has("METHOD") and roll < 0.5:
            head = f"METHOD(S, {name}, int)"
        elif self.has("ID") and roll < 0.6:
            head = f"ID(void) {name}()"
        return [head + " {"] + self.stmts(1) + [self.close("", False)]

    def items(self, depth: int, count: int | None = None) -> list[str]:
        out: list[str] = []
        for _ in range(count if count is not None else self.r.randint(1, 3)):
            out.extend(self.item(depth))
        return out

    def namespace_name(self) -> str:
        r = self.r.random()
        if r < 0.15:
            return ""
        if r < 0.30:
            return self.ident("a") + "::" + self.ident("b")
        return self.ident("ns")

    def item(self, depth: int) -> list[str]:
        r = self.r
        choices = ["func", "func", "var", "class"]
        if depth < 3:
            choices += ["ns", "ns", "ns", "ns2", "externc", "pp"]
            if self.has("NS_OPEN"):
                choices.append("mopen")
            if self.has("NS_CLOSE"):
                choices.append("mclose")
            if self.has("NS_OPEN", "NS_CLOSE"):
                choices.append("mboth")
            if self.has("NS_BEGIN", "NS_END"):
                choices += ["mbegin", "mbegin"]
            if self.has("NS_BEGIN"):
                choices.append("mbeginlit")
            if self.has("EXTERN_C_BEGIN", "EXTERN_C_END"):
                choices.append("mextern")
        for name in ("DECL_FN", "DEF_CLASS", "WRAP_NS", "TWOFN", "MULTI", "CLASS"):
            if self.has(name):
                choices.append(name)
        c = r.choice(choices)
        if c == "func":
            return self.func()
        if c == "var":
            return [f"int {self.ident('g')} = {r.randint(0, 9)};"]
        if c == "class":
            n = self.ident("C")
            return [f"class {n} {{", "public:", f"void m() {{ use({r.randint(0, 9)}); }}", "int field;", "};"]
        if c == "ns":
            name = self.namespace_name()
            keyword = "inline namespace" if name and "::" not in name and r.random() < 0.08 else "namespace"
            head = f"{keyword} {name}".rstrip()
            brace = " {" if r.random() < 0.7 else "\n{"
            return [head + brace] + self.items(depth + 1, r.randint(0, 3)) + [self.close(name, True)]
        if c == "ns2":
            a, b = self.ident("o"), self.ident("i")
            body = self.items(depth + 2, r.randint(0, 3))
            if r.random() < 0.5:
                return [f"namespace {a} {{ namespace {b} {{"] + body + ["}}"]
            return [f"namespace {a} {{", f"namespace {b} {{"] + body + [self.close(b, True), self.close(a, True)]
        if c == "externc":
            return ['extern "C" {'] + self.items(depth + 1, r.randint(0, 2)) + ["}"]
        if c == "pp":
            first = self.items(depth + 1, r.randint(1, 2))
            if r.random() < 0.5:
                return ["#if COND"] + first + ["#else"] + self.items(depth + 1, r.randint(1, 2)) + ["#endif"]
            return ["#ifdef COND"] + first + ["#endif"]
        if c == "mopen":
            return ["NS_OPEN"] + self.items(depth + 1, r.randint(0, 3)) + [self.close("mac", True)]
        if c == "mclose":
            name = self.namespace_name()
            return [f"namespace {name} {{".replace("  ", " ")] + self.items(depth + 1, r.randint(0, 3)) + ["NS_CLOSE"]
        if c == "mboth":
            return ["NS_OPEN"] + self.items(depth + 1, r.randint(0, 3)) + ["NS_CLOSE"]
        if c == "mbegin":
            n = self.ident("mn")
            return [f"NS_BEGIN({n})"] + self.items(depth + 1, r.randint(0, 3)) + [f"NS_END({n})"]
        if c == "mbeginlit":
            n = self.ident("mn")
            return [f"NS_BEGIN({n})"] + self.items(depth + 1, r.randint(0, 3)) + [self.close(n, True)]
        if c == "mextern":
            return ["EXTERN_C_BEGIN"] + self.items(depth + 1, r.randint(0, 2)) + ["EXTERN_C_END"]
        if c == "DECL_FN":
            return [f"DECL_FN({self.ident('df')})"]
        if c == "DEF_CLASS":
            return [f"DEF_CLASS({self.ident('DC')})"]
        if c == "WRAP_NS":
            return [f"WRAP_NS({self.ident('wn')}, int {self.ident()}; void {self.ident('wf')}() {{}})"]
        if c == "TWOFN":
            return ["TWOFN"]
        if c == "CLASS":
            return ["CLASS", "public:", "int field;", "};"]
        return ["MULTI"]

    def source(self) -> str:
        lines = self.items(0, self.r.randint(1, 4))
        mode = self.r.random()
        out = []
        for index, line in enumerate(lines):
            following = lines[index + 1] if index + 1 < len(lines) else ""
            near_directive = line.lstrip().startswith("#") or following.lstrip().startswith("#")
            has_comment = "//" in line.split("\n")[-1]
            if mode < 0.2 and not near_directive and not has_comment and self.r.random() < 0.3:
                out.append(line + " ")
            else:
                indent = " " * self.r.choice([0, 0, 0, 2, 4, 7]) if mode > 0.5 else ""
                out.append(indent + line + "\n" + ("\n" if self.r.random() < 0.1 else ""))
        return "".join(out)


def generate(seed: int) -> Case:
    rng = random.Random(f"{GENERATOR_ID}:{seed}")
    names = sorted(MACROS)
    roll = rng.random()
    if roll < 0.05:
        chosen: list[str] = []
    elif roll < 0.25:
        chosen = names
    else:
        chosen = rng.sample(names, rng.randint(1, 8))
    text = _Builder(rng, chosen).source()
    overlay = (("Macros", freeze([MACROS[name] for name in chosen])),) if chosen else ()
    return Case(f"gen:{GENERATOR_ID}:{seed}", "generated.cpp", text, overlay)
