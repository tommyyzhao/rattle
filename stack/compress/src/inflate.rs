//! The DEFLATE decoder (RFC 1951): stored, fixed and dynamic blocks, with a
//! limit on the output. Decode fixed codes by range and short dynamic codes
//! by lookup. For longer codes, walk counts as in Mark Adler's puff.

use crate::{DIST_BASE, DIST_EXTRA, Error, LENGTH_BASE, LENGTH_EXTRA};

const MAX_BITS: usize = 15;
const FAST_BITS: u32 = 9;
const FAST_SIZE: usize = 1 << FAST_BITS;
const FAST_MASK: u64 = (FAST_SIZE as u64) - 1;

struct Input<'a> {
    data: &'a [u8],
    pos: usize,
    buf: u64,
    count: u32,
}

impl Input<'_> {
    #[inline]
    fn refill(&mut self) {
        if self.count <= 56 && self.pos + 8 <= self.data.len() {
            let mut b = [0u8; 8];
            b.copy_from_slice(&self.data[self.pos..self.pos + 8]);
            // Only count whole bytes that fit. Any high bits of the next
            // byte are read again unchanged when we refill.
            self.buf |= u64::from_le_bytes(b) << self.count;
            let take = ((64 - self.count) / 8) as usize;
            self.pos += take;
            self.count += (take as u32) * 8;
        } else {
            while self.count <= 56 && self.pos < self.data.len() {
                self.buf |= (self.data[self.pos] as u64) << self.count;
                self.pos += 1;
                self.count += 8;
            }
        }
    }

    #[inline]
    fn bits(&mut self, need: u32) -> Result<u32, Error> {
        if need == 0 {
            return Ok(0);
        }
        if self.count < need {
            self.refill();
            if self.count < need {
                return Err(Error::Truncated);
            }
        }
        let value = (self.buf & ((1u64 << need) - 1)) as u32;
        self.buf >>= need;
        self.count -= need;
        Ok(value)
    }

    // Read-ahead may include bytes of a stored block or a gzip trailer.
    #[inline]
    fn consumed_pos(&self) -> usize {
        self.pos - (self.count / 8) as usize
    }

    #[inline]
    fn align_byte(&mut self) {
        self.pos = self.consumed_pos();
        self.buf = 0;
        self.count = 0;
    }
}

/// A canonical Huffman code: a direct lookup table for codes up to `FAST_BITS`
/// bits (packing `(len << 16) | symbol`), plus counts per length and symbols
/// in code order for codes longer than `FAST_BITS`.
struct Huffman {
    fast: [u32; FAST_SIZE],
    count: [u16; MAX_BITS + 1],
    symbol: Vec<u16>,
}

impl Huffman {
    /// The code with these lengths (0: the symbol is not used). Refuses a
    /// table with more codes of some length than there is room for.
    fn new(lengths: &[u8]) -> Result<Huffman, Error> {
        let mut count = [0u16; MAX_BITS + 1];
        for &len in lengths {
            count[len as usize] += 1;
        }
        let mut left: i32 = 1;
        for &c in &count[1..] {
            left = (left << 1) - c as i32;
            if left < 0 {
                return Err(Error::Invalid);
            }
        }
        let mut offset = [0u16; MAX_BITS + 2];
        let mut next_code = [0u32; MAX_BITS + 1];
        let mut code: u32 = 0;
        for len in 1..=MAX_BITS {
            offset[len + 1] = offset[len] + count[len];
            if len > 1 {
                code = (code + count[len - 1] as u32) << 1;
            }
            next_code[len] = code;
        }
        let mut fast = [0u32; FAST_SIZE];
        let mut symbol = vec![0u16; lengths.len()];
        for (s, &len) in lengths.iter().enumerate() {
            if len != 0 {
                let l = len as usize;
                symbol[offset[l] as usize] = s as u16;
                offset[l] += 1;
                if l as u32 <= FAST_BITS {
                    let c = next_code[l];
                    next_code[l] += 1;
                    // Reverse the `l` code bits to match LSB-first stream order.
                    let rev = (c.reverse_bits() >> (32 - l)) as usize;
                    let step = 1usize << l;
                    let entry = ((l as u32) << 16) | (s as u32);
                    let mut idx = rev;
                    while idx < FAST_SIZE {
                        fast[idx] = entry;
                        idx += step;
                    }
                }
            }
        }
        Ok(Huffman { fast, count, symbol })
    }

    #[inline]
    fn decode(&self, input: &mut Input) -> Result<u16, Error> {
        if input.count < FAST_BITS {
            input.refill();
        }
        let entry = self.fast[(input.buf & FAST_MASK) as usize];
        if entry != 0 {
            let len = entry >> 16;
            if len > input.count {
                return Err(Error::Truncated);
            }
            input.buf >>= len;
            input.count -= len;
            return Ok((entry & 0xFFFF) as u16);
        }
        self.decode_slow(input)
    }

    fn decode_slow(&self, input: &mut Input) -> Result<u16, Error> {
        let (mut code, mut first, mut index) = (0i32, 0i32, 0i32);
        for len in 1..=MAX_BITS {
            code |= input.bits(1)? as i32;
            let count = self.count[len] as i32;
            if code - count < first {
                return Ok(self.symbol[(index + code - first) as usize]);
            }
            index += count;
            first = (first + count) << 1;
            code <<= 1;
        }
        Err(Error::Invalid)
    }
}

// Fixed blocks use the same code on every call. Decode the four canonical
// intervals directly instead of allocating and filling two lookup tables.
enum Codes<'a> {
    Literals,
    Distances,
    Dynamic(&'a Huffman),
}

impl Codes<'_> {
    fn decode(&self, input: &mut Input) -> Result<u16, Error> {
        match self {
            Codes::Dynamic(table) => table.decode(input),
            Codes::Distances => {
                let d = input.bits(5)?.reverse_bits() >> 27;
                if d >= 30 {
                    // The original incomplete code rejects this only after
                    // reading MAX_BITS. Preserve Truncated on shorter input.
                    input.bits(10)?;
                    return Err(Error::Invalid);
                }
                Ok(d as u16)
            }
            Codes::Literals => {
                if input.count < 9 {
                    input.refill();
                }
                // RFC 1951 section 3.2.6, with codes left-aligned to nine bits.
                // The final symbol may occupy only seven of the nine bits.
                let top = (input.buf as u32).reverse_bits() >> 23;
                let (symbol, bits) = if top < 96 {
                    (256 + (top >> 2), 7)
                } else if top < 384 {
                    ((top >> 1) - 48, 8)
                } else if top < 400 {
                    (280 + (top >> 1) - 192, 8)
                } else {
                    (144 + top - 400, 9)
                };
                input.bits(bits)?;
                Ok(symbol as u16)
            }
        }
    }
}

/// The order code length codes are sent in (RFC 1951 section 3.2.7).
const ORDER: [usize; 19] = [16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15];

fn dynamic(input: &mut Input) -> Result<(Huffman, Huffman), Error> {
    let nlen = input.bits(5)? as usize + 257;
    let ndist = input.bits(5)? as usize + 1;
    let ncode = input.bits(4)? as usize + 4;
    if nlen > 286 || ndist > 30 {
        return Err(Error::Invalid);
    }
    let mut code_lengths = [0u8; 19];
    for &i in &ORDER[..ncode] {
        code_lengths[i] = input.bits(3)? as u8;
    }
    let lencode = Huffman::new(&code_lengths)?;
    let mut lengths = vec![0u8; nlen + ndist];
    let mut i = 0;
    while i < nlen + ndist {
        let symbol = lencode.decode(input)?;
        let (value, times) = match symbol {
            0..=15 => (symbol as u8, 1),
            16 => (*lengths[..i].last().ok_or(Error::Invalid)?, 3 + input.bits(2)? as usize),
            17 => (0, 3 + input.bits(3)? as usize),
            18 => (0, 11 + input.bits(7)? as usize),
            _ => return Err(Error::Invalid),
        };
        if i + times > nlen + ndist {
            return Err(Error::Invalid);
        }
        lengths[i..i + times].fill(value);
        i += times;
    }
    // A block must be able to end.
    if lengths[256] == 0 {
        return Err(Error::Invalid);
    }
    Ok((Huffman::new(&lengths[..nlen])?, Huffman::new(&lengths[nlen..])?))
}

#[inline]
fn copy_match(out: &mut Vec<u8>, distance: usize, len: usize) {
    let from = out.len() - distance;
    if distance >= len {
        out.extend_from_within(from..from + len);
    } else if distance == 1 {
        let byte = out[from];
        out.resize(out.len() + len, byte);
    } else {
        // Seed the repeat with one full period. Each subsequent copy
        // reads an already materialized prefix and at most doubles it.
        out.reserve(len);
        out.extend_from_within(from..from + distance);
        let mut copied = distance;
        while copied < len {
            let chunk = copied.min(len - copied);
            out.extend_from_within(from..from + chunk);
            copied += chunk;
        }
    }
}

fn codes(input: &mut Input, out: &mut Vec<u8>, max: usize, lit: Codes<'_>, dist: Codes<'_>) -> Result<(), Error> {
    loop {
        let symbol = lit.decode(input)? as usize;
        if symbol < 256 {
            if out.len() >= max {
                return Err(Error::TooLarge);
            }
            out.push(symbol as u8);
        } else if symbol == 256 {
            return Ok(());
        } else {
            let l = symbol - 257;
            if l >= LENGTH_BASE.len() {
                return Err(Error::Invalid);
            }
            let len = LENGTH_BASE[l] as usize + input.bits(LENGTH_EXTRA[l] as u32)? as usize;
            let d = dist.decode(input)? as usize;
            if d >= DIST_BASE.len() {
                return Err(Error::Invalid);
            }
            let distance = DIST_BASE[d] as usize + input.bits(DIST_EXTRA[d] as u32)? as usize;
            if distance > out.len() {
                return Err(Error::Distance);
            }
            if len > max - out.len() {
                return Err(Error::TooLarge);
            }
            copy_match(out, distance, len);
        }
    }
}

/// Decodes the stream at the start of `data`: the output, and how many bytes
/// of `data` it took.
pub(crate) fn inflate_prefix(data: &[u8], max: usize) -> Result<(Vec<u8>, usize), Error> {
    let mut input = Input { data, pos: 0, buf: 0, count: 0 };
    let mut out = Vec::new();
    loop {
        let last = input.bits(1)? == 1;
        match input.bits(2)? {
            0 => {
                // The rest of the current byte is padding.
                input.align_byte();
                let head = data.get(input.pos..input.pos + 4).ok_or(Error::Truncated)?;
                let len = u16::from_le_bytes([head[0], head[1]]);
                let nlen = u16::from_le_bytes([head[2], head[3]]);
                if len != !nlen {
                    return Err(Error::Invalid);
                }
                input.pos += 4;
                let bytes = data.get(input.pos..input.pos + len as usize).ok_or(Error::Truncated)?;
                if bytes.len() > max - out.len() {
                    return Err(Error::TooLarge);
                }
                out.extend_from_slice(bytes);
                input.pos += len as usize;
            }
            1 => {
                codes(&mut input, &mut out, max, Codes::Literals, Codes::Distances)?;
            }
            2 => {
                let (lit, dist) = dynamic(&mut input)?;
                codes(&mut input, &mut out, max, Codes::Dynamic(&lit), Codes::Dynamic(&dist))?;
            }
            _ => return Err(Error::Invalid),
        }
        if last {
            return Ok((out, input.consumed_pos()));
        }
    }
}

/// Decodes a whole raw DEFLATE stream, refusing an output longer than `max`
/// bytes and bytes after the last block.
pub fn inflate(data: &[u8], max: usize) -> Result<Vec<u8>, Error> {
    let (out, used) = inflate_prefix(data, max)?;
    if used != data.len() {
        return Err(Error::Trailing);
    }
    Ok(out)
}
