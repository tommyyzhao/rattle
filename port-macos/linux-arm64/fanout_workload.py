# SPDX-License-Identifier: Apache-2.0
"""Migrate twelve consumers of a shared tariff in two batches."""
N = 12
CHANGES = {"partial": N // 2, "caller": N // 2, "unchanged": 0}


def sources(lang, name, callers, rate, data):
    groups = [f"zone{i}" for i in range(N)]
    if lang == "blood":
        files = {"tariff.blood": f"""namespace tariff

pub fn {name}(units: u64) -> u64 {{
    if units > 100 {{ 100 + (units - 100) * {rate} }} else {{ units }}
}}
"""}
        for i, group in enumerate(groups):
            files[group + ".blood"] = f"""namespace {group}

pub fn bill(x: u64) -> u64 {{
    tariff.{callers[i]}(x * {i+1})
}}
"""
        total = " + ".join(f"{g}.bill({data})" for g in groups)
        files["main.blood"] = f"""namespace sample

pub fn main() needs {{ std.sys.Stdio }} fails {{ std.sys.IoError }} {{
    let answer = {total}
    std.sys.Stdio.write_out("$answer\\n")?
}}
"""
    else:
        files = {"tariff.rt": f"""pub fn {name}(units: u64) -> u64 {{
    if units > 100 {{ 100 + (units - 100) * {rate} }} else {{ units }}
}}
"""}
        for i, group in enumerate(groups):
            files[group + ".rt"] = f"""pub fn bill(x: u64) -> u64 {{
    crate::tariff::{callers[i]}(x * {i+1})
}}
"""
        modules = "".join(f"mod {g};\n" for g in ["tariff", *groups])
        total = " + ".join(f"{g}::bill({data})" for g in groups)
        files["main.rt"] = modules + f"""#[unconfined]
fn main() {{
    let answer = {total};
    println!("{{}}", answer);
}}
"""
    return files


def oracle(data, rate):
    units = [data * i for i in range(1, N + 1)]
    return sum(units) + (rate - 1) * sum(max(0, x - 100) for x in units)


def edits(n):
    old, new = ("fee", "cost") if n % 2 == 0 else ("cost", "fee")
    before, after = [old] * N, [new] * N
    data, rate = 14 + n, 2 + 2*n
    yield "body", old, before, rate, data, None
    yield "unchanged", old, before, rate, data, None
    yield "rename", new, before, rate, data, old
    yield "partial", new, after[:N//2] + before[N//2:], rate, data, old
    yield "caller", new, after, rate, data, None
    yield "type", new, after, "false", data, "u64"
    yield "repair", new, after, rate+1, data, None
    yield "input", new, after, rate+1, data+1, None
