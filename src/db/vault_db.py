"""
The notes index: a ChromaDB collection and the model that embeds text for it.

Both libraries are imported on first use. They take several seconds to load,
and most requests, and every user but the owner, never search the notes.
"""

from src.paths import PROJECT_ROOT

CHROMA_DIR = PROJECT_ROOT / "data" / "chroma_db"
COLLECTION_NAME = "obsidian_vault_atlas"

EMBEDDING_MODEL_NAME = "BAAI/bge-base-en-v1.5"

_embedder = None
_collection = None


def get_embedder():
    """Returns the shared SentenceTransformer instance, loading it once on first call."""
    global _embedder
    if _embedder is None:
        from sentence_transformers import SentenceTransformer

        _embedder = SentenceTransformer(EMBEDDING_MODEL_NAME)
    return _embedder


def get_collection():
    """Returns the shared ChromaDB collection, connecting once on first call."""
    global _collection
    if _collection is None:
        import chromadb

        client = chromadb.PersistentClient(path=str(CHROMA_DIR))
        _collection = client.get_or_create_collection(COLLECTION_NAME)
    return _collection
