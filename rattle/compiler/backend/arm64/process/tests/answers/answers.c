// SPDX-License-Identifier: Apache-2.0
//
// What a reply leaves, as `../../src/Calls.antt`'s `Answers` says: X0 is -1, as wide as C's result, with the
// error's number in `errno` on a failure, and the result on a success; a buffer that the call fills is written no
// further than what it received, and no memory around it changes.
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>

long call_raw(void *function, long a0, long a1, long a2);  // the whole of X0
static int failures = 0;

static void check(int ok, const char *what) {
    printf("%s %s\n", ok ? "ok  " : "FAIL", what);
    if (!ok) failures++;
}

int main(void) {
    unsigned char area[300];
    char path[] = "/tmp/answers.XXXXXX";
    int f = mkstemp(path);
    write(f, "0123456789", 10);
    lseek(f, 0, SEEK_SET);

    // A read of more than there is: it receives 10 bytes, and writes no more.
    memset(area, 0xa5, sizeof area);
    long got = call_raw((void *)read, f, (long)(area + 100), 100);
    int around = 1;
    for (int i = 0; i < 300; i++) if ((i < 100 || i >= 110) && area[i] != 0xa5) around = 0;
    check(got == 10 && memcmp(area + 100, "0123456789", 10) == 0, "read gives what it received, and its count");
    check(around, "read writes nothing past what it received, and nothing before its buffer");

    // A failure of a function that gives a `long`: all of X0 is -1.
    errno = 0;
    memset(area, 0xa5, sizeof area);
    got = call_raw((void *)read, -1, (long)(area + 100), 100);
    int untouched = 1;
    for (int i = 0; i < 300; i++) if (area[i] != 0xa5) untouched = 0;
    check(got == -1 && errno == EBADF, "a failed read leaves -1 in X0 and EBADF in errno");
    check(untouched, "a failed read writes nothing");

    // A failure of one that gives an `int`: its low half is -1.
    errno = 0;
    got = call_raw((void *)close, -1, 0, 0);
    check((got & 0xffffffff) == 0xffffffff && errno == EBADF, "a failed close leaves -1 in X0's low half, and EBADF");

    // fstat fills its whole struct, and nothing after it.
    unsigned char st[sizeof(struct stat) + 64];
    memset(st, 0xa5, sizeof st);
    got = call_raw((void *)fstat, f, (long)st, 0);
    int after = 1;
    for (size_t i = sizeof(struct stat); i < sizeof st; i++) if (st[i] != 0xa5) after = 0;
    check(got == 0 && after, "fstat writes its struct, and nothing after it");

    // getsockname writes no more of the address than its room.
    int s = socket(AF_INET, SOCK_DGRAM, 0);
    unsigned char address[64]; memset(address, 0xa5, sizeof address);
    socklen_t room = 8;
    got = call_raw((void *)getsockname, s, (long)address, (long)&room);
    int past = 1;
    for (int i = 8; i < 64; i++) if (address[i] != 0xa5) past = 0;
    check(got == 0 && past, "getsockname writes no more than its room");

    unlink(path);
    printf("%d failed\n", failures);
    return failures != 0;
}
