# Copyright 2026 Matt Miller
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Pull the runnable code blocks out of docs/recipes.md.

Always read the committed file, never a copy someone adapted to make it work.
Three recipes shipped broken for months because they were tested against a
reimplementation rather than the text the docs actually publish.
"""

import pathlib
import sys
import textwrap

# Section heading in docs/recipes.md -> short name used everywhere else.
# A heading matches its entry by prefix, so "## Multi-cloud" claims
# "## Multi-cloud (AWS + Azure)".
SECTIONS = {
    "## AWS": "aws",
    "## Azure": "azure",
    "## GCP": "gcp",
    "## Alibaba Cloud": "alibaba",
    "## Tencent Cloud": "tencent",
    "## Multi-cloud": "multi",
}

# Fence languages the harness runs. A section that carries one of these is a
# recipe; yaml and json fences are documentation, and every recipe section
# legitimately holds a yaml label example.
#
# The check below is positional, not a global fence count: every runnable fence
# must sit under a registered section. A count threshold cannot do this job. The
# current file has 6 opening ```bash fences against a "2 * len(SECTIONS)" limit
# of 12, so five unregistered recipes could land before it fired; counting every
# ``` line instead gives 36 and fires on the clean file. One reading never
# triggers, the other always does. Attribution is what actually separates a new
# recipe from prose.
#
# Cost of being wrong: a prose section that fences a shell snippet as ```bash
# fails loudly and is fixed by relabelling the fence ```shell. A bash-only
# recipe section nobody registered is the silent miss this check exists to stop.
RUNNABLE = {"bash": "sh", "powershell": "ps1"}


def _sections(text: str) -> list[tuple[str, list[tuple[str, str]]]]:
    """Split the file into (heading, [(language, code), ...]) in document order.

    The text before the first "## " heading is reported under an empty heading.
    """
    sections: list[tuple[str, list[tuple[str, str]]]] = [("", [])]
    lang: str | None = None
    body: list[str] = []

    for line in text.splitlines():
        stripped = line.strip()
        if lang is not None:
            if stripped.startswith("```"):
                sections[-1][1].append((lang, textwrap.dedent("\n".join(body) + "\n")))
                lang, body = None, []
            else:
                body.append(line)
        elif stripped.startswith("```"):
            lang, body = stripped[3:].strip(), []
        elif line.startswith("## "):
            sections.append((line.rstrip(), []))

    if lang is not None:
        raise SystemExit(f"unclosed ```{lang} fence at end of file")

    return sections


def _registered(heading: str) -> str | None:
    """Return the short name for a heading, or None if it is not a recipe section."""
    for prefix, name in SECTIONS.items():
        if heading == prefix or heading.startswith(prefix + " "):
            return name
    return None


def extract(recipes_md: pathlib.Path, out_dir: pathlib.Path) -> list[pathlib.Path]:
    """Write one .sh and one .ps1 per recipe section. Returns the files written."""
    found: dict[str, tuple[str, list[tuple[str, str]]]] = {}

    for heading, blocks in _sections(recipes_md.read_text()):
        name = _registered(heading)
        if name is None:
            langs = sorted({lang for lang, _ in blocks if lang in RUNNABLE})
            if langs:
                where = heading or "the text before the first ## heading"
                raise SystemExit(
                    f"unregistered section with runnable blocks in {recipes_md}: "
                    f"{where} has {', '.join(langs)}. Add it to SECTIONS in "
                    f"extract.py, with a client and a check, or fence prose "
                    f"snippets as ```shell so they are not read as a recipe."
                )
            continue
        if name in found:
            raise SystemExit(
                f"two headings claim the recipe name {name!r} in {recipes_md}: "
                f"{found[name][0]} and {heading}. Give each recipe its own "
                f"SECTIONS entry so neither is silently absorbed by the other."
            )
        found[name] = (heading, blocks)

    out_dir.mkdir(parents=True, exist_ok=True)
    written = []

    for heading, name in SECTIONS.items():
        if name not in found:
            raise SystemExit(f"section not found in {recipes_md}: {heading}")

        actual, blocks = found[name]
        for lang, suffix in RUNNABLE.items():
            code = [c for block_lang, c in blocks if block_lang == lang]
            if not code:
                raise SystemExit(f"no {lang} block under {heading}")
            if len(code) > 1:
                raise SystemExit(
                    f"{len(code)} {lang} blocks under {actual} in {recipes_md}; "
                    f"expected one. Only the first would be extracted and the "
                    f"rest would ship unverified. Keep one runnable {lang} block "
                    f"per section and fence the others as ```shell."
                )
            path = out_dir / f"{name}.{suffix}"
            path.write_text(code[0])
            written.append(path)

    return written


if __name__ == "__main__":
    md = pathlib.Path(sys.argv[1])
    dest = pathlib.Path(sys.argv[2])
    paths = extract(md, dest)
    names = dict.fromkeys(p.stem for p in paths)
    print(f"extracted {len(paths)} blocks from {md}: {', '.join(names)}")
