# SPDX-License-Identifier: Apache-2.0
"""A four-file invoice scanner with an independently calculated total."""

# Positive decimal quantities and unit prices, separated by commas.
# A missing field, extra comma, invalid byte or incomplete row returns zero.
BLOOD = {
    "pricing.blood": """namespace pricing

pub fn NAME(quantity: u64, price: u64) -> u64 {
    let gross = quantity * price
    if quantity >= 10 { gross - gross * DISCOUNT / 100 } else { gross }
}
""",
    "decimal.blood": """namespace decimal

pub fn digit(c: u8) -> u64 {
    if c < '0' || c > '9' { return 10 }
    c.to_u64() - 48
}
""",
    "invoice.blood": """namespace invoice

pub fn sum(data: [u8]) -> u64 {
    let total = 0u64
    let quantity = 0u64
    let field = 0u64
    for i in 0..data.len() {
        let c = data[i]
        if c == ',' {
            if quantity != 0 || field == 0 { return 0 }
            quantity = field
            field = 0
        } else if c == ';' {
            if quantity == 0 || field == 0 { return 0 }
            total += pricing.CALLER(quantity, field)
            quantity = 0
            field = 0
        } else {
            let d = decimal.digit(c)
            if d == 10 || field > 9999 { return 0 }
            field = field * 10 + d
        }
    }
    if data.len() == 0 || data[data.len() - 1] != ';' { return 0 }
    total
}
""",
    "main.blood": """namespace sample

pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {
    let answer = invoice.sum("INPUT")
    std.sys.Stdio.write_out("$answer\\n")?
}
""",
}
RATTLE = {
    "pricing.rt": """pub fn NAME(quantity: u64, price: u64) -> u64 {
    let gross = quantity * price;
    if quantity >= 10 { gross - gross * DISCOUNT / 100 } else { gross }
}
""",
    "decimal.rt": """pub fn digit(c: u8) -> u64 {
    if c < b'0' || c > b'9' { return 10; }
    (c as u64) - 48
}
""",
    "invoice.rt": """pub fn sum(data: &[u8]) -> u64 {
    let mut total = 0u64;
    let mut quantity = 0u64;
    let mut field = 0u64;
    for i in 0..data.len() {
        let c = data[i];
        if c == b',' {
            if quantity != 0 || field == 0 { return 0; }
            quantity = field;
            field = 0;
        } else if c == b';' {
            if quantity == 0 || field == 0 { return 0; }
            total += crate::pricing::CALLER(quantity, field);
            quantity = 0;
            field = 0;
        } else {
            let d = crate::decimal::digit(c);
            if d == 10 || field > 9999 { return 0; }
            field = field * 10 + d;
        }
    }
    if data.len() == 0 || data[data.len() - 1] != b';' { return 0; }
    total
}
""",
    "main.rt": """mod decimal;
mod pricing;
mod invoice;
#[unconfined]
fn main() {
    let answer = invoice::sum(b"INPUT");
    println!("{}", answer);
}
""",
}


def sources(lang, name, caller, discount, data):
    files = BLOOD if lang == "blood" else RATTLE
    return {path: code.replace("NAME", name).replace("CALLER", caller)
            .replace("DISCOUNT", str(discount)).replace("INPUT", data)
            for path, code in files.items()}


def oracle(data, discount):
    if not data.endswith(";"):
        return 0
    total = 0
    for row in data[:-1].split(";"):
        fields = row.split(",")
        if len(fields) != 2 or any(not s.isdecimal() or not 0 < int(s) <= 99999 for s in fields):
            return 0
        quantity, price = map(int, fields)
        gross = quantity * price
        total += gross - (gross * discount // 100 if quantity >= 10 else 0)
    return total


def edits(n):
    name, new = ("charge", "cost") if n % 2 == 0 else ("cost", "charge")
    data = "".join(f"{1+i%19},{1+i*137%991};" for i in range(256))
    data += f"11,{1+n};"
    rate = 1 + (2*n) % 90
    yield "body", name, name, rate, data, None
    yield "unchanged", name, name, rate, data, None
    yield "rename", new, name, rate, data, name
    yield "caller", new, new, rate, data, None
    yield "type", new, new, "false", data, "u64"
    yield "repair", new, new, rate+1, data, None
    yield "invalid-row", new, new, rate+1, data+"1,x;", None
    yield "input", new, new, rate+1, data.rsplit("11,", 1)[0]+f"11,{2+n};", None
