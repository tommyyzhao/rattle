# SPDX-License-Identifier: Apache-2.0
"""Migrate one shared rate across 64 branches and eight regional totals."""
WIDTH = 8
N = WIDTH * WIDTH
CHANGES = {"unchanged": 0, "partial": N // 2, "caller": N // 2, "regional": WIDTH}


def sources(lang, name, callers, rate, data):
    units, surcharge = data
    blood = lang == "blood"
    ext = ".blood" if blood else ".rt"
    files = {}

    def function(module, symbol, expression):
        prefix = f"namespace {module}\n\n" if blood else ""
        files[module + ext] = prefix + f"pub fn {symbol}(x: u64) -> u64 {{\n    {expression}\n}}\n"

    def call(module, symbol, argument):
        path = f"{module}.{symbol}" if blood else f"crate::{module}::{symbol}"
        return f"{path}({argument})"

    function("tariff", name, f"if x > 100 {{ 100 + (x - 100) * {rate} }} else {{ x }}")
    totals = []
    for region in range(WIDTH):
        bills = []
        for i in range(region * WIDTH, (region + 1) * WIDTH):
            branch = f"branch{i}"
            function(branch, "bill", call("tariff", callers[i], f"x * {i + 1}"))
            bills.append(call(branch, "bill", "x"))
        group = f"region{region}"
        function(group, "sum", " + ".join(bills + [str(surcharge + region)]))
        totals.append(call(group, "sum", units))
    total = " + ".join(totals)
    if blood:
        files["main.blood"] = f"""namespace sample

pub fn main() needs {{ std.sys.Stdio }} fails {{ std.sys.IoError }} {{
    let answer = {total}
    std.sys.Stdio.write_out("$answer\\n")?
}}
"""
    else:
        modules = "".join(f"mod {path[:-3]};\n" for path in files)
        files["main.rt"] = modules + f"""#[unconfined]
fn main() {{
    let answer = {total};
    println!("{{}}", answer);
}}
"""
    return files


def oracle(data, rate):
    units, surcharge = data
    gross = sum(min(100, x) + max(0, x - 100) * rate for x in range(units, (N + 1) * units, units))
    return gross + WIDTH * surcharge + WIDTH * (WIDTH - 1) // 2


def edits(n):
    old, new = ("fee", "cost") if n % 2 == 0 else ("cost", "fee")
    before, after = [old] * N, [new] * N
    data, rate = (14 + n, n), 2 + 2 * n
    yield "body", old, before, rate, data, None
    yield "unchanged", old, before, rate, data, None
    yield "rename", new, before, rate, data, old
    yield "partial", new, after[:N//2] + before[N//2:], rate, data, old
    yield "caller", new, after, rate, data, None
    yield "type", new, after, "false", data, "u64"
    yield "repair", new, after, rate + 1, data, None
    yield "regional", new, after, rate + 1, (14 + n, n + 1), None
    yield "input", new, after, rate + 1, (15 + n, n + 1), None
