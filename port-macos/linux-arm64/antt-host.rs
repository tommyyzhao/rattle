// SPDX-License-Identifier: Apache-2.0
//! Linux AArch64 host for the trusted, baseline Rattle compiler built
//! beside it. Rattle uses X4 for its stack. Preserve the system stack
//! and the initial thread's TLS for calls through the AnTT adapters.
#![deny(unsafe_op_in_unsafe_fn)]
mod native_shims;

use std::arch::asm;
use std::ffi::c_void;
use std::fs::File;
use std::io::{Read, Seek, SeekFrom};
use std::os::fd::AsRawFd;
use std::os::unix::ffi::OsStrExt;

unsafe extern "C" {
    fn mmap(addr: *mut c_void, len: usize, prot: i32, flags: i32, fd: i32, offset: i64) -> *mut u8;
    fn mprotect(addr: *mut c_void, len: usize, prot: i32) -> i32;
    fn getpagesize() -> i32;
    fn getrlimit(resource: i32, limits: *mut u64) -> i32;
}

const READ: i32 = 1;
const WRITE: i32 = 2;
const EXEC: i32 = 4;
const PRIVATE: i32 = 2;
const FIXED: i32 = 16;
const ANON: i32 = 32;
const STACK: usize = 64 << 20;

fn reserve(size: usize) -> *mut u8 {
    // SAFETY: A fresh anonymous reservation. The process ends with the compiler.
    let address = unsafe { mmap(std::ptr::null_mut(), size, 0, PRIVATE | ANON, -1, 0) };
    assert_ne!(address as isize, -1);
    address
}

fn word(buf: &[u8], off: usize) -> usize {
    usize::from_le_bytes(buf[off..off + 8].try_into().unwrap())
}

fn compiler() -> usize {
    let mut file = File::open(std::env::current_exe().unwrap().with_file_name("rattle-compiler.elf"))
        .expect("install the matching rattle-compiler.elf beside rattle-host");
    let len = file.metadata().unwrap().len() as usize;
    // A build with a different order would call the wrong native functions.
    // This guards against accidental mismatches, not untrusted inputs.
    let abi = include_bytes!("../shims.txt");
    let len = len.checked_sub(abi.len()).expect("truncated Rattle compiler");
    file.seek(SeekFrom::Start(len as u64)).unwrap();
    let mut trailer = vec![0; abi.len()];
    file.read_exact(&mut trailer).unwrap();
    assert!(trailer == abi, "incompatible Rattle compiler / AnTT host");
    file.rewind().unwrap();
    let mut h = [0u8; 4096];
    file.read_exact(&mut h).unwrap();
    assert_eq!(&h[..7], b"\x7fELF\x02\x01\x01");
    assert_eq!(&h[16..20], &[3, 0, 183, 0]);
    let entry = word(&h, 24);
    let offset = word(&h, 32);
    assert_eq!(&h[54..56], &[56, 0]);
    let count = u16::from_le_bytes([h[56], h[57]]) as usize;
    assert!(offset <= h.len() && count <= (h.len() - offset) / 56);
    let mut segments = Vec::new();
    let mut top = 0;
    for ph in h[offset..offset + count * 56].chunks_exact(56) {
        let kind = word(ph, 0) & 0xffff_ffff;
        assert_ne!(kind, 3);
        if kind != 1 { continue; }
        let flags = word(ph, 0) >> 32;
        let start = word(ph, 8);
        let (stored, memory) = (word(ph, 32), word(ph, 40));
        assert_eq!(flags, [4, 5, 6][segments.len()]);
        assert_eq!(start, word(ph, 16));
        assert!(start >= top && start % 16384 == 0 && stored <= memory);
        assert!(start <= len && stored <= len - start && memory != 0);
        top = start.checked_add(memory).unwrap();
        assert!(top <= 2 << 30);
        segments.push((start, stored, memory));
    }
    assert_eq!(segments.len(), 3);
    let (text, size, _) = segments[1];
    assert!(entry >= text && entry <= text + size && text + size - entry >= 80 && entry % 4 == 0);
    // Skip only the Linux initial-stack and page-size setup in entry.S.
    // The host supplies X4, and executes ADR X28 and the branch to start.
    file.seek(SeekFrom::Start((entry + 68) as u64)).unwrap();
    let mut prefix = [0; 12];
    file.read_exact(&mut prefix).unwrap();
    assert_eq!(u32::from_le_bytes(prefix[..4].try_into().unwrap()), 0x910003e4);
    assert_eq!(u32::from_le_bytes(prefix[4..8].try_into().unwrap()), 0x1000005c);
    assert_eq!(prefix[11] >> 2, 5);
    let base = reserve(top);
    for (i, (start, stored, memory)) in segments.into_iter().enumerate() {
        // SAFETY: checked disjoint ranges inside this host's reservation.
        // RX is a private read-only file mapping. Only the final segment
        // has a zero-filled tail. Rattle initializes its own RELA entries.
        unsafe {
            let at = base.add(start);
            if i == 2 {
                assert_eq!(mprotect(at.cast(), memory, READ | WRITE), 0);
                file.seek(SeekFrom::Start(start as u64)).unwrap();
                file.read_exact(std::slice::from_raw_parts_mut(at, stored)).unwrap();
            } else {
                assert_eq!(stored, memory);
                let prot = if i == 0 { READ } else { READ | EXEC };
                assert_eq!(mmap(at.cast(), memory, prot, PRIVATE | FIXED, file.as_raw_fd(), start as i64), at);
            }
        }
    }
    base as usize + entry + 72
}

fn initial_stack() -> usize {
    let args: Vec<_> = std::env::args_os().collect();
    let vars = std::env::vars_os().map(|(mut k, v)| { k.push("="); k.push(v); k });
    let mut strings = Vec::new();
    let mut vector = vec![args.len()];
    for list in [args, vars.collect()] {
        for value in list {
            vector.push(strings.len());
            strings.extend_from_slice(value.as_bytes());
            strings.push(0);
        }
        vector.push(usize::MAX);
    }
    let n = strings.len() + vector.len() * 8 + 65536;
    assert!(n < STACK / 2);
    let guard = 65536;
    let base = reserve(STACK + guard * 2) as usize + guard;
    let sp = (base + STACK + guard - n) & !15;
    let data = sp + vector.len() * 8 + 32;
    for addr in &mut vector[1..] {
        *addr = if *addr == usize::MAX { 0 } else { data + *addr };
    }
    // SAFETY: vector and strings fit above the aligned initial stack.
    unsafe {
        assert_eq!(mprotect(base as *mut c_void, STACK + guard, READ | WRITE), 0);
        std::ptr::copy_nonoverlapping(vector.as_ptr(), sp as *mut usize, vector.len());
        std::ptr::copy_nonoverlapping(strings.as_ptr(), data as *mut u8, strings.len());
    }
    sp
}

fn main() {
    let mut limits = [0u64; 2];
    // SAFETY: Linux AArch64 RLIMIT_STACK, with space for both values.
    unsafe {
        assert!(matches!(getpagesize(), 4096 | 16384));
        assert_eq!(getrlimit(3, limits.as_mut_ptr()), 0);
    }
    assert_eq!(limits[0], STACK as u64, "set ulimit -s 65536");
    let target = compiler();
    let stack = initial_stack();
    let table = native_shims::table();
    // SAFETY: only the paired Rattle compiler can use this private ABI.
    // Its main remains on this thread and terminates by exit_group.
    unsafe {
        asm!("br x16", in("x16") target, in("x4") stack, in("x27") table.as_ptr(), options(noreturn));
    }
}
