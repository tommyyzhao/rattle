# Integer linear classifier

This example runs one fully connected layer on a batch of unsigned byte
vectors. Each class has signed byte weights and a signed 32-bit bias.
The program writes all scores and the zero-based index of the highest
score for each row. The first class wins a tie.

From `port-macos` with the native compiler built, run

```sh
./compile.sh examples/inference/linear.rt build/linear
./compile.sh --proved examples/inference/linear.rt build/linear-base
python3 examples/inference/test_linear.py build/linear build/linear-base
```

The test checks stdin and file input against a Python integer reference.
Both builds are execution tests. Neither checks a proof of the classifier.

## Choosing an input

Pipe a batch to `build/linear`, or use `build/linear --file batch.bin`
with a regular file. Both accept the same bytes. Keep the file unchanged
while the command runs. The length checks cannot detect same-size edits.

For a single row, file mode reads the input vector at the end of the
file first. It then scores groups of classes with at most 64 KiB of
weights in memory at once. For two to sixteen rows it uses the same
strategy if the weights saved occupy more space than all input rows
after the first. Larger batches use the streaming path to bound the
number of separate output buffers and writes.
Each group scores every row before the next group replaces it. The
biases, input rows and output still need space.

Stdin and all other files keep the model in memory and read whole
input rows into a reusable buffer of at most 64 KiB. Use stdin for pipes.

## Binary format

Supply one batch and close the stream. All multi-byte integers are
little-endian. There is no padding.

| Input field | Encoding |
|---|---|
| Rows, width, classes | Three unsigned 16-bit integers |
| Biases | One signed 32-bit integer per class |
| Weights | One row of width signed bytes per class, in two's complement |
| Inputs | One row of width unsigned bytes per sample |

Each output row contains one signed 32-bit score per class followed by
one unsigned 16-bit winning index. To try a two-class model with one input
row, run

```sh
python3 - <<'PY'
import struct, subprocess
data = struct.pack("<3H2i4b2B", 1, 2, 2, 0, 1, -1, 2, 2, -1, 3, 5)
out = subprocess.check_output(["build/linear"], input=data)
print(struct.unpack("<2iH", out))  # (7, 2, 0)
PY
```

The dimensions must be positive. The example limits the input after the
header to 16 MiB, the score count to 2²⁰ and the product of all three
dimensions to 2²⁶. Missing or extra input and out-of-range dimensions
are errors.

A score starts at its bias and accumulates products in input order.
If any intermediate result exceeds the signed 32-bit range, the whole
batch fails even if later terms would cancel the overflow. When the bias
leaves room for the largest possible prefix, the code can add it at the
end. Both paths read the weight bytes directly from the input buffer.
The program buffers all scores until it has checked the entire batch.
After an overflow it still checks the remaining input, so a read error
or wrong batch length takes precedence. Invalid batches produce no
stdout. Batch errors return status 1 and usage errors return status 2,
with a diagnostic on stderr.

## Checking the arithmetic

With this checkout’s AnTT on your PATH, run from the repository root

```sh
antt check --no-cache port-macos/examples/inference/proof/src/Lib.antt
```

The [integer lemmas](proof/src/Lib.antt) bound a signed byte times an
unsigned byte between −32,640 and 32,385. One product fits in a signed
16-bit lane. Two minimum products sum to −65,280, so the code widens
each product before adding it.

The base case and step bound the sum of the first `n` products. For a
width up to 65,535 the sum and the guard margin fit in a signed 32-bit
integer. When the bias passes the guard, every prefix also fits after
adding the bias. Outside the guard, `score` checks each addition in order.

The signed decoding lemma models the low 16 bits as the remainder modulo
65,536. It subtracts 65,536 when the high bit is set. The proof shows
that this recovers every signed 16-bit integer, including each product
in the layer. This is an arithmetic model. It does not verify the casts,
wrapping instructions, loop implementation or generated code.
