"""The assistant's knowledge of FIHRIST itself, and its boundary.

Generated base + local retrieval; see ``retrieval.py`` for the contract and
``scripts/generate_assistant_knowledge.py`` for how the base stays true.
"""

from app.modules.ai.system_knowledge.retrieval import (
    BOUNDARY_DIRECTIVE,
    MAX_CHUNKS,
    MAX_CONTEXT_CHARS,
    Chunk,
    knowledge_numbers,
    knowledge_version,
    load_chunks,
    render_context,
    retrieve,
)

__all__ = [
    "BOUNDARY_DIRECTIVE",
    "MAX_CHUNKS",
    "MAX_CONTEXT_CHARS",
    "Chunk",
    "knowledge_numbers",
    "knowledge_version",
    "load_chunks",
    "render_context",
    "retrieve",
]
