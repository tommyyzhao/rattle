//! What the compiler calls, for its executable to link.
mod shims;
// The same, named as the compiler that builds itself names them, for the library that its executable loads.
mod native_shims;

#[global_allocator]
static ALLOCATOR: mimalloc::MiMalloc = mimalloc::MiMalloc;
