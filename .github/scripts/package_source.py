# SPDX-License-Identifier: Apache-2.0
"""Source identity shared by the Windows and macOS package builders."""
import re

REPOSITORY = re.compile(r"https://[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*/[A-Za-z0-9-]+/(?!\.{1,2}$)[A-Za-z0-9._-]+")


def version_file(version, commit, repository):
    return f"version {version}\ncommit {commit}\nrepository {repository}\n"
