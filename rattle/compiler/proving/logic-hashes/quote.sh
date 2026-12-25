#!/bin/sh
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# Prints a crate with the standard input, which has no quotes or backslashes, as a constant. Only port-macos builds a
# compiler that knows the logic for macOS, so here its hashes are empty, and a step for that target refuses any logic.

echo '#![dialect(Rust)]'
printf 'pub const HASHES: &str = "'
cat
echo '";'
echo 'pub const MACOS_HASHES: &str = "";'
