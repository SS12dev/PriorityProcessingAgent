"""FastAPI application for Policy Document Agent."""
import asyncio
import json
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from sse_starlette.sse import EventSourceResponse

from config.settings import settings
from src.core.models import (
    DocumentInput,
    ProcessingResult,
    ErrorResponse,
    ProcessingProgress
)
from src.core.orchestrator import PolicyDocumentOrchestrator
from src.utils.redis_manager import redis_manager
from src.utils.logging_config import setup_logging, get_logger

# Setup logging
setup_logging(settings.log_level)
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan context manager for startup and shutdown."""
    # Startup
    logger.info("Starting Policy Document Agent API")
    await redis_manager.connect()
    yield
    # Shutdown
    logger.info("Shutting down Policy Document Agent API")
    await redis_manager.disconnect()


app = FastAPI(
    title="Policy Document Agent",
    description="Intelligent agent for processing policy documents and generating decision trees",
    version="1.0.0",
    lifespan=lifespan
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Global orchestrator instance
orchestrator = PolicyDocumentOrchestrator()


@app.get("/")
async def root():
    """Root endpoint."""
    return {
        "service": "Policy Document Agent",
        "version": "1.0.0",
        "status": "operational"
    }


@app.get("/health")
async def health_check():
    """Health check endpoint."""
    try:
        # Check Redis connection
        redis_ok = await redis_manager.client.ping() if redis_manager.client else False

        return {
            "status": "healthy" if redis_ok else "degraded",
            "redis": "connected" if redis_ok else "disconnected"
        }
    except Exception as e:
        logger.error("Health check failed", error=str(e))
        return {
            "status": "unhealthy",
            "error": str(e)
        }


@app.post("/api/process")
async def process_document(
    document_input: DocumentInput,
    background_tasks: BackgroundTasks
) -> dict:
    """Submit a document for processing.

    Args:
        document_input: Document input with base64-encoded PDF
        background_tasks: FastAPI background tasks

    Returns:
        Document ID and processing info
    """
    try:
        document_id = document_input.document_id

        logger.info("Document processing requested", document_id=document_id)

        # Start processing in background
        background_tasks.add_task(
            _process_document_background,
            document_input.document_base64,
            document_id
        )

        return {
            "document_id": document_id,
            "status": "processing",
            "message": "Document processing started",
            "stream_url": f"/api/process/{document_id}/stream"
        }

    except Exception as e:
        logger.error("Failed to start processing", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


async def _process_document_background(base64_content: str, document_id: Optional[str]):
    """Background task for document processing.

    Args:
        base64_content: Base64-encoded PDF
        document_id: Document identifier
    """
    try:
        async for progress in orchestrator.process_document(base64_content, document_id):
            # Store progress in Redis
            await redis_manager.set_progress(
                document_id,
                progress.model_dump()
            )
    except Exception as e:
        logger.error("Background processing failed", document_id=document_id, error=str(e))


@app.get("/api/process/{document_id}/stream")
async def stream_progress(document_id: str):
    """Stream processing progress using Server-Sent Events.

    Args:
        document_id: Document identifier

    Returns:
        SSE stream of progress updates
    """

    async def event_generator():
        """Generate SSE events for progress updates."""
        last_progress = None
        max_iterations = 300  # 5 minutes maximum (1 iteration per second)
        iteration = 0

        while iteration < max_iterations:
            # Get current progress from Redis
            progress = await redis_manager.get_progress(document_id)

            if progress:
                # Only yield if progress changed
                if progress != last_progress:
                    yield {
                        "event": "progress",
                        "data": json.dumps(progress)
                    }
                    last_progress = progress

                    # Check if completed or failed
                    status = progress.get("status")
                    if status in ["completed", "failed"]:
                        break

            await asyncio.sleep(1)
            iteration += 1

        # Send completion event
        yield {
            "event": "complete",
            "data": json.dumps({"message": "Stream ended"})
        }

    return EventSourceResponse(event_generator())


@app.get("/api/process/{document_id}/result")
async def get_result(document_id: str) -> ProcessingResult:
    """Get processing result for a document.

    Args:
        document_id: Document identifier

    Returns:
        ProcessingResult

    Raises:
        HTTPException: If result not found
    """
    result = await orchestrator.get_result(document_id)

    if not result:
        raise HTTPException(
            status_code=404,
            detail=f"Result not found for document {document_id}"
        )

    return result


@app.get("/api/process/{document_id}/status")
async def get_status(document_id: str) -> dict:
    """Get current processing status.

    Args:
        document_id: Document identifier

    Returns:
        Status dictionary
    """
    progress = await redis_manager.get_progress(document_id)

    if not progress:
        # Check if result exists
        result = await redis_manager.get_result(document_id)
        if result:
            return {
                "document_id": document_id,
                "status": "completed",
                "message": "Processing completed"
            }

        raise HTTPException(
            status_code=404,
            detail=f"No processing found for document {document_id}"
        )

    return {
        "document_id": document_id,
        **progress
    }


@app.delete("/api/process/{document_id}")
async def delete_document(document_id: str) -> dict:
    """Delete all data for a document.

    Args:
        document_id: Document identifier

    Returns:
        Deletion confirmation
    """
    await redis_manager.clear_document_data(document_id)

    return {
        "document_id": document_id,
        "message": "Document data deleted"
    }


@app.post("/api/process/sync")
async def process_document_sync(document_input: DocumentInput) -> ProcessingResult:
    """Process a document synchronously (waits for completion).

    Warning: This may take a long time for large documents.
    Use the streaming endpoint for better UX.

    Args:
        document_input: Document input with base64-encoded PDF

    Returns:
        ProcessingResult
    """
    try:
        document_id = document_input.document_id

        logger.info("Synchronous processing requested", document_id=document_id)

        # Process and wait for completion
        async for progress in orchestrator.process_document(
            document_input.document_base64,
            document_id
        ):
            # Just iterate through progress updates
            pass

        # Get final result
        result = await orchestrator.get_result(document_id)

        if not result:
            raise HTTPException(status_code=500, detail="Processing failed to produce result")

        return result

    except Exception as e:
        logger.error("Synchronous processing failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "src.api.main:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=settings.api_reload,
        log_level=settings.log_level.lower()
    )
