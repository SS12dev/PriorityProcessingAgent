"""Redis manager for state management and caching."""
import json
import pickle
from typing import Any, Optional
import redis.asyncio as redis

from config.settings import settings
from src.utils.logging_config import get_logger

logger = get_logger(__name__)


class RedisManager:
    """Manages Redis connections and operations for caching and state."""

    def __init__(self):
        """Initialize the Redis manager."""
        self.logger = logger.bind(component="redis_manager")
        self.client: Optional[redis.Redis] = None
        self.default_ttl = settings.redis_default_ttl

    async def connect(self) -> None:
        """Establish Redis connection."""
        try:
            self.client = redis.from_url(
                settings.redis_url,
                encoding="utf-8",
                decode_responses=False  # We'll handle encoding ourselves
            )
            # Test connection
            await self.client.ping()
            self.logger.info("Redis connection established")
        except Exception as e:
            self.logger.error("Failed to connect to Redis", error=str(e))
            raise

    async def disconnect(self) -> None:
        """Close Redis connection."""
        if self.client:
            await self.client.close()
            self.logger.info("Redis connection closed")

    async def set(
        self,
        key: str,
        value: Any,
        ttl: Optional[int] = None,
        serialize: bool = True
    ) -> bool:
        """Set a value in Redis.

        Args:
            key: Redis key
            value: Value to store
            ttl: Time to live in seconds (None = default TTL)
            serialize: Whether to serialize the value

        Returns:
            True if successful
        """
        try:
            if serialize:
                value = pickle.dumps(value)

            ttl = ttl or self.default_ttl
            await self.client.set(key, value, ex=ttl)
            return True
        except Exception as e:
            self.logger.error("Failed to set Redis key", key=key, error=str(e))
            return False

    async def get(
        self,
        key: str,
        deserialize: bool = True
    ) -> Optional[Any]:
        """Get a value from Redis.

        Args:
            key: Redis key
            deserialize: Whether to deserialize the value

        Returns:
            Value or None if not found
        """
        try:
            value = await self.client.get(key)
            if value is None:
                return None

            if deserialize:
                return pickle.loads(value)
            return value
        except Exception as e:
            self.logger.error("Failed to get Redis key", key=key, error=str(e))
            return None

    async def delete(self, key: str) -> bool:
        """Delete a key from Redis.

        Args:
            key: Redis key to delete

        Returns:
            True if deleted
        """
        try:
            await self.client.delete(key)
            return True
        except Exception as e:
            self.logger.error("Failed to delete Redis key", key=key, error=str(e))
            return False

    async def exists(self, key: str) -> bool:
        """Check if a key exists.

        Args:
            key: Redis key

        Returns:
            True if exists
        """
        try:
            return await self.client.exists(key) > 0
        except Exception as e:
            self.logger.error("Failed to check Redis key existence", key=key, error=str(e))
            return False

    async def set_progress(
        self,
        document_id: str,
        progress: dict
    ) -> bool:
        """Set processing progress for a document.

        Args:
            document_id: Document identifier
            progress: Progress dictionary

        Returns:
            True if successful
        """
        key = f"progress:{document_id}"
        return await self.set(key, progress, ttl=3600)  # 1 hour TTL

    async def get_progress(
        self,
        document_id: str
    ) -> Optional[dict]:
        """Get processing progress for a document.

        Args:
            document_id: Document identifier

        Returns:
            Progress dictionary or None
        """
        key = f"progress:{document_id}"
        return await self.get(key)

    async def set_result(
        self,
        document_id: str,
        result: Any
    ) -> bool:
        """Store processing result.

        Args:
            document_id: Document identifier
            result: Processing result

        Returns:
            True if successful
        """
        key = f"result:{document_id}"
        return await self.set(key, result, ttl=7200)  # 2 hours TTL

    async def get_result(
        self,
        document_id: str
    ) -> Optional[Any]:
        """Get processing result.

        Args:
            document_id: Document identifier

        Returns:
            Processing result or None
        """
        key = f"result:{document_id}"
        return await self.get(key)

    async def cache_chunk(
        self,
        chunk_id: str,
        data: Any
    ) -> bool:
        """Cache a processed chunk.

        Args:
            chunk_id: Chunk identifier
            data: Chunk data

        Returns:
            True if successful
        """
        key = f"chunk:{chunk_id}"
        return await self.set(key, data, ttl=1800)  # 30 minutes TTL

    async def get_cached_chunk(
        self,
        chunk_id: str
    ) -> Optional[Any]:
        """Get cached chunk data.

        Args:
            chunk_id: Chunk identifier

        Returns:
            Chunk data or None
        """
        key = f"chunk:{chunk_id}"
        return await self.get(key)

    async def clear_document_data(
        self,
        document_id: str
    ) -> bool:
        """Clear all data for a document.

        Args:
            document_id: Document identifier

        Returns:
            True if successful
        """
        try:
            # Find all keys related to this document
            pattern = f"*:{document_id}*"
            keys = []
            async for key in self.client.scan_iter(match=pattern):
                keys.append(key)

            if keys:
                await self.client.delete(*keys)
                self.logger.info("Cleared document data", document_id=document_id, keys=len(keys))

            return True
        except Exception as e:
            self.logger.error("Failed to clear document data", document_id=document_id, error=str(e))
            return False


# Global Redis manager instance
redis_manager = RedisManager()
