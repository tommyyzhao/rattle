# SPDX-License-Identifier: Apache-2.0
"""Propagate source and mid-pipeline edits through a deep module chain."""
STAGES = 24


def sources(lang, name, caller, bias, data):
    value, factor = data
    blood = lang == "blood"
    files = {}
    for i in range(STAGES):
        module = f"stage{i}"
        symbol = name if i == 0 else "apply"
        if i == 0:
            expression = f"x + {bias}"
        else:
            prev = caller if i == 1 else "apply"
            path = f"stage{i-1}.{prev}" if blood else f"crate::stage{i-1}::{prev}"
            scale = factor if i == STAGES // 2 else 2
            expression = f"{path}(x) * {scale} + {i}"
        prefix = f"namespace {module}\n\n" if blood else ""
        files[module + (".blood" if blood else ".rt")] = (
            prefix + f"pub fn {symbol}(x: u64) -> u64 {{\n    {expression}\n}}\n")
    if blood:
        files["main.blood"] = f"""namespace sample

pub fn main() needs {{ std.sys.Stdio }} fails {{ std.sys.IoError }} {{
    let answer = stage{STAGES-1}.apply({value})
    std.sys.Stdio.write_out("$answer\\n")?
}}
"""
    else:
        modules = "".join(f"mod stage{i};\n" for i in range(STAGES))
        files["main.rt"] = modules + f"""#[unconfined]
fn main() {{
    let answer = stage{STAGES-1}::apply({value});
    println!("{{}}", answer);
}}
"""
    return files


def oracle(data, bias):
    # Fold coefficients from the output backwards.
    value, factor = data
    weight, total = 1, 0
    for i in reversed(range(1, STAGES)):
        total += i * weight
        weight *= factor if i == STAGES // 2 else 2
    return total + weight * (value + bias)


def edits(n):
    old, new = ("seed", "base") if n % 2 == 0 else ("base", "seed")
    value, bias = n + 10, n + 1
    data = value, 2
    yield "body", old, old, bias, data, None
    yield "unchanged", old, old, bias, data, None
    yield "rename", new, old, bias, data, old
    yield "caller", new, new, bias, data, None
    yield "middle", new, new, bias, (value, 3), None
    yield "type", new, new, bias, (value, "false"), "u64"
    yield "repair", new, new, bias, (value, 3), None
    yield "undo", new, new, bias, data, None
    yield "input", new, new, bias, (value + 1, 2), None
