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
import re
import sys
import textwrap

# Section heading in docs/recipes.md -> short name used everywhere else.
SECTIONS = {
    "## AWS": "aws",
    "## Azure": "azure",
    "## GCP": "gcp",
    "## Alibaba Cloud": "alibaba",
    "## Tencent Cloud": "tencent",
    "## Multi-cloud": "multi",
}


def extract(recipes_md: pathlib.Path, out_dir: pathlib.Path) -> list[str]:
    """Write one .sh and one .ps1 per recipe section. Returns the names written."""
    text = recipes_md.read_text()
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []

    for heading, name in SECTIONS.items():
        try:
            start = text.index(heading)
        except ValueError:
            raise SystemExit(f"section not found in {recipes_md}: {heading}")

        # Stop at the next section so a later block cannot be picked up here.
        rest = text[start + len(heading):]
        nxt = rest.find("\n## ")
        body = rest if nxt == -1 else rest[:nxt]

        for lang, suffix in (("bash", "sh"), ("powershell", "ps1")):
            match = re.search(rf"```{lang}\n(.*?)```", body, re.S)
            if not match:
                raise SystemExit(f"no {lang} block under {heading}")
            code = textwrap.dedent(match.group(1))
            (out_dir / f"{name}.{suffix}").write_text(code)

        written.append(name)

    return written


if __name__ == "__main__":
    md = pathlib.Path(sys.argv[1])
    dest = pathlib.Path(sys.argv[2])
    names = extract(md, dest)
    print(f"extracted {len(names) * 2} blocks from {md}: {', '.join(names)}")
