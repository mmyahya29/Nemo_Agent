r"""
Ingest documents from ./data into a local ChromaDB vector store at ./vectordb.

Run once after adding/updating files in ./data:
    .venv\Scripts\python.exe ingest.py
"""

import os
from dotenv import load_dotenv

load_dotenv()

from llama_index.core import SimpleDirectoryReader, VectorStoreIndex, StorageContext, Settings
from llama_index.vector_stores.chroma import ChromaVectorStore
from llama_index.embeddings.huggingface import HuggingFaceEmbedding
import chromadb

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
DB_DIR = os.path.join(os.path.dirname(__file__), "vectordb")
COLLECTION_NAME = "agent_knowledge"


def ingest():
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(DB_DIR, exist_ok=True)

    # Local embedding model (runs on CPU, no API key needed)
    Settings.embed_model = HuggingFaceEmbedding(
        model_name="sentence-transformers/all-MiniLM-L6-v2"
    )
    # No LLM needed for ingestion
    Settings.llm = None

    documents = SimpleDirectoryReader(DATA_DIR).load_data()
    if not documents:
        print("No documents found in ./data. Add files and run again.")
        return

    db = chromadb.PersistentClient(path=DB_DIR)
    # Reset collection for a clean rebuild
    try:
        db.delete_collection(COLLECTION_NAME)
    except Exception:
        pass
    collection = db.get_or_create_collection(COLLECTION_NAME)

    vector_store = ChromaVectorStore(chroma_collection=collection)
    storage_context = StorageContext.from_defaults(vector_store=vector_store)

    index = VectorStoreIndex.from_documents(
        documents, storage_context=storage_context, show_progress=True
    )

    print(f"Ingested {len(documents)} document(s) into {DB_DIR} (collection: {COLLECTION_NAME})")
    return index


if __name__ == "__main__":
    ingest()
