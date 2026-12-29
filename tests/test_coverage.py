from pathlib import Path

from coderag.coverage import Reason, Tier, cover, summary
from coderag.scan import scan

FILES = {
    "pkg/core.py": "def f():\n    pass\n",
    "pkg/data.json": "{}",
    "README.md": "# Project\n",
    "CHANGES.md": "# 1.0\n",
    "docs/en/guide.md": "# Guide\n",
    "docs/en/release-notes.md": "# Notes\n",
    "docs/de/guide.md": "# Leitfaden\n",
    "docs/en/how-to/x.md": "# X\n",
    "docs_src/example.py": "x = 1\n",
    "ignored.md": "# No\n",
    "big.md": "# " + "a" * 2_000 + "\n",
    ".gitignore": "ignored.md\n",
    ".git/config": "",
    "node_modules/a/b.js": "",
}


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    for name, text in FILES.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8", newline="\n")
    return root


def test_every_file_has_a_tier_or_a_reason(tmp_path: Path) -> None:
    found = {entry.path: entry for entry in cover(_repo(tmp_path), max_file_size_bytes=1_000)}

    assert {path: (e.tier, e.reason) for path, e in found.items()} == {
        ".git/": (Tier.EXCLUDED, Reason.TOOL_DIRECTORY),
        ".gitignore": (Tier.EXCLUDED, Reason.UNSUPPORTED_LANGUAGE),
        "CHANGES.md": (Tier.EXCLUDED, Reason.CHANGELOG),
        "README.md": (Tier.DOCS, None),
        "big.md": (Tier.EXCLUDED, Reason.TOO_LARGE),
        "docs/de/guide.md": (Tier.EXCLUDED, Reason.TRANSLATION),
        "docs/en/guide.md": (Tier.DOCS, None),
        "docs/en/how-to/x.md": (Tier.DOCS, None),
        "docs/en/release-notes.md": (Tier.EXCLUDED, Reason.CHANGELOG),
        "docs_src/example.py": (Tier.EXCLUDED, Reason.PRUNED_DIR),
        "ignored.md": (Tier.EXCLUDED, Reason.GITIGNORED),
        "node_modules/": (Tier.EXCLUDED, Reason.TOOL_DIRECTORY),
        "pkg/core.py": (Tier.CODE, None),
        "pkg/data.json": (Tier.EXCLUDED, Reason.UNSUPPORTED_LANGUAGE),
    }
    assert found["README.md"].sha256 and found["README.md"].adapter == "markdown-sections"


def test_the_code_tier_is_what_the_scanner_takes(tmp_path: Path) -> None:
    root = _repo(tmp_path)

    code = [e.path for e in cover(root, 1_000) if e.tier is Tier.CODE]

    assert code == [file.path for file in scan(root, 1_000).included]


def test_the_summary_counts_tiers_and_reasons(tmp_path: Path) -> None:
    counts = summary(cover(_repo(tmp_path), 1_000))

    assert counts["code"] == 1 and counts["docs"] == 3
    assert counts["excluded:translation"] == 1


def test_a_docs_folder_without_an_english_one_is_not_a_translation(tmp_path: Path) -> None:
    (tmp_path / "docs" / "de").mkdir(parents=True)
    (tmp_path / "docs" / "de" / "a.md").write_text("# A\n", encoding="utf-8")

    (entry,) = cover(tmp_path, 1_000)

    assert entry.tier is Tier.DOCS
