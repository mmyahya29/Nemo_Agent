"""Knowledge base (RAG) search tool — one tool per file.

Searches a local ChromaDB vector database built from documents in ./data.
Run `python ingest.py` after adding or changing documents.
"""

import os
import time
from .registry import log_tool_start, log_tool_end

# Lazy-loaded query engine (loads embedding model once)
_query_engine = None


def _get_engine():
    global _query_engine
    if _query_engine is not None:
        return _query_engine

    from llama_index.core import VectorStoreIndex, Settings
    from llama_index.vector_stores.chroma import ChromaVectorStore
    from llama_index.embeddings.huggingface import HuggingFaceEmbedding
    import chromadb

    db_dir = os.path.join(os.path.dirname(__file__), "..", "vectordb")
    db_dir = os.path.abspath(db_dir)

    if not os.path.exists(db_dir) or not os.listdir(db_dir):
        return None

    # Local embedding model (same as ingest)
    Settings.embed_model = HuggingFaceEmbedding(
        model_name="sentence-transformers/all-MiniLM-L6-v2"
    )
    Settings.llm = None  # retrieval only; the agent LLM does the answering

    db = chromadb.PersistentClient(path=db_dir)
    try:
        collection = db.get_collection("agent_knowledge")
    except Exception:
        return None

    vector_store = ChromaVectorStore(chroma_collection=collection)
    index = VectorStoreIndex.from_vector_store(vector_store)
    _query_engine = index.as_retriever(similarity_top_k=4)
    return _query_engine


def knowledge_base_search(query: str) -> str:
    """Search the local knowledge base (vector database) for information from ingested documents.

    Use this tool when the user asks about project-specific info, uploaded notes,
    or anything that might be in the local knowledge base (documents in the data/ folder).
    Also useful as a first check for questions about this agent/project.

    Args:
        query: The question or topic to search for in the knowledge base.

    Returns:
        Relevant snippets from the knowledge base, or a message if nothing found.
    """
    args = {"query": query}
    event = log_tool_start("knowledge_base_search", args)
    event["_start_perf"] = time.perf_counter()
    try:
        engine = _get_engine()
        if engine is None:
            result = (
                "Knowledge base is empty. Add documents to the data/ folder and run: "
                "python ingest.py"
            )
        else:
            nodes = engine.retrieve(query)
            if not nodes:
                result = "No relevant information found in the knowledge base."
            else:
                chunks = []
                for i, node in enumerate(nodes, 1):
                    text = node.get_content().strip()
                    score = getattr(node, "score", None)
                    score_str = f" (score={score:.3f})" if score is not None else ""
                    chunks.append(f"[{i}]{score_str}\n{text}")
                result = "Knowledge base results:\n\n" + "\n\n".join(chunks)
    except Exception as exc:  # noqa: BLE001
        result = f"Knowledge base search failed: {exc}"

    log_tool_end(event, result)
    return result
