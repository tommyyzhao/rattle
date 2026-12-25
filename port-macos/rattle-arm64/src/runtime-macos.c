// The runtime of a program that this backend builds against the arm64 compiler's std, whose calls are macOS's own.
// It is `runtime.c` with the calls of `calls-macos.inc`, which `macos-calls.py` writes, in place of Linux's.
#include <copyfile.h>
#include <libproc.h>
#include <sys/attr.h>
#include <sys/event.h>
#define RATTLE_MACOS_CALLS
#include "runtime.c"
