# SPDX-License-Identifier: Apache-2.0
"""Exercise the independent checker with the complete seeded library."""
from pathlib import Path
import argparse
import json
import runpy
import sys

from verify import ROOT, validate, proof_for, Reader, require


def reject(fn, *params):
    try:
        fn(*params)
    except ValueError:
        return
    raise AssertionError('expected rejection')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out', type=Path)
    parser.add_argument('--native', type=Path, default=ROOT.parent / 'linux-arm64')
    args = parser.parse_args()
    sys.path.insert(0, str(args.native.resolve()))
    native = runpy.run_path(str(args.native.resolve() / 'validate-leaves.py'))
    source = (args.out / 'library.rt').read_bytes()
    image = (args.out / 'library.wasm').read_bytes()
    terms, code = validate(native, source, image)
    require(terms == json.loads((args.out / 'terms.json').read_text()), 'frontend terms')
    proof = proof_for(terms, code, source, image)
    portable = (args.out / 'portable.antt').read_text()
    marker = 'pub source_0 :'
    require(proof[proof.index(marker):] == portable[portable.index(marker):], 'different obligations')
    for stop in range(len(image)):
        reject(validate, native, source, image[:stop])
    for old, new in [(b'leaf_0', b'leaf_1'), (b'\x20\x00\x0b', b'\x20\x01\x0b'),
                     (b'\x20\x01\x7c\x0b', b'\x20\x01\x7d\x0b'),
                     (b'\x54\x1b', b'\x53\x1b'), (b'\x42\x7f', b'\x42\x7e')]:
        require(old in image, 'missing mutation site')
        reject(validate, native, source, image.replace(old, new, 1))
    reject(validate, native, source, image + bytes([0, 2, 1, 120]))
    for suffix in [b'#[unconfined]\nfn main() {}', b'// hidden', b'\x00', source]:
        reject(validate, native, source + suffix, image)
    for bad in [b'\x80\0', b'\xff\x7f', b'\x80'*10, b'\x80'*9 + b'\x01']:
        reject(Reader(bad).integer, True)
    print('matched native terms and both proof generators, rejected', len(image), 'truncations and 14 mutations')


if __name__ == '__main__':
    main()
