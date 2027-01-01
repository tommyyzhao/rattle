# SPDX-License-Identifier: Apache-2.0
"""Edit an escaped delimiter scanner and score matched pairs by depth."""
import re

BLOOD = {
    "weight.blood": """namespace weight

pub fn NAME(depth: u64) -> u64 {
    depth * depth + BONUS
}
""",
    "nesting.blood": """namespace nesting

pub fn score(text: [u8]) -> u64 {
    let depth = 0u64
    let total = 0u64
    let escaped = false
    for i in 0..text.len() {
        let c = text[i]
        if escaped {
            escaped = false
        } else if c == '~' {
            escaped = true
        } else if c == '(' {
            depth += 1
        } else if c == ')' {
            if depth == 0 { return 0 }
            total += weight.CALLER(depth)
            depth = depth - 1
        }
    }
    if escaped || depth != 0 { return 0 }
    total
}
""",
    "main.blood": """namespace sample

pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {
    let answer = nesting.score("INPUT")
    std.sys.Stdio.write_out("$answer\\n")?
}
""",
}

RATTLE = {
    "weight.rt": """pub fn NAME(depth: u64) -> u64 {
    depth * depth + BONUS
}
""",
    "nesting.rt": """pub fn score(text: &[u8]) -> u64 {
    let mut depth = 0u64;
    let mut total = 0u64;
    let mut escaped = false;
    for i in 0..text.len() {
        let c = text[i];
        if escaped {
            escaped = false;
        } else if c == b'~' {
            escaped = true;
        } else if c == b'(' {
            depth += 1;
        } else if c == b')' {
            if depth == 0 { return 0; }
            total += crate::weight::CALLER(depth);
            depth = depth - 1;
        }
    }
    if escaped || depth != 0 { return 0; }
    total
}
""",
    "main.rt": """mod weight;
mod nesting;
#[unconfined]
fn main() {
    let answer = nesting::score(b"INPUT");
    println!("{}", answer);
}
""",
}


def sources(lang, name, caller, bonus, data):
    files = BLOOD if lang == "blood" else RATTLE
    return {path: code.replace("NAME", name).replace("CALLER", caller)
            .replace("BONUS", str(bonus)).replace("INPUT", data)
            for path, code in files.items()}


def oracle(data, bonus):
    # Strip escape pairs first, and score on opening instead of closing.
    plain = re.sub(r"~.", "", data)
    stack = []
    total = 0
    for c in plain:
        if c == "(":
            stack.append(c)
            total += len(stack)**2 + bonus
        elif c == ")":
            if not stack:
                return 0
            stack.pop()
    return 0 if stack or "~" in plain else total


def edits(n):
    name, new = ("cost", "rate") if n % 2 else ("rate", "cost")
    data = "(a~)b(~~)(~())" * 512 + "()" * (1+n)
    bonus = 2*n+1
    yield "body", name, name, bonus, data, None
    yield "unchanged", name, name, bonus, data, None
    yield "rename", new, name, bonus, data, name
    yield "caller", new, new, bonus, data, None
    yield "type", new, new, "false", data, "u64"
    yield "repair", new, new, bonus+1, data, None
    yield "underflow", new, new, bonus+1, ")" + data, None
    yield "unclosed", new, new, bonus+1, data + "(", None
    yield "escape", new, new, bonus+1, data + "~", None
    yield "deep", new, new, bonus+1, "(" * 4096 + ")" * 4096, None
    yield "input", new, new, bonus+1, data + "()", None
