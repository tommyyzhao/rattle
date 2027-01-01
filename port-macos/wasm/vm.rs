// SPDX-License-Identifier: Apache-2.0
//! Execution of Rattle's Linux baseline assembler templates.
//! The guest starts above the Rust stack. No native code or host pointers.

use core::{arch::wasm32, ptr};

#[link(wasm_import_module = "env")]
extern "C" {
    fn syscall(n: u64, a: u64, b: u64, c: u64, d: u64, e: u64, f: u64) -> u64;
    fn fault(pc: u32, instruction: u32, info: u64);
}

fn fail(pc: u32, ins: u32, info: u64) -> ! {
    unsafe {
        fault(pc, ins, info);
    }
    wasm32::unreachable()
}

#[inline(always)]
fn address(at: u64, n: u64) -> usize {
    // The host grows memory only at syscall boundaries. Check before truncating.
    if at < 0x200000 || at > wasm32::memory_size(0) as u64 * 65536 - n {
        fail(0, 0, at);
    }
    at as usize
}

#[inline(always)]
fn load(at: u64, size: u32) -> u64 {
    let p = address(at, 1 << size);
    unsafe {
        match size {
            0 => ptr::read(p as *const u8) as u64,
            1 => ptr::read_unaligned(p as *const u16) as u64,
            2 => ptr::read_unaligned(p as *const u32) as u64,
            _ => ptr::read_unaligned(p as *const u64),
        }
    }
}
#[inline(always)]
fn store(at: u64, size: u32, value: u64) {
    let p = address(at, 1 << size);
    unsafe {
        match size {
            0 => ptr::write(p as *mut u8, value as u8),
            1 => ptr::write_unaligned(p as *mut u16, value as u16),
            2 => ptr::write_unaligned(p as *mut u32, value as u32),
            _ => ptr::write_unaligned(p as *mut u64, value),
        }
    }
}

#[inline(always)]
fn signed(x: u32, bits: u32) -> u64 {
    ((x << (32 - bits)) as i32 >> (32 - bits)) as u64
}
fn low(bits: u32) -> u64 {
    u64::MAX >> (64 - bits)
}
fn condition(flags: u32, cond: u32) -> bool {
    let (n, z, c, v) = (
        flags & 8 != 0,
        flags & 4 != 0,
        flags & 2 != 0,
        flags & 1 != 0,
    );
    let yes = match (cond >> 1) & 7 {
        0 => z,
        1 => c,
        2 => n,
        3 => v,
        4 => c && !z,
        5 => n == v,
        6 => !z && n == v,
        _ => return true,
    };
    yes ^ (cond & 1 != 0)
}
fn nz(result: u64) -> u32 {
    ((result >> 60) as u32 & 8) | ((result == 0) as u32) << 2
}
fn add(flags: &mut u32, update: bool, x: u64, y: u64, carry: bool) -> u64 {
    let sum = x + y + carry as u64;
    if update {
        let c = sum < x || (carry && sum == x);
        *flags = nz(sum) | ((c as u32) << 1) | (((x ^ sum) & (y ^ sum)) >> 63) as u32;
    }
    sum
}
fn mask(ins: u32) -> u64 {
    let r = (ins >> 16) & 63;
    let s = (ins >> 10) & 63;
    let len = 31 - (((ins >> 16) & 64) | (!s & 63)).leading_zeros();
    let size = 1 << len;
    let elem = low((s & (size - 1)) + 1);
    (elem * (u64::MAX / low(size))).rotate_right(r)
}

// Same file checksum as compiler/encoding/src/checksum.rt. Only the pinned
// compiler can use this substitution. Every file must still pass its checks.
fn checksum(start: u64, len: u64) -> u64 {
    const INIT: u64 = 0x8f3ad52c69e41b7d;
    fn mix(state: u64, word: u64) -> u64 {
        (state ^ (word * 0xd6b14c937e25a8f7)).rotate_left(29) * INIT
    }
    let mut state = [INIT; 4];
    for block in 0..=len / 32 {
        for lane in 0..4 {
            let offset = block * 32 + lane as u64 * 8;
            let mut word = 0;
            if offset + 8 <= len {
                word = load(start + offset, 3);
            } else {
                for j in offset..len {
                    word |= load(start + j, 0) << (8 * (j - offset));
                }
            }
            state[lane] = mix(state[lane], word);
        }
    }
    state.into_iter().fold(len, mix)
}

// Decode only the scalar floating-point templates in the ARM64 assembler.
// Keep the two precisions distinct. In particular, FMADD rounds once and
// FCMP has separate unordered flags for NaN operands.
macro_rules! scalar {
    ($fun:ident, $float:ty, $bits:ty) => {
        fn $fun(i: u32, left: u64, right: u64, term: u64, flags: &mut u32) -> Option<u64> {
            let a = <$float>::from_bits(left as $bits);
            let b = <$float>::from_bits(right as $bits);
            let value = match i & 0xffa0fc00 {
                0x1e202800 => a + b,
                0x1e203800 => a - b,
                0x1e200800 => a * b,
                0x1e201800 => a / b,
                0x1e202000 if i & 31 == 0 => {
                    *flags = match a.partial_cmp(&b) {
                        Some(core::cmp::Ordering::Less) => 8,
                        Some(core::cmp::Ordering::Equal) => 6,
                        Some(core::cmp::Ordering::Greater) => 2,
                        None => 3,
                    };
                    return None;
                }
                _ if i & 0xffa08000 == 0x1f000000 => {
                    a.mul_add(b, <$float>::from_bits(term as $bits))
                }
                _ => match i & 0xffbffc00 {
                    0x1e21c000 => a.sqrt(),
                    0x1e244000 => a.round_ties_even(),
                    0x1e254000 => a.floor(),
                    0x1e24c000 => a.ceil(),
                    0x1e25c000 => a.trunc(),
                    _ => fail(0, i, 0),
                },
            };
            Some(value.to_bits() as u64)
        }
    };
}
scalar!(scalar32, f32, u32);
scalar!(scalar64, f64, u64);

// At a path lookup the host can retain the pre-syscall state for repeat
// builds. This slot lies between Rust's own stack and the guest image.
// It is private to a single in-memory build session and VM version.
#[repr(C)]
struct Context {
    x: [u64; 32],
    v: [u64; 32],
    high: [u64; 32],
    flags: u32,
    pc: u64,
    remaining: u64,
}
const CONTEXT: *mut Context = 0x200000 as *mut Context;
const _: () = assert!(size_of::<Context>() == 792);

// The scheduler uses 3 to resume, 4 to also look for hot back edges,
// and 5 to record one turn of a loop. Keep the compiler dispatch separate.
#[no_mangle]
pub extern "C" fn context_size() -> u32 {
    size_of::<Context>() as u32
}

#[inline(always)]
fn hot(pc: u64, here: u64) -> bool {
    if pc > here || here - pc > 4096 || pc < 0x400000 || pc > u32::MAX as u64 {
        return false;
    }
    // The tag is checked by the host before dispatching generated code.
    let cell = (0x220000 + (pc as usize & 0xfffc)) as *mut u32;
    unsafe {
        let n = ptr::read(cell);
        if n < 1023 {
            ptr::write(cell, n + 1);
            return false;
        }
        n == 1023
    }
}

// The adapter at entry.S translates the virtual x86 syscall ABI through x28.
// Catch that call directly. Startup after the adapter performs its own RELA.
#[no_mangle]
pub extern "C" fn run(start: u32, stack: u32, limit: u64, hash_entry: u32, mode: u32) -> u32 {
    if mode >= 3 {
        interpret::<true>(start, stack, limit, hash_entry, mode)
    } else {
        interpret::<false>(start, stack, limit, hash_entry, mode)
    }
}

fn interpret<const SCHEDULE: bool>(
    start: u32,
    stack: u32,
    mut limit: u64,
    hash_entry: u32,
    mode: u32,
) -> u32 {
    let mut x = [0u64; 32];
    let mut v = [0u64; 32];
    let mut high = [0u64; 32];
    let mut flags = 0;
    x[4] = stack as u64;
    let mut pc = start as u64;
    if mode == 2 || SCHEDULE {
        let saved = unsafe { ptr::read(CONTEXT) };
        x = saved.x;
        // Rattle reserves X31 as the zero source. A saved context must
        // never turn the padding slot into a live register on resume.
        x[31] = 0;
        v = saved.v;
        high = saved.high;
        flags = saved.flags;
        pc = saved.pc;
        if !SCHEDULE {
            limit = limit.min(saved.remaining);
        }
    }
    let mut exclusive = None;
    macro_rules! suspend {
        ($reason:expr, $left:expr) => {{
            unsafe {
                ptr::write(
                    CONTEXT,
                    Context {
                        x,
                        v,
                        high,
                        flags,
                        pc,
                        remaining: $left,
                    },
                )
            };
            return $reason;
        }};
    }
    for index in 0..limit {
        if SCHEDULE && mode == 5 {
            if index > 0 && pc == start as u64 {
                suspend!(index as u32 + 3, limit - index);
            }
            if index == 512 || pc < 0x400000 || pc > u32::MAX as u64 {
                suspend!(1, limit - index);
            }
            unsafe { ptr::write((0x240000 + index * 4) as *mut u32, pc as u32) }
        }
        if pc == hash_entry as u64 && hash_entry != 0 {
            x[0] = checksum(x[7], x[6]);
            pc = load(x[4], 3);
            x[4] += 8;
            continue;
        }
        let here = pc;
        if pc < 0x200000 || pc >= wasm32::memory_size(0) as u64 * 65536 {
            fail(x[30] as u32, 0, pc);
        }
        let i = load(pc, 2) as u32;
        pc += 4;
        let d = (i & 31) as usize;
        let n = ((i >> 5) & 31) as usize;
        let m = ((i >> 16) & 31) as usize;
        let (a, b) = (x[n], x[m]);
        let shift = (i >> 10) & 63;
        let size = i >> 30;
        let result = match i >> 24 {
            op if op & 63 == 0x39 || (op & 63 == 0x38 && i & 0x00200000 == 0) => {
                // Integer immediate loads and stores. Opc 2 extends to X,
                // opc 3 extends to W and clears the high register half.
                let opc = (i >> 22) & 3;
                if opc >= 2 && size + opc > 4 {
                    fail(here as u32, i, a);
                }
                let (mode, delta) = if op & 1 == 0 {
                    ((i >> 10) & 3, signed(i >> 12, 9))
                } else {
                    (0, (((i >> 10) & 4095) << size) as u64)
                };
                let adjusted = a.wrapping_add(delta);
                let at = if mode == 1 { a } else { adjusted };
                if at < 0x200000 || at > wasm32::memory_size(0) as u64 * 65536 - (1 << size) {
                    fail(here as u32, i, at);
                }
                if mode & 1 != 0 {
                    x[n] = adjusted;
                }
                if opc == 0 {
                    store(at, size, x[d]);
                    continue;
                }
                let value = load(at, size);
                match (opc, size) {
                    (2, 0) => value as i8 as u64,
                    (2, 1) => value as i16 as u64,
                    (2, 2) => value as i32 as u64,
                    (3, 0) => value as i8 as u32 as u64,
                    (3, 1) => value as i16 as u32 as u64,
                    _ => value,
                }
            }
            0x98 => load(here + signed(i >> 5, 19) * 4, 2) as i32 as u64,
            0x10 | 0x30 | 0x50 | 0x70 => here + signed(i >> 5, 19) * 4 + ((i >> 29) & 3) as u64,
            0x14..=0x17 | 0x94..=0x97 => {
                if i >> 31 != 0 {
                    x[30] = pc;
                }
                pc = here + signed(i, 26) * 4;
                if SCHEDULE && mode == 4 && hot(pc, here) {
                    suspend!(3, limit - index - 1);
                }
                continue;
            }
            0x54 => {
                if condition(flags, i) {
                    pc = here + signed(i >> 5, 19) * 4;
                    if SCHEDULE && mode == 4 && hot(pc, here) {
                        suspend!(3, limit - index - 1);
                    }
                }
                continue;
            }
            0xb4 | 0xb5 | 0x34 | 0x35 => {
                let word = if i >> 31 == 0 {
                    x[d] as u32 as u64
                } else {
                    x[d]
                };
                if (word != 0) == (i & (1 << 24) != 0) {
                    pc = here + signed(i >> 5, 19) * 4;
                    if SCHEDULE && mode == 4 && hot(pc, here) {
                        suspend!(3, limit - index - 1);
                    }
                }
                continue;
            }
            // The freestanding stack-overflow stub alone writes directly
            // via Linux AArch64 SVC. All regular calls still use X28.
            0xd4 if i == 0xd4000001 && x[8] == 64 && x[0] == 2 => {
                x[0] = unsafe { syscall(1, 2, x[1], x[2], 0, 0, 0) };
                continue;
            }
            0xd4 if i == 0xd4200020 => {
                unsafe { syscall(231, 133, 0, 0, 0, 0, 0) };
                wasm32::unreachable();
            }
            0xd6 if i == 0xd63f0380 => {
                if mode == 1 && matches!(x[0], 257 | 262 | 332) {
                    unsafe {
                        ptr::write(
                            CONTEXT,
                            Context {
                                x,
                                v,
                                high,
                                flags,
                                pc: here,
                                remaining: limit - index,
                            },
                        );
                    }
                }
                x[30] = pc;
                if SCHEDULE && matches!(x[0], 24 | 56 | 60 | 186 | 202) {
                    suspend!(2, limit - index - 1);
                }
                x[0] = unsafe { syscall(x[0], x[7], x[6], x[2], x[10], x[8], x[9]) };
                continue;
            }
            0xd6 if matches!(i & !0x3e0, 0xd61f0000 | 0xd63f0000 | 0xd65f0000) => {
                if a < 0x200000 || a >= wasm32::memory_size(0) as u64 * 65536 {
                    fail(here as u32, i, a);
                }
                if i & 0x00200000 != 0 {
                    x[30] = pc;
                }
                pc = a;
                continue;
            }
            0xd2 | 0xf2 | 0x92 if i & 0x00800000 != 0 => {
                let by = ((i >> 21) & 3) * 16;
                let part = (((i >> 5) & 65535) as u64) << by;
                match size {
                    2 if i >> 29 == 4 => !part,
                    3 if i >> 29 == 7 => (x[d] & !(65535 << by)) | part,
                    _ => part,
                }
            }
            0x8b | 0xab | 0xcb | 0xeb if i & 0xe0fc00 == 0 => {
                let sub = i & (1 << 30) != 0;
                add(
                    &mut flags,
                    i & (1 << 29) != 0,
                    a,
                    if sub { !b } else { b },
                    sub,
                )
            }
            0x91 | 0xb1 | 0xd1 | 0xf1 => {
                let sub = i & (1 << 30) != 0;
                let imm = (((i >> 10) & 4095) << (((i >> 22) & 1) * 12)) as u64;
                add(
                    &mut flags,
                    i & (1 << 29) != 0,
                    a,
                    if sub { !imm } else { imm },
                    sub,
                )
            }
            0x8a | 0xaa | 0xca | 0xea | 0x92 | 0xb2 | 0xd2 | 0xf2 => {
                let rhs = if i & (1 << 28) != 0 {
                    mask(i)
                } else {
                    if i & 0xe0fc00 != 0 {
                        fail(here as u32, i, 0);
                    }
                    b
                };
                match (i >> 29) & 3 {
                    0 => a & rhs,
                    1 => a | rhs,
                    2 => a ^ rhs,
                    _ => {
                        flags = nz(a & rhs);
                        a & rhs
                    }
                }
            }
            0xba | 0xfa if i & 0x00e0fc00 == 0 => {
                let carry = flags & 2 != 0;
                add(&mut flags, true, a, if size == 3 { !b } else { b }, carry)
            }
            0xfa if i == 0xfa513042 => {
                if flags & 2 == 0 {
                    add(&mut flags, true, a, !b, true);
                } else {
                    flags = 2;
                }
                continue;
            }
            0x93 if i & 0xffe0fc00 == 0x93c0fc00 => (a << 1) | (b >> 63),
            0x93 | 0xb3 | 0xd3 => {
                let r = (i >> 16) & 63;
                let len = if shift >= r { shift - r + 1 } else { shift + 1 };
                let dest = if shift >= r { 0 } else { 64 - r };
                let bits = low(len) << dest;
                let part = a.rotate_right(r) & bits;
                match i >> 24 {
                    0x93 => ((part << (64 - len - dest)) as i64 >> (64 - len - dest)) as u64,
                    0xb3 => (x[d] & !bits) | part,
                    _ => part,
                }
            }
            0x9a if i & 0x00e00800 == 0x00800000 => {
                if condition(flags, i >> 12) {
                    a
                } else {
                    b + ((i >> 10) & 1) as u64
                }
            }
            0x9a if i & 0x00e00000 == 0x00c00000 => match shift {
                2 => {
                    if b == 0 {
                        0
                    } else {
                        a / b
                    }
                }
                3 => {
                    if b == 0 {
                        0
                    } else {
                        (a as i64).wrapping_div(b as i64) as u64
                    }
                }
                8 => a << b,
                9 => a >> b,
                10 => ((a as i64) >> b) as u64,
                11 => a.rotate_right(b as u32),
                _ => fail(here as u32, i, 0),
            },
            0x9b if i & 0xe00000 == 0 => {
                let c = x[(shift & 31) as usize];
                if shift >= 32 {
                    c - a * b
                } else {
                    c + a * b
                }
            }
            0x9b if i & 0xe0fc00 == 0xc07c00 => ((a as u128 * b as u128) >> 64) as u64,
            0xda if i & 0xfffffc00 == 0xdac01000 => a.leading_zeros() as u64,
            0xda if i & 0xfffffc00 == 0xdac00000 => a.reverse_bits(),
            0xd5 if i & !31 == 0xd53b4200 => (flags as u64) << 28,
            0xd5 if i & !31 == 0xd51b4200 => {
                flags = (x[d] >> 28) as u32 & 15;
                continue;
            }
            0xd5 if matches!(i, 0xd503201f | 0xd503203f | 0xd5033bbf) => continue,
            0xd5 if i == 0xd5033f5f => {
                exclusive = None;
                continue;
            }
            0x08 | 0x48 | 0x88 | 0xc8 if matches!(i & 0x3ffffc00, 0x085ffc00 | 0x08dffc00) => {
                if SCHEDULE && i & 0x00800000 == 0 {
                    exclusive = Some((a, size));
                }
                load(a, size)
            }
            0x08 | 0x48 | 0x88 | 0xc8 if i & 0x3fe0fc00 == 0x0800fc00 => {
                // A time slice or syscall handoff clears the local monitor.
                let success = !SCHEDULE || exclusive.take() == Some((a, size));
                if success {
                    store(a, size, x[d]);
                }
                if m != 31 {
                    x[m] = (!success) as u64;
                }
                continue;
            }
            0x08 | 0x48 | 0x88 | 0xc8 if i & 0x3ffffc00 == 0x089ffc00 => {
                store(a, size, x[d]);
                continue;
            }
            0x3c if i & 0x00a00c00 == 0x00800000 => {
                let at = a + signed(i >> 12, 9);
                if i & (1 << 22) == 0 {
                    store(at, 3, v[d]);
                    store(at + 8, 3, high[d]);
                } else {
                    v[d] = load(at, 3);
                    high[d] = load(at + 8, 3);
                }
                continue;
            }
            0x6e if i & 0xffe0fc00 == 0x6ee08c00 => {
                v[d] = 0u64.wrapping_sub((v[n] == v[m]) as u64);
                high[d] = 0u64.wrapping_sub((high[n] == high[m]) as u64);
                continue;
            }
            0x4e if i & !1023 == 0x4e080400 => {
                v[d] = v[n];
                high[d] = v[n];
                continue;
            }
            0x4e if i & !1023 == 0x4e083c00 => v[n],
            0x4e if i & !1023 == 0x4e183c00 => high[n],
            0x9e if i & !1023 == 0x9e670000 => {
                v[d] = a;
                high[d] = 0;
                continue;
            }
            0x9e if i & !1023 == 0x9e660000 => v[n],
            0x1e if i & !1023 == 0x1e260000 => v[n] as u32 as u64,
            0x9e if i & 0xffbffc00 == 0x9e220000 => {
                v[d] = if i & 0x400000 != 0 {
                    (a as i64 as f64).to_bits()
                } else {
                    (a as i64 as f32).to_bits() as u64
                };
                high[d] = 0;
                continue;
            }
            0x9e if i & 0xffbffc00 == 0x9e380000 => {
                if i & 0x400000 != 0 {
                    f64::from_bits(v[n]) as i64 as u64
                } else {
                    f32::from_bits(v[n] as u32) as i64 as u64
                }
            }
            0x1e | 0x1f => {
                let term = v[(shift & 31) as usize];
                let value = match i & !1023 {
                    0x1e624000 => Some((f64::from_bits(v[n]) as f32).to_bits() as u64),
                    0x1e22c000 => Some((f32::from_bits(v[n] as u32) as f64).to_bits()),
                    _ if i & 0x400000 != 0 => scalar64(i, v[n], v[m], term, &mut flags),
                    _ => scalar32(i, v[n], v[m], term, &mut flags),
                };
                if let Some(bits) = value {
                    v[d] = bits;
                    high[d] = 0;
                }
                continue;
            }
            0x0e if i == 0x0e205a52 => {
                v[18] = v[18].count_ones() as u64;
                continue;
            }
            0x0e if i == 0x0e31ba52 => continue,
            _ => fail(here as u32, i, x[4]),
        };
        if d != 31 {
            x[d] = result;
        }
    }
    if SCHEDULE {
        suspend!(1, 0);
    }
    fail(pc as u32, u32::MAX, limit)
}
