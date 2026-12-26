//! The DEFLATE encoder: repeats found with a hash chain, written with the
//! fixed Huffman codes (RFC 1951 section 3.2.6), the dynamic codes
//! (section 3.2.7) or as stored blocks, whichever comes out shortest.
//! Tokens are packed in a u32 each — a literal byte, or a match of 3..=258
//! bytes at a distance of 1..=32768 — with up to one window
//! of tokens kept. The block sizes are worked out in bits from the
//! symbol counts, and only the form that wins is written.

use crate::{DIST_BASE, DIST_EXTRA, LENGTH_BASE, LENGTH_EXTRA};

/// How far back a repeat may start.
const WINDOW: usize = 32 * 1024;
/// The longest repeat one code can say.
const MAX_MATCH: usize = 258;
const MIN_MATCH: usize = 3;
/// How many earlier places with the same hash are tried for each position:
/// the cost of a search is bounded whatever the input.
const MAX_CHAIN: usize = 64;
const HASH_BITS: u32 = 15;
/// The most bytes in one stored block (its length field is 16 bits).
const MAX_STORED: usize = 65_535;
const NONE: u32 = u32::MAX;

/// Bits written from the least significant end of each byte up.
pub(crate) struct Bits {
    out: Vec<u8>,
    acc: u64,
    n: u32,
}

impl Bits {
    pub(crate) fn new(capacity: usize) -> Bits {
        Bits { out: Vec::with_capacity(capacity), acc: 0, n: 0 }
    }

    pub(crate) fn put(&mut self, value: u32, count: u32) {
        self.acc |= (value as u64) << self.n;
        self.n += count;
        if self.n >= 32 {
            self.out.extend_from_slice(&(self.acc as u32).to_le_bytes());
            self.acc >>= 32;
            self.n -= 32;
        }
    }

    /// A Huffman code, which is sent from its most significant bit.
    pub(crate) fn code(&mut self, code: u32, len: u32) {
        let reversed = code.reverse_bits() >> (32 - len);
        self.put(reversed, len);
    }

    pub(crate) fn finish(mut self) -> Vec<u8> {
        let bytes = self.n.div_ceil(8) as usize;
        self.out.extend_from_slice(&self.acc.to_le_bytes()[..bytes]);
        self.out
    }
}

/// The fixed code of a literal or length symbol 0..=287.
fn fixed(symbol: u32) -> (u32, u32) {
    match symbol {
        0..=143 => (0x30 + symbol, 8),
        144..=255 => (0x190 + symbol - 144, 9),
        256..=279 => (symbol - 256, 7),
        _ => (0xC0 + symbol - 280, 8),
    }
}

/// The code of a length 3..=258, less 257: the last base not above it.
pub(crate) fn length_code(len: usize) -> usize {
    const CODES: [u8; 256] = codes(&LENGTH_BASE, 3, 1);
    CODES[len - 3] as usize
}

/// The code of a distance 1..=32768: the last base not above it.
pub(crate) fn distance_code(distance: usize) -> usize {
    // From code 16 on, a base is 1 more than a multiple of 128.
    const NEAR: [u8; 256] = codes(&DIST_BASE, 1, 1);
    const FAR: [u8; 256] = codes(&DIST_BASE, 1, 128);
    if distance <= 256 { NEAR[distance - 1] as usize } else { FAR[(distance - 1) / 128] as usize }
}

/// For each `i`, the last place in `base` whose value is not above `first + i * step`.
const fn codes(base: &[u16], first: usize, step: usize) -> [u8; 256] {
    let mut table = [0u8; 256];
    let (mut i, mut code) = (0, 0);
    while i < 256 {
        while code + 1 < base.len() && base[code + 1] as usize <= first + i * step {
            code += 1;
        }
        table[i] = code as u8;
        i += 1;
    }
    table
}

/// How many bytes `a` and `b`, which are equally long, have in common at the start.
fn common_prefix(a: &[u8], b: &[u8]) -> usize {
    let mut len = 0;
    while let (Some(x), Some(y)) = (a.get(len..len + 8), b.get(len..len + 8)) {
        let x = u64::from_le_bytes([x[0], x[1], x[2], x[3], x[4], x[5], x[6], x[7]]);
        let y = u64::from_le_bytes([y[0], y[1], y[2], y[3], y[4], y[5], y[6], y[7]]);
        if x != y {
            return len + ((x ^ y).trailing_zeros() / 8) as usize;
        }
        len += 8;
    }
    len + a[len..].iter().zip(&b[len..]).take_while(|(x, y)| x == y).count()
}

/// Above this length we allocate a hash table; shorter inputs use a direct
/// backward scan so small payloads avoid allocating the 256 KiB hash chains.
const SMALL_DIRECT_LIMIT: usize = 256;

#[inline]
fn hash(bytes: &[u8]) -> usize {
    let v = (bytes[0] as u32) << 16 | (bytes[1] as u32) << 8 | bytes[2] as u32;
    (v.wrapping_mul(0x9E37_79B1) >> (32 - HASH_BITS)) as usize
}

/// For each hash, the latest place it was seen, and for each place in the
/// window, the place before it with the same hash.
struct Chains {
    head: Vec<u32>,
    prev: Vec<u32>,
}

impl Chains {
    fn for_len(len: usize) -> Chains {
        Chains { head: vec![NONE; 1 << HASH_BITS], prev: vec![NONE; len.min(WINDOW)] }
    }

    fn insert(&mut self, data: &[u8], at: usize) {
        if at + MIN_MATCH <= data.len() {
            let h = hash(&data[at..]);
            self.prev[at % WINDOW] = self.head[h];
            self.head[h] = at as u32;
        }
    }

    /// The longest earlier repeat of the bytes at `at`: (length, distance).
    fn longest(&self, data: &[u8], at: usize) -> Option<(usize, usize)> {
        if at + MIN_MATCH > data.len() {
            return None;
        }
        let limit = (data.len() - at).min(MAX_MATCH);
        let mut best: Option<(usize, usize)> = None;
        let mut candidate = self.head[hash(&data[at..])];
        let mut tries = 0;
        while candidate != NONE && tries < MAX_CHAIN {
            let from = candidate as usize;
            let distance = at - from;
            if distance > WINDOW {
                break;
            }
            // Only a repeat longer than the best so far counts, and it has the same byte at that length.
            let beat = best.map_or(MIN_MATCH - 1, |(l, _)| l);
            if data[from + beat] == data[at + beat] {
                let len = common_prefix(&data[from..from + limit], &data[at..at + limit]);
                if len > beat {
                    best = Some((len, distance));
                    if len == limit {
                        break;
                    }
                }
            }
            let next = self.prev[from % WINDOW];
            // Older places only: a slot reused for a newer place ends the chain.
            if next == NONE || next >= candidate {
                break;
            }
            candidate = next;
            tries += 1;
        }
        best
    }
}

/// Exact longest-match scan for short inputs without allocating hash chains.
fn longest_direct(data: &[u8], at: usize) -> Option<(usize, usize)> {
    if at == 0 || at + MIN_MATCH > data.len() {
        return None;
    }
    let limit = MAX_MATCH.min(data.len() - at);
    let (b0, b1, b2) = (data[at], data[at + 1], data[at + 2]);
    let mut best: Option<(usize, usize)> = None;
    let mut from = at;
    while from > 0 {
        from -= 1;
        if data[from] == b0 && data[from + 1] == b1 && data[from + 2] == b2 {
            let len =
                MIN_MATCH + data[from + MIN_MATCH..from + limit].iter().zip(&data[at + MIN_MATCH..at + limit]).take_while(|(a, b)| a == b).count();
            if best.is_none_or(|(l, _)| len > l) {
                best = Some((len, at - from));
                if len == limit {
                    break;
                }
            }
        }
    }
    best
}

/// The number of literal/length symbols (0..=285).
pub(crate) const NUM_LITLEN: usize = 286;
/// The number of distance symbols (0..=29).
pub(crate) const NUM_DIST: usize = 30;

/// The flag bit of a packed token: set for a match, clear for a literal.
const TOKEN_MATCH: u32 = 1 << 31;

/// Pack a literal byte into a token.
#[inline]
fn pack_literal(b: u8) -> u32 {
    b as u32
}

/// Pack a match of `len` bytes at `distance` back into a token. The length
/// 3..=258 fits in 8 bits after subtracting 3, and the distance 1..=32768
/// in 15 bits after subtracting 1; the flag bit tells them apart.
#[inline]
fn pack_match(len: usize, distance: usize) -> u32 {
    TOKEN_MATCH | ((len - MIN_MATCH) as u32) | (((distance - 1) as u32) << 8)
}

/// Whether a packed token is a match.
#[inline]
pub(crate) fn is_match(token: u32) -> bool {
    token & TOKEN_MATCH != 0
}

/// The literal byte of a packed token.
#[inline]
pub(crate) fn literal(token: u32) -> u8 {
    token as u8
}

/// The length of a match token.
#[inline]
pub(crate) fn match_len(token: u32) -> usize {
    (token & 0xFF) as usize + MIN_MATCH
}

/// The distance of a match token.
#[inline]
pub(crate) fn match_distance(token: u32) -> usize {
    ((token >> 8) & 0x7FFF) as usize + 1
}

/// Emit packed tokens in order. The repeat finder owns at most one window.
fn scan(data: &[u8]) -> impl Iterator<Item = u32> + '_ {
    let mut chains = (data.len() > SMALL_DIRECT_LIMIT).then(|| Chains::for_len(data.len()));
    let mut at = 0;
    std::iter::from_fn(move || {
        if at == data.len() {
            return None;
        }
        let found = match &chains {
            Some(index) => index.longest(data, at),
            None => longest_direct(data, at),
        };
        let (token, len) = match found {
            Some((len, distance)) => (pack_match(len, distance), len),
            None => (pack_literal(data[at]), 1),
        };
        if let Some(index) = &mut chains {
            for p in at..at + len {
                index.insert(data, p);
            }
        }
        at += len;
        Some(token)
    })
}

#[cfg(test)]
pub(crate) fn tokenize(data: &[u8]) -> Vec<u32> {
    scan(data).collect()
}

/// How many times each literal/length and distance symbol appears in the
/// tokens: the input the dynamic code builder works from.
pub(crate) struct Frequencies {
    pub(crate) litlen: [u64; NUM_LITLEN],
    pub(crate) dist: [u64; NUM_DIST],
}

impl Frequencies {
    pub(crate) fn new() -> Frequencies {
        Frequencies { litlen: [0; NUM_LITLEN], dist: [0; NUM_DIST] }
    }

    pub(crate) fn count(&mut self, token: u32) {
        if is_match(token) {
            let len = match_len(token);
            let distance = match_distance(token);
            self.litlen[257 + length_code(len)] += 1;
            self.dist[distance_code(distance)] += 1;
        } else {
            self.litlen[literal(token) as usize] += 1;
        }
    }
}

/// The number of bits the fixed-code block of these symbol counts needs:
/// the 3-bit header, each token's code and extra bits, and the
/// end-of-block symbol.
pub(crate) fn fixed_size_bits(freqs: &Frequencies) -> u64 {
    let mut bits = 3u64; // BFINAL and BTYPE
    for (s, &n) in freqs.litlen.iter().enumerate() {
        if n > 0 {
            let (_, len) = fixed(s as u32);
            bits += n * len as u64;
        }
    }
    // The length extra bits.
    for (l, &extra) in LENGTH_EXTRA.iter().enumerate() {
        bits += freqs.litlen[257 + l] * extra as u64;
    }
    // The distance codes are 5 bits each, plus their extra bits.
    for (d, &n) in freqs.dist.iter().enumerate() {
        if n > 0 {
            bits += n * (5 + DIST_EXTRA[d] as u64);
        }
    }
    // The end-of-block symbol.
    let (_, len) = fixed(256);
    bits += len as u64;
    bits
}

/// All of the tokens as one last block with the fixed codes.
fn fixed_block(tokens: impl Iterator<Item = u32>, size: usize) -> Vec<u8> {
    let mut bits = Bits::new(size);
    bits.put(1, 1); // the last block
    bits.put(1, 2); // fixed codes
    for token in tokens {
        if is_match(token) {
            let len = match_len(token);
            let distance = match_distance(token);
            let l = length_code(len);
            let (code, bits_len) = fixed(257 + l as u32);
            bits.code(code, bits_len);
            bits.put((len - LENGTH_BASE[l] as usize) as u32, LENGTH_EXTRA[l] as u32);
            let d = distance_code(distance);
            bits.code(d as u32, 5);
            bits.put((distance - DIST_BASE[d] as usize) as u32, DIST_EXTRA[d] as u32);
        } else {
            let (code, bits_len) = fixed(literal(token) as u32);
            bits.code(code, bits_len);
        }
    }
    let (code, bits_len) = fixed(256);
    bits.code(code, bits_len);
    bits.finish()
}

/// `data` as stored blocks: each a 3-bit header, padding to a byte, the
/// length and its complement, then the bytes as they are.
fn stored_blocks(data: &[u8]) -> Vec<u8> {
    let mut out = Vec::with_capacity(data.len() + 5 * (data.len() / MAX_STORED + 1));
    // Empty input is handled before the choice of block type.
    let mut pieces = data.chunks(MAX_STORED);
    while let Some(piece) = pieces.next() {
        out.push(u8::from(pieces.len() == 0)); // BFINAL, then BTYPE 00 and padding
        let len = piece.len() as u16;
        out.extend_from_slice(&len.to_le_bytes());
        out.extend_from_slice(&(!len).to_le_bytes());
        out.extend_from_slice(piece);
    }
    out
}

/// `data` as a raw DEFLATE stream (no zlib or gzip wrapper): the shortest
/// of stored blocks, one fixed-code block and one dynamic-code block. The
/// sizes of the fixed and dynamic forms are worked out in bits from the
/// symbol counts, and only the winning form is written.
pub fn deflate(data: &[u8]) -> Vec<u8> {
    if data.is_empty() {
        return vec![0x03, 0x00];
    }
    let mut tokens = Vec::with_capacity(data.len().min(WINDOW));
    let mut freqs = Frequencies::new();
    let mut replay = false;
    for token in scan(data) {
        freqs.count(token);
        if tokens.len() < WINDOW {
            tokens.push(token);
        } else {
            replay = true;
        }
    }
    let stored_len = data.len() + 5 * data.len().div_ceil(MAX_STORED).max(1);

    // The dynamic tables and the exact size of the dynamic block in bits.
    let tables = crate::dynamic::build_tables(&freqs);
    let dynamic_len = crate::dynamic::dynamic_size_bits(&tables, &freqs).div_ceil(8) as usize;
    let fixed_len = fixed_size_bits(&freqs).div_ceil(8) as usize;

    // No second scan for stored blocks. Otherwise replay only when the
    // token stream did not fit in the bounded buffer.
    if stored_len < fixed_len && stored_len <= dynamic_len {
        drop(tokens);
        return stored_blocks(data);
    }
    if replay {
        drop(tokens);
        encode(scan(data), &tables, dynamic_len, fixed_len)
    } else {
        encode(tokens.into_iter(), &tables, dynamic_len, fixed_len)
    }
}

fn encode(tokens: impl Iterator<Item = u32>, tables: &crate::dynamic::Tables, dynamic_len: usize, fixed_len: usize) -> Vec<u8> {
    if dynamic_len < fixed_len {
        crate::dynamic::write_dynamic(tokens, tables, dynamic_len)
    } else {
        fixed_block(tokens, fixed_len)
    }
}
