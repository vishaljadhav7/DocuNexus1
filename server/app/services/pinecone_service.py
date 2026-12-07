from typing import List, Dict, Any, Optional
from pinecone import PineconeAsyncio, SchemaBuilder
import logging
from app.core.config import Settings
from app.core.exceptions import VectorStoreError

logger = logging.getLogger(__name__)

NAMESPACE = "__default__"  
UPSERT_BATCH = 50
RERANK_MODEL = "bge-reranker-v2-m3"

class PineconeService:
    def __init__(self):
        self.settings = Settings()
        self._client = None
        self._index = None
        self._index_host = None
    
    async def __aenter__(self):
        """Async context manager entry"""
        await self.connect()
        return self
    
    async def __aexit__(self):
        """Async context manager exit"""
        await self.disconnect()
        return False
    
    async def connect(self):
        """Connect to Pinecone using async context manager pattern"""
        try:
            # Use async context manager for PineconeAsyncio
            self._client = PineconeAsyncio(api_key=self.settings.pinecone_api_key)
            
            # Ensure index exists
            await self._ensure_index()
            
            # Get the index host URL
            index_description = await self._client.describe_index(self.settings.pinecone_index_name)
            self._index_host = index_description.host

            # Create async index connection using host
            self._index = self._client.IndexAsyncio(host=self._index_host)
            
            logger.info(f"Connected to Pinecone index: {self.settings.pinecone_index_name}")
        
        except Exception as e:
            logger.error(f"Failed to connect to Pinecone: {str(e)}")
            # Clean up on connection failure
            await self._cleanup()
            raise VectorStoreError(f"Failed to connect to vector store: {str(e)}")     
    
    async def disconnect(self):
        """Close Pinecone connection"""
        await self._cleanup()
        logger.info("Disconnected from Pinecone")    
    
    async def _cleanup(self):
        """Internal cleanup method"""
        if self._index:
            # IndexAsyncio doesn't have a close method, just set to None
            self._index = None
        if self._client:
            await self._client.close()
            self._client = None
        self._index_host = None
            
    async def _ensure_index(self):
        try:
            name = self.settings.pinecone_index_name
            if not await self._client.has_index(name):
                schema = (
                    SchemaBuilder()
                    .add_string_field("text", language="en", stemming=True, stop_words=True)  # BM25 keyword search
                    .add_dense_vector_field("embedding", dimension=768, metric="cosine")       # semantic search
                    .build()
                )
                await self._client.indexes.create(name=name, schema=schema)
                logger.info(f"Created Pinecone index: {name}")
            else:
                logger.info(f"Pinecone index already exists: {name}")
        except Exception as e:
            logger.error(f"Error ensuring Pinecone index: {str(e)}")
            raise VectorStoreError(f"Failed to ensure index exists: {str(e)}")
       
    
    async def upsert_embeddings(self, vectors):
        if not self._index:
            raise VectorStoreError("Vector store not connected")
        try:
            documents = [
                {
                    "_id": vec["embedding_id"],
                    "text": vec["text"],
                    "embedding": vec["embedding"],
                    "document_id": vec["document_id"],   
                    "user_id": vec["user_id"],
                }
                for vec in vectors
            ]
            total = 0
            for i in range(0, len(documents), UPSERT_BATCH):
                result = await self._index.documents.upsert(
                    namespace=NAMESPACE, documents=documents[i:i + UPSERT_BATCH]
                )
                total += result.upserted_count
            return {"upserted_count": total}
        except Exception as e:
            logger.error(f"Pinecone upsert failed: {str(e)}")
            raise VectorStoreError(f"Failed to upsert embeddings: {str(e)}")
    
        
    async def query_similar(self, query_vector, top_k: int = 5, filter=None):
        """Semantic search"""
        if not self._index:
            raise VectorStoreError("Vector store not connected")
        try:
            result = await self._index.documents.search(
                namespace=NAMESPACE, top_k=top_k, filter=filter,
                score_by=[{"type": "dense_vector", "fields": ["embedding"], "values": query_vector}],
                include_fields=["text"],
            )
            return [{"id": m.id, "text": m.get("text", "")} for m in result.matches]
        except Exception as e:
            logger.error(f"Pinecone query failed: {str(e)}")
            raise VectorStoreError(f"Query failed: {str(e)}")
    
    async def search_text(self, query_text: str, top_k: int = 5, filter=None):
        """Keyword search (BM25)."""
        if not self._index:
            raise VectorStoreError("Vector store not connected")
        try:
            result = await self._index.documents.search(
                namespace=NAMESPACE, top_k=top_k, filter=filter,
                score_by=[{"type": "text", "fields": ["text"], "query": query_text}],
                include_fields=["text"],
            )
            return [{"id": m.id, "text": m.get("text", "")} for m in result.matches]
        except Exception as e:
            logger.warning(f"Pinecone keyword search failed: {str(e)}")
            return []     
    
    async def delete_vectors(self, ids: List[str]) -> Dict[str, Any]:
        """Delete vectors by IDs"""
        if not self._index:
            raise VectorStoreError("Vector store not connected")
        
        try:
            await self._index.documents.delete(namespace=NAMESPACE, ids=ids)
            logger.info(f"Deleted vectors: {ids}")
            return {"deleted_count": len(ids)}
        except Exception as e:
            logger.error(f"Pinecone delete failed: {str(e)}")
            raise VectorStoreError(f"Failed to delete vectors: {str(e)}")
        
        
    async def rerank(self, query_text: str, hits: List[Dict[str, Any]], top_n: int = 5) -> List[str]:
        """Re-score the candidates against the question. Returns ids, best first."""
        if not hits:
            return []
        try:
            result = await self._client.inference.rerank(
                model=RERANK_MODEL,
                query=query_text,
                documents=[hit["text"] or "" for hit in hits],
                top_n=top_n,
                return_documents=False,
            )
            return [hits[item.index]["id"] for item in result.data]
        except Exception as e:
            # a reranker problem shouldn't fail the question: fall back to the fused order
            logger.warning(f"Rerank failed, using fused order: {str(e)}")
            return [hit["id"] for hit in hits[:top_n]]    