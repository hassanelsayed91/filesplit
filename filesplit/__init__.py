"""FileSplit - split big files into parts and merge them back, safely."""

from .core import (
    VERSION,
    MergePlan,
    Part,
    SplitPlan,
    execute_merge,
    execute_split,
    find_manifest,
    find_parts,
    human_size,
    list_journals,
    parse_size,
    plan_merge,
    plan_split,
    sha256_of,
    summarize,
    undo,
    verify_manifest,
)

__all__ = [
    "VERSION", "MergePlan", "Part", "SplitPlan", "execute_merge", "execute_split",
    "find_manifest", "find_parts", "human_size", "list_journals", "parse_size",
    "plan_merge", "plan_split", "sha256_of", "summarize", "undo", "verify_manifest",
]
__version__ = VERSION
