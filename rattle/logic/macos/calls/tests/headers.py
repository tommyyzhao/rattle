#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""headers.py ANTT, in the laid out logic/macos/calls: compares each row of macOS's calls with Apple's own headers.

AnTT evaluates the table, and clang then has to agree on every function's arguments: how many there are, which are
32 bits wide, which are pointers and whether they are const, the size of each struct, and where `...` starts. It also
has to agree on each command's number. This shows nothing about what a function does."""
import os, re, subprocess, sys, tempfile
antt = os.path.abspath(sys.argv[1])

# The name in C of each number that a row fixes.
NUMBERS = {
    "fcntl_getfd": ["F_GETFD"], "fcntl_setfd": ["F_SETFD"], "fcntl_getfl": ["F_GETFL"], "fcntl_setfl": ["F_SETFL"],
    "fcntl_getpath": ["F_GETPATH"], "fcntl_fullfsync": ["F_FULLFSYNC"], "fcntl_dupfd_cloexec": ["F_DUPFD_CLOEXEC"],
    "ioctl_tiocgeta": ["TIOCGETA"], "ioctl_fionbio": ["FIONBIO"], "sysconf": ["_SC_NPROCESSORS_ONLN"],
    "fcopyfile_data": ["0", "COPYFILE_DATA"], "sigprocmask_block": ["SIG_BLOCK"], "kevent_change": ["0", "0", "0"]}
# These pass a null pointer as a number, at the index that the row's command fixes to 0 or its test holds at 0.
NULLS = {("fcopyfile_data", 2): r"has_command 2 \(0 ∷", ("sigprocmask_block", 2): r"at_most 2 0\b",
         ("kevent_change", 3): r"has_command 3 \(0 ∷", ("kevent_change", 5): r"has_command 3 \(0 ∷ 0 ∷ 0 ∷"}
LEVELS = {"ip": "IPPROTO_IP", "ipv6": "IPPROTO_IPV6"}
OPTIONS = {
    "reuseaddr": "SO_REUSEADDR", "broadcast": "SO_BROADCAST", "nosigpipe": "SO_NOSIGPIPE", "error": "SO_ERROR",
    "rcvtimeo": "SO_RCVTIMEO", "sndtimeo": "SO_SNDTIMEO", "nodelay": "TCP_NODELAY", "ip_ttl": "IP_TTL",
    "ip_multicast_ttl": "IP_MULTICAST_TTL", "ip_multicast_loop": "IP_MULTICAST_LOOP",
    "ip_add_membership": "IP_ADD_MEMBERSHIP", "ip_drop_membership": "IP_DROP_MEMBERSHIP", "ipv6_v6only": "IPV6_V6ONLY",
    "ipv6_multicast_loop": "IPV6_MULTICAST_LOOP", "ipv6_add_membership": "IPV6_JOIN_GROUP",
    "ipv6_drop_membership": "IPV6_LEAVE_GROUP"}
VALUES = {"timeo": "struct timeval", "ipv6_add_membership": "struct ipv6_mreq", "ipv6_drop_membership": "struct ipv6_mreq",
          "ip_add_membership": "struct ip_mreq", "ip_drop_membership": "struct ip_mreq"}

def numbers_of(name):
    if name in NUMBERS: return NUMBERS[name]
    option = re.sub(r"^[gs]etsockopt_", "", name)
    level = "IPPROTO_TCP" if option == "nodelay" else LEVELS.get(option.split("_")[0], "SOL_SOCKET")
    return [level, OPTIONS[option]]

text = subprocess.run([antt, "nf", "--whole", "src/Calls.antt", "every_row"], capture_output=True, text=True)
if text.returncode: sys.exit(text.stdout + text.stderr)
rows = re.split(r"record \{\s*name\s*=\s*", " ".join(text.stdout.split()))[1:]
checks = []; seen = []
for row in rows:
    name = re.match(r'"(\w+)"', row)[1]; symbol = re.search(r'symbol\s*=\s*"(\w+)"', row)[1]
    fixed = re.search(r"fixed\s*=\s*(?:Option\.)?(none|some (\d+))", row)
    kinds = re.search(r"kinds\s*=\s*(.*?);\s*test\s*=", row)[1]
    command = re.search(r"has_command (\d+) \(?\[?(.*?)\[?\]", row.split("test")[-1])
    kinds = [k.strip(" ()[]") for k in re.split(r"∷|,", kinds)]; kinds = [k for k in kinds if k]
    seen.append(name)
    count = len(kinds) if fixed[1] == "none" else int(fixed[2])
    checks.append(f'static_assert(Function<decltype({symbol})>::count == {count}, "{name}: how many arguments");')
    checks.append(f'static_assert(Function<decltype({symbol})>::open == {str(fixed[1] != "none").lower()}, "{name}: ...");')
    result = re.search(r"result\s*=\s*(?:\w+\.)*(\w+)", row)[1]
    checks.append(f'static_assert(sizeof(Function<decltype({symbol})>::result) == {8 if result == "wide" else 4}, "{name}: its result");')
    for i, kind in enumerate(kinds[:count]):
        kind = re.sub(r"\b(?:\w+\.)+(?=\w)", "", kind); word = kind.split()[0]
        # C has no `const` for this one's request, which the manual says is only read.
        if (symbol, i) == ("getattrlistbulk", 1): word = "output"
        if (name, i) in NULLS:
            word = "null"
            if not re.search(NULLS[name, i], row.split("test")[-1]): checks.append(f'static_assert(false, "{name}: a null pointer that its test lets be another");')
        size = re.search(r"fixed (\d+)", kind); size = size[1] if size else "0"
        item = re.search(r"items \d+ (\d+)", kind); item = item[1] if item else "0"
        checks.append(f'static_assert(fits<Function<decltype({symbol})>::at<{i}>>(Kind::{word}, {size}, {item}), "{name}: argument {i}");')
    if command:
        values = [v for v in re.findall(r"\d+", command[2])]; wanted = numbers_of(name)
        for v, c in zip(values, wanted): checks.append(f'static_assert((unsigned long){c} == {v}ul, "{name}: {c}");')
        if name.startswith("setsockopt"):
            option = name[len("setsockopt_"):]
            kind = next((t for k, t in VALUES.items() if option.endswith(k)), "int")
            checks.append(f'static_assert(sizeof({kind}) == {values[3]}, "{name}: the size of its value");')
if len(seen) < 60: sys.exit(f"read only {len(seen)} rows")

source = r'''
#include <tuple>
#include <type_traits>
#include <copyfile.h>
#include <fcntl.h>
#include <libproc.h>
#include <signal.h>
#include <poll.h>
#include <time.h>
#include <unistd.h>
#include <sys/attr.h>
#include <sys/event.h>
#include <sys/file.h>
#include <sys/ioctl.h>
#include <sys/random.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/uio.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <stdio.h>
#include <termios.h>
template <class F> struct Function;
template <class R, class... A> struct Function<R(A...)> {
  using result = R;
  static constexpr int count = sizeof...(A); static constexpr bool open = false;
  template <int i> using at = std::tuple_element_t<i, std::tuple<A...>>;
};
template <class R, class... A> struct Function<R(A..., ...)> {
  using result = R;
  static constexpr int count = sizeof...(A); static constexpr bool open = true;
  template <int i> using at = std::tuple_element_t<i, std::tuple<A...>>;
};
template <class R, class... A> struct Function<R(A...) noexcept> : Function<R(A...)> {};
enum class Kind { narrow, wide, path, input, output, updated, null };
// 0 for `void`, and for a struct that the headers don't define, as `copyfile_state_t` points to.
template <class T, class = void> struct Size { static constexpr int value = 0; };
template <class T> struct Size<T, std::void_t<decltype(sizeof(T))>> { static constexpr int value = sizeof(T); };
template <class T> constexpr int size_of() { return Size<T>::value; }
// A void * or char * says nothing of a size, and `utimensat` and `pipe` take two of what they name.
template <class T> constexpr bool fits(Kind kind, int size, int item) {
  if (kind == Kind::null) return std::is_pointer_v<T>;
  if constexpr (std::is_pointer_v<T>) {
    using To = std::remove_pointer_t<T>; constexpr bool fixed = std::is_const_v<To>; constexpr int own = size_of<std::remove_cv_t<To>>();
    if (kind == Kind::path) return fixed && own == 1;
    if (kind == Kind::input) { if (!fixed) return false; }
    else if (kind == Kind::output || kind == Kind::updated) { if (fixed) return false; }
    else return false;
    if (own <= 1) return true;
    if (own == 16 && size == 128) return true;  // a sockaddr stands for any socket's address
    if (own == 16 && item == 1) return true;
    return size ? size == own || size == 2 * own : item == own;
  } else return (kind == Kind::narrow && sizeof(T) <= 4) || (kind == Kind::wide && sizeof(T) == 8);
}
static_assert(O_NOCTTY == 0x20000 && O_CREAT == 0x200 && O_ASYNC == 0x40);
static_assert((O_ACCMODE | O_NONBLOCK | O_APPEND | O_SYNC | O_NOFOLLOW | O_CREAT | O_TRUNC | O_EXCL | O_NOCTTY | O_DIRECTORY | O_DSYNC | O_CLOEXEC) == 0x1520f8f);
static_assert((MSG_PEEK | MSG_WAITALL | MSG_DONTWAIT) == 0xc2 && (MSG_DONTWAIT | MSG_NOSIGNAL) == 0x80080);
static_assert((LOCK_SH | LOCK_EX | LOCK_NB | LOCK_UN) == 15 && (RENAME_SWAP | RENAME_EXCL) == 6);
static_assert(AF_UNIX == 1 && AF_INET == 2 && AF_INET6 == 30 && SOCK_STREAM == 1 && SOCK_DGRAM == 2 && IPPROTO_UDP == 17);
#include <cstddef>
// `Messages` reads these as Linux's, which they share but for their sizes.
static_assert(sizeof(struct msghdr) == 48 && offsetof(struct msghdr, msg_namelen) == 8 && offsetof(struct msghdr, msg_iov) == 16
    && offsetof(struct msghdr, msg_iovlen) == 24 && sizeof(((struct msghdr *)0)->msg_iovlen) == 4
    && offsetof(struct msghdr, msg_control) == 32 && offsetof(struct msghdr, msg_controllen) == 40
    && sizeof(((struct msghdr *)0)->msg_controllen) == 4 && offsetof(struct msghdr, msg_flags) == 44 && sizeof(struct iovec) == 16);
static_assert(sizeof(sigset_t) == 4 && SIG_BLOCK == 1 && COPYFILE_DATA == 8 && PROC_PIDPATHINFO_MAXSIZE == 4096);
static_assert(sizeof(struct stat) == 144 && sizeof(struct termios) == 72 && sizeof(sockaddr_storage) == 128 && PATH_MAX == 1024);
'''
with tempfile.TemporaryDirectory() as folder:
    file = f"{folder}/check.cc"; open(file, "w").write(source + "\n".join(checks) + "\nint main() {}\n")
    found = subprocess.run(["clang++", "-std=c++17", "-ferror-limit=0", "-Wno-everything", "-fsyntax-only", file], capture_output=True, text=True)
errors = [l for l in found.stderr.splitlines() if "error:" in l]
print(*errors, sep="\n") if errors else None
print(f"{len(rows)} functions, {len(checks)} facts, {len(errors)} wrong")
sys.exit(bool(errors))
