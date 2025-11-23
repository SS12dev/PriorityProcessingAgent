"""Main orchestrator for policy document processing."""
import uuid
from typing import AsyncGenerator, Dict, Optional
from datetime import datetime

from config.settings import settings
from src.core.models import (
    ProcessingResult,
    ProcessingProgress,
    ProcessingStatus,
    ConfidenceScore
)
from src.processors.pdf_processor import PDFProcessor
from src.processors.document_analyzer import DocumentAnalyzer
from src.processors.chunking_strategy import ChunkingStrategy
from src.extractors.policy_extractor import PolicyExtractor
from src.generators.decision_tree_generator import DecisionTreeGenerator
from src.validators.tree_validator import TreeValidator
from src.utils.redis_manager import redis_manager
from src.utils.logging_config import get_logger

logger = get_logger(__name__)


class PolicyDocumentOrchestrator:
    """Orchestrates the complete policy document processing pipeline."""

    def __init__(self):
        """Initialize the orchestrator."""
        self.logger = logger.bind(component="orchestrator")
        self.pdf_processor = PDFProcessor()
        self.document_analyzer = DocumentAnalyzer()
        self.chunking_strategy = ChunkingStrategy()
        self.policy_extractor = PolicyExtractor()
        self.tree_generator = DecisionTreeGenerator()
        self.tree_validator = TreeValidator()

    async def process_document(
        self,
        base64_content: str,
        document_id: Optional[str] = None
    ) -> AsyncGenerator[ProcessingProgress, None]:
        """Process a policy document end-to-end with streaming progress.

        Args:
            base64_content: Base64-encoded PDF content
            document_id: Optional document ID (generated if not provided)

        Yields:
            ProcessingProgress updates

        Returns:
            Final processing result stored in Redis
        """
        document_id = document_id or str(uuid.uuid4())
        self.logger.info("Starting document processing", document_id=document_id)

        try:
            # Stage 1: PDF Processing
            yield ProcessingProgress(
                status=ProcessingStatus.ANALYZING,
                current_stage="PDF Extraction",
                progress_percentage=0.0,
                message="Extracting text and structure from PDF..."
            )

            extracted_data = await self.pdf_processor.process_pdf(base64_content)

            yield ProcessingProgress(
                status=ProcessingStatus.ANALYZING,
                current_stage="PDF Extraction",
                progress_percentage=10.0,
                message=f"Extracted {extracted_data['total_pages']} pages"
            )

            # Stage 2: Document Analysis
            yield ProcessingProgress(
                status=ProcessingStatus.ANALYZING,
                current_stage="Document Analysis",
                progress_percentage=15.0,
                message="Analyzing document type and structure..."
            )

            analysis = await self.document_analyzer.analyze_document(extracted_data)

            yield ProcessingProgress(
                status=ProcessingStatus.ANALYZING,
                current_stage="Document Analysis",
                progress_percentage=25.0,
                message=f"Identified as {analysis.metadata.document_type} document with {len(analysis.structure.sections)} sections"
            )

            # Stage 3: Chunking
            yield ProcessingProgress(
                status=ProcessingStatus.EXTRACTING,
                current_stage="Document Chunking",
                progress_percentage=30.0,
                message=f"Creating chunks using {analysis.processing_strategy} strategy..."
            )

            chunks = await self.chunking_strategy.create_chunks(extracted_data, analysis)

            yield ProcessingProgress(
                status=ProcessingStatus.EXTRACTING,
                current_stage="Document Chunking",
                progress_percentage=35.0,
                message=f"Created {len(chunks)} chunks for processing"
            )

            # Stage 4: Policy Extraction
            yield ProcessingProgress(
                status=ProcessingStatus.EXTRACTING,
                current_stage="Policy Extraction",
                progress_percentage=40.0,
                message="Extracting policies and conditions..."
            )

            policy_hierarchy = await self.policy_extractor.extract_policies(
                chunks,
                analysis,
                document_id
            )

            yield ProcessingProgress(
                status=ProcessingStatus.EXTRACTING,
                current_stage="Policy Extraction",
                progress_percentage=60.0,
                message=f"Extracted {policy_hierarchy.total_policies} policies"
            )

            # Stage 5: Decision Tree Generation
            yield ProcessingProgress(
                status=ProcessingStatus.GENERATING_TREES,
                current_stage="Decision Tree Generation",
                progress_percentage=65.0,
                message="Generating decision trees..."
            )

            decision_trees = await self.tree_generator.generate_trees(policy_hierarchy)

            yield ProcessingProgress(
                status=ProcessingStatus.GENERATING_TREES,
                current_stage="Decision Tree Generation",
                progress_percentage=80.0,
                message=f"Generated {len(decision_trees)} decision trees"
            )

            # Stage 6: Validation
            yield ProcessingProgress(
                status=ProcessingStatus.VALIDATING,
                current_stage="Validation",
                progress_percentage=85.0,
                message="Validating decision trees..."
            )

            validation_results = await self.tree_validator.validate_trees(
                decision_trees,
                policy_hierarchy
            )

            # Calculate overall confidence
            all_confidences = (
                [policy_hierarchy.policies[p_id].confidence.score for p_id in policy_hierarchy.root_policies]
                + [tree.confidence.score for tree in decision_trees]
                + [result.completeness_score for result in validation_results]
            )
            overall_confidence = sum(all_confidences) / len(all_confidences) if all_confidences else 0.5

            yield ProcessingProgress(
                status=ProcessingStatus.VALIDATING,
                current_stage="Validation",
                progress_percentage=95.0,
                message=f"Validation complete. Overall confidence: {overall_confidence:.2f}"
            )

            # Build final result
            result = ProcessingResult(
                document_id=document_id,
                metadata=analysis.metadata,
                policy_hierarchy=policy_hierarchy,
                decision_trees=decision_trees,
                validation_results=validation_results,
                processing_stats={
                    "total_pages": extracted_data["total_pages"],
                    "total_chunks": len(chunks),
                    "total_policies": policy_hierarchy.total_policies,
                    "total_trees": len(decision_trees),
                    "extraction_method": extracted_data.get("extraction_method", "unknown"),
                    "processing_strategy": analysis.processing_strategy,
                    "validation_passed": all(r.is_valid for r in validation_results)
                },
                overall_confidence=ConfidenceScore.from_score(overall_confidence),
                timestamp=datetime.utcnow()
            )

            # Store result in Redis
            await redis_manager.set_result(document_id, result)

            yield ProcessingProgress(
                status=ProcessingStatus.COMPLETED,
                current_stage="Complete",
                progress_percentage=100.0,
                message="Processing completed successfully!"
            )

            self.logger.info(
                "Document processing completed",
                document_id=document_id,
                policies=policy_hierarchy.total_policies,
                trees=len(decision_trees)
            )

        except Exception as e:
            self.logger.error("Document processing failed", document_id=document_id, error=str(e))

            yield ProcessingProgress(
                status=ProcessingStatus.FAILED,
                current_stage="Error",
                progress_percentage=0.0,
                message=f"Processing failed: {str(e)}"
            )

            raise

    async def get_result(self, document_id: str) -> Optional[ProcessingResult]:
        """Retrieve processing result for a document.

        Args:
            document_id: Document identifier

        Returns:
            ProcessingResult or None if not found
        """
        return await redis_manager.get_result(document_id)

    async def get_progress(self, document_id: str) -> Optional[Dict]:
        """Get current processing progress.

        Args:
            document_id: Document identifier

        Returns:
            Progress dictionary or None
        """
        return await redis_manager.get_progress(document_id)
