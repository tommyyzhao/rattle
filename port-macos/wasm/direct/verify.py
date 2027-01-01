# SPDX-License-Identifier: Apache-2.0
"""Check a pure Rattle library and the complete emitted Wasm image."""
import argparse
import json
import re
import runpy
import sys
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def require(ok, message):
    if not ok:
        raise ValueError(message)


class Reader:
    def __init__(self, data):
        self.data = iter(data)

    def byte(self):
        b = next(self.data, None)
        require(b is not None, 'unexpected end of image')
        return b

    def expect(self, data):
        for b in data:
            require(self.byte() == b, 'unexpected module structure')

    def end(self):
        require(next(self.data, None) is None, 'trailing bytes')

    def integer(self, signed=False):
        value = 0
        previous = 0
        for shift in range(0, 64 if signed else 32, 7):
            b = self.byte()
            value |= (b & 127) << shift
            if b < 128:
                if shift:
                    require(b != 0 or (signed and previous & 64), 'redundant zero')
                    require(not signed or b != 127 or not previous & 64, 'redundant sign')
                if signed and b & 64:
                    value -= 1 << (shift + 7)
                if signed:
                    require(-(1 << 63) <= value < 1 << 63, 'invalid i64')
                else:
                    require(value < 1 << 32, 'invalid u32')
                return value
            previous = b
        raise ValueError('overlong integer')

    def vector(self):
        return bytes(self.byte() for _ in range(self.integer()))

    def section(self, tag, count):
        self.expect([tag])
        section = Reader(self.vector())
        require(section.integer() == count, 'wrong section count')
        return section


def expression(code):
    stack = []
    stream = Reader(code)
    while True:
        op = stream.byte()
        if op == 11:
            stream.end()
            require(len(stack) == 1 and isinstance(stack[0], str), 'invalid result stack')
            return stack[0]
        if op == 32:
            arg = stream.integer()
            require(arg < 2, 'invalid argument')
            stack.append(('first', 'second')[arg])
        elif op == 66:
            stack.append(f'(literal {stream.integer(True) % (1 << 64)})')
        elif op == 27:
            require(len(stack) >= 3 and isinstance(stack[-1], tuple), 'invalid select')
            x, y = stack.pop()
            right, left = stack.pop(), stack.pop()
            require(isinstance(left, str) and isinstance(right, str), 'invalid select arms')
            stack.append(f'(choose {x} {y} {left} {right})')
        else:
            require(len(stack) >= 2, 'stack underflow')
            y, x = stack.pop(), stack.pop()
            require(isinstance(x, str) and isinstance(y, str), 'expected words')
            if op == 84:
                stack.append((x, y))
            elif 124 <= op <= 126:
                name = ('plus', 'minus', 'times')[op - 124]
                stack.append(f'({name} {x} {y})')
            else:
                require(131 <= op <= 133 and (x, y) == ('first', 'second'), 'unsupported opcode or arguments')
                stack.append(('and_ab', 'or_ab', 'xor_ab')[op - 131])


def bodies(image, names):
    reader = Reader(image)
    reader.expect(b'\0asm\1\0\0\0\1\7\1\x60\2\x7e\x7e\1\x7e')
    functions = reader.section(3, len(names))
    functions.expect(bytes(len(names)))
    functions.end()
    exports = reader.section(7, len(names))
    for i, name in enumerate(names):
        require(exports.vector() == name.encode(), 'wrong export name')
        exports.expect([0])
        require(exports.integer() == i, 'wrong export index')
    exports.end()
    code = reader.section(10, len(names))
    reader.end()
    result = []
    for name in names:
        body = code.vector()
        require(2 <= len(body) <= 196 and body[0] == 0, 'bad body length or locals')
        result.append(body[1:])
    code.end()
    return result


def vector(data):
    return '[ ' + ', '.join(map(str, data)) + ' ]'


def balanced(xs, op):
    if len(xs) == 1:
        return xs[0]
    mid = len(xs) // 2
    return '(' + balanced(xs[:mid], op) + op + balanced(xs[mid:], op) + ')'


def chunks(data):
    return balanced([vector(data[i:i+48]) for i in range(0, len(data), 48)], ' ++ ')


def proof_for(terms, code, source, image):
    proof = (ROOT / 'formal/Wasm.antt').read_text()
    proof = proof.replace('use value,', 'use Expr, value,').replace('use bit_and,', 'use zero, suc, ◌/◌, bit_and,')
    proof = proof.replace('use List,', 'use ◌++◌, List,').replace('pub data Slot',
        'from IntegerFlags.Source use spelling, decimal\n\npub data Slot')
    proof += (ROOT / 'direct/Format.antt').read_text()
    n = len(terms)
    parts = source.split(b'\n\n')
    require(len(parts) == n, 'expected canonical source layout')
    entries, bodies = [], []
    for i, (name, body) in enumerate(zip(terms, code, strict=True)):
        term = terms[name]
        key = vector(name.encode())
        raw = vector(parts[i] + (b'\n' if i + 1 < n else b''))
        entries.append(f'(entry {key} {i})')
        bodies.append(f'(body {vector(body)})')
        proof += f"""
pub source_{i} : declaration {key} {term} ≡ {raw}
unfolding declaration spelling decimal
source_{i} = refl

pub check_{i} : (a b : ℕ) →
  run a b {vector(body)} (stack []) ≡ done (value a b {term})
unfolding run step finish pick binary value
check_{i} a b = refl
"""
    def total(xs):
        return balanced(['(size ' + x + ')' for x in xs], ' + ')

    segments = [f'header {n} {total(entries)}', *entries, f'code_header {n} {total(bodies)}', *bodies]
    proof += f"""
pub image_bytes : {balanced(segments, ' ++ ')} ≡ {chunks(image)}
unfolding header code_header size zeros body entry sized leb
image_bytes = refl
"""
    return proof


def validate(native, source, image):
    require(len(source) <= 262144 and len(image) <= 131072, 'oversized input')
    text = source.decode('ascii')
    require(not re.search(r'#\[unconfined|\bensures\b|/|[^\x20-\x7e\t\r\n]', text), 'unexpected source')
    terms = native['functions'](text + '\n#[unconfined]\nfn main() {}\n')
    require(1 <= len(terms) <= 256 and all(len(n) <= 63 and n != 'main' for n in terms), 'invalid exports')
    code = bodies(image, terms)
    for name, body in zip(terms, code, strict=True):
        require(expression(body) == terms[name], 'term mismatch for ' + name)
    return terms, code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('library', type=Path)
    parser.add_argument('image', type=Path)
    parser.add_argument('--native', type=Path, default=ROOT.parent / 'linux-arm64')
    parser.add_argument('--antt', type=Path)
    parser.add_argument('--negative', action='store_true')
    args = parser.parse_args()
    sys.path.insert(0, str(args.native.resolve()))
    native = runpy.run_path(str(args.native.resolve() / 'validate-leaves.py'))
    source, image = args.library.read_bytes(), args.image.read_bytes()
    terms, code = validate(native, source, image)
    proof = proof_for(terms, code, source, image)
    if args.negative:
        require(args.antt and code[0] == bytes([32, 0, 11]), 'control needs an identity first')
        wrong = proof_for(terms, [bytes([32, 1, 11]), *code[1:]], source, image)
        native['expect_rejection'](args.antt.resolve(), wrong, 18 + 2 * len(code), 'check_0')
    if args.antt:
        native['check_module'](args.antt.resolve(), proof, 18 + 2 * len(code))
    print(json.dumps(dict(exports=len(code), sourceSha256=sha256(source).hexdigest(),
                          wasmSha256=sha256(image).hexdigest(), antt=bool(args.antt),
                          negative=args.negative, proofSha256=sha256(proof.encode()).hexdigest())))


if __name__ == '__main__':
    main()
