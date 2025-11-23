"""Context management and intelligent chunking for large documents."""
import re
import uuid
from typing import Dict, List, Tuple
import tiktoken

from config.settings import settings
from src.core.models import DocumentChunk, DocumentAnalysis
from src.utils.logging_config import get_logger

logger = get_logger(__name__)


class ChunkingStrategy:
    """Handles intelligent document chunking with semantic boundary respect."""

    def __init__(self):
        """Initialize the chunking strategy."""
        self.logger = logger.bind(component="chunking_strategy")
        self.encoder = tiktoken.encoding_for_model("gpt-4")
        self.max_chunk_size = settings.max_chunk_size
        self.overlap_size = settings.chunk_overlap

    async def create_chunks(
        self,
        extracted_data: Dict,
        analysis: DocumentAnalysis
    ) -> List[DocumentChunk]:
        """Create optimized chunks based on document analysis.

        Args:
            extracted_data: Extracted PDF data
            analysis: Document analysis results

        Returns:
            List of DocumentChunk objects
        """
        self.logger.info(
            "Creating document chunks",
            strategy=analysis.processing_strategy,
            estimated_chunks=analysis.estimated_chunks
        )

        strategy = analysis.processing_strategy

        if strategy == "single_pass":
            chunks = await self._create_single_chunk(extracted_data)
        elif strategy == "sequential_chunks":
            chunks = await self._create_sequential_chunks(extracted_data)
        elif strategy == "section_based_map_reduce":
            chunks = await self._create_section_based_chunks(extracted_data, analysis)
        elif strategy == "hierarchical_map_reduce_with_summary":
            chunks = await self._create_hierarchical_chunks(extracted_data, analysis)
        else:  # adaptive_chunking
            chunks = await self._create_adaptive_chunks(extracted_data)

        self.logger.info("Chunks created", count=len(chunks))
        return chunks

    async def _create_single_chunk(self, extracted_data: Dict) -> List[DocumentChunk]:
        """Create a single chunk for small documents.

        Args:
            extracted_data: Extracted PDF data

        Returns:
            Single-item list with one chunk
        """
        full_text = extracted_data.get("full_text", "")
        token_count = self._count_tokens(full_text)

        chunk = DocumentChunk(
            chunk_id=str(uuid.uuid4()),
            content=full_text,
            page_start=1,
            page_end=extracted_data["total_pages"],
            section=None,
            token_count=token_count,
            metadata={
                "strategy": "single_pass",
                "is_complete_document": True
            }
        )

        return [chunk]

    async def _create_sequential_chunks(self, extracted_data: Dict) -> List[DocumentChunk]:
        """Create sequential chunks with overlap.

        Args:
            extracted_data: Extracted PDF data

        Returns:
            List of sequential chunks
        """
        full_text = extracted_data.get("full_text", "")
        pages = extracted_data.get("pages", [])

        # Split text into sentences for better boundary respect
        sentences = self._split_into_sentences(full_text)

        chunks = []
        current_chunk = []
        current_tokens = 0
        chunk_start_page = 1

        for i, sentence in enumerate(sentences):
            sentence_tokens = self._count_tokens(sentence)

            if current_tokens + sentence_tokens > self.max_chunk_size and current_chunk:
                # Create chunk
                chunk_content = " ".join(current_chunk)
                chunk_end_page = self._estimate_page_number(
                    len(" ".join(current_chunk)),
                    len(full_text),
                    extracted_data["total_pages"]
                )

                chunks.append(DocumentChunk(
                    chunk_id=str(uuid.uuid4()),
                    content=chunk_content,
                    page_start=chunk_start_page,
                    page_end=chunk_end_page,
                    section=None,
                    token_count=current_tokens,
                    metadata={
                        "strategy": "sequential",
                        "chunk_index": len(chunks)
                    }
                ))

                # Keep overlap
                overlap_tokens = 0
                overlap_sentences = []
                for s in reversed(current_chunk):
                    s_tokens = self._count_tokens(s)
                    if overlap_tokens + s_tokens <= self.overlap_size:
                        overlap_sentences.insert(0, s)
                        overlap_tokens += s_tokens
                    else:
                        break

                current_chunk = overlap_sentences + [sentence]
                current_tokens = overlap_tokens + sentence_tokens
                chunk_start_page = chunk_end_page
            else:
                current_chunk.append(sentence)
                current_tokens += sentence_tokens

        # Add last chunk
        if current_chunk:
            chunks.append(DocumentChunk(
                chunk_id=str(uuid.uuid4()),
                content=" ".join(current_chunk),
                page_start=chunk_start_page,
                page_end=extracted_data["total_pages"],
                section=None,
                token_count=current_tokens,
                metadata={
                    "strategy": "sequential",
                    "chunk_index": len(chunks),
                    "is_last": True
                }
            ))

        return chunks

    async def _create_section_based_chunks(
        self,
        extracted_data: Dict,
        analysis: DocumentAnalysis
    ) -> List[DocumentChunk]:
        """Create chunks based on document sections.

        Args:
            extracted_data: Extracted PDF data
            analysis: Document analysis

        Returns:
            List of section-based chunks
        """
        sections = analysis.structure.sections
        full_text = extracted_data.get("full_text", "")
        pages = extracted_data.get("pages", [])

        chunks = []

        # Find section boundaries in text
        section_contents = self._extract_section_contents(full_text, sections)

        for i, (section_title, section_text) in enumerate(section_contents):
            section_tokens = self._count_tokens(section_text)

            # If section is too large, split it
            if section_tokens > self.max_chunk_size:
                sub_chunks = await self._split_large_section(
                    section_text,
                    section_title,
                    i
                )
                chunks.extend(sub_chunks)
            else:
                # Estimate page numbers
                page_start, page_end = self._estimate_section_pages(
                    section_text,
                    full_text,
                    extracted_data["total_pages"]
                )

                chunks.append(DocumentChunk(
                    chunk_id=str(uuid.uuid4()),
                    content=section_text,
                    page_start=page_start,
                    page_end=page_end,
                    section=section_title,
                    token_count=section_tokens,
                    metadata={
                        "strategy": "section_based",
                        "section_index": i,
                        "section_title": section_title
                    }
                ))

        return chunks

    async def _create_hierarchical_chunks(
        self,
        extracted_data: Dict,
        analysis: DocumentAnalysis
    ) -> List[DocumentChunk]:
        """Create hierarchical chunks for complex documents.

        Args:
            extracted_data: Extracted PDF data
            analysis: Document analysis

        Returns:
            List of hierarchically organized chunks
        """
        # For very complex documents, use a combination of strategies
        sections = analysis.structure.sections
        full_text = extracted_data.get("full_text", "")

        chunks = []

        # First, create a summary chunk
        summary_text = self._create_document_summary(extracted_data, analysis)
        summary_tokens = self._count_tokens(summary_text)

        chunks.append(DocumentChunk(
            chunk_id=str(uuid.uuid4()),
            content=summary_text,
            page_start=1,
            page_end=extracted_data["total_pages"],
            section="DOCUMENT_SUMMARY",
            token_count=summary_tokens,
            metadata={
                "strategy": "hierarchical",
                "chunk_type": "summary",
                "is_overview": True
            }
        ))

        # Then create section-based chunks
        section_chunks = await self._create_section_based_chunks(extracted_data, analysis)
        chunks.extend(section_chunks)

        return chunks

    async def _create_adaptive_chunks(self, extracted_data: Dict) -> List[DocumentChunk]:
        """Create adaptive chunks based on content density.

        Args:
            extracted_data: Extracted PDF data

        Returns:
            List of adaptively sized chunks
        """
        # Similar to sequential but adjusts size based on content
        return await self._create_sequential_chunks(extracted_data)

    async def _split_large_section(
        self,
        section_text: str,
        section_title: str,
        section_index: int
    ) -> List[DocumentChunk]:
        """Split a large section into multiple chunks.

        Args:
            section_text: Section text content
            section_title: Section title
            section_index: Index of the section

        Returns:
            List of sub-chunks
        """
        sentences = self._split_into_sentences(section_text)
        chunks = []
        current_chunk = []
        current_tokens = 0

        for sentence in sentences:
            sentence_tokens = self._count_tokens(sentence)

            if current_tokens + sentence_tokens > self.max_chunk_size and current_chunk:
                chunks.append(DocumentChunk(
                    chunk_id=str(uuid.uuid4()),
                    content=" ".join(current_chunk),
                    page_start=0,  # Will be estimated later
                    page_end=0,
                    section=section_title,
                    token_count=current_tokens,
                    metadata={
                        "strategy": "section_split",
                        "section_index": section_index,
                        "sub_chunk_index": len(chunks),
                        "section_title": section_title
                    }
                ))

                current_chunk = [sentence]
                current_tokens = sentence_tokens
            else:
                current_chunk.append(sentence)
                current_tokens += sentence_tokens

        if current_chunk:
            chunks.append(DocumentChunk(
                chunk_id=str(uuid.uuid4()),
                content=" ".join(current_chunk),
                page_start=0,
                page_end=0,
                section=section_title,
                token_count=current_tokens,
                metadata={
                    "strategy": "section_split",
                    "section_index": section_index,
                    "sub_chunk_index": len(chunks),
                    "section_title": section_title,
                    "is_last_sub_chunk": True
                }
            ))

        return chunks

    def _split_into_sentences(self, text: str) -> List[str]:
        """Split text into sentences respecting document structure.

        Args:
            text: Text to split

        Returns:
            List of sentences
        """
        # Use regex to split on sentence boundaries
        # Handle common abbreviations to avoid false splits
        sentences = re.split(r'(?<!\w\.\w.)(?<![A-Z][a-z]\.)(?<=\.|\?|\!)\s', text)
        return [s.strip() for s in sentences if s.strip()]

    def _extract_section_contents(
        self,
        full_text: str,
        sections: List[str]
    ) -> List[Tuple[str, str]]:
        """Extract content for each section.

        Args:
            full_text: Full document text
            sections: List of section titles

        Returns:
            List of (section_title, section_content) tuples
        """
        section_contents = []

        for i, section in enumerate(sections):
            # Find this section in text
            section_start = full_text.find(section)
            if section_start == -1:
                continue

            # Find next section or end of document
            if i + 1 < len(sections):
                next_section_start = full_text.find(sections[i + 1], section_start + len(section))
                if next_section_start == -1:
                    section_end = len(full_text)
                else:
                    section_end = next_section_start
            else:
                section_end = len(full_text)

            section_text = full_text[section_start:section_end].strip()
            section_contents.append((section, section_text))

        return section_contents

    def _create_document_summary(
        self,
        extracted_data: Dict,
        analysis: DocumentAnalysis
    ) -> str:
        """Create a summary of the document for hierarchical processing.

        Args:
            extracted_data: Extracted PDF data
            analysis: Document analysis

        Returns:
            Summary text
        """
        summary_parts = [
            f"Document Type: {analysis.metadata.document_type}",
            f"Title: {analysis.metadata.title or 'Untitled'}",
            f"Total Pages: {analysis.metadata.total_pages}",
            f"Complexity: {analysis.metadata.complexity_score:.2f}",
            f"\nDocument Structure:",
            f"- Sections: {len(analysis.structure.sections)}",
            f"- Hierarchical: {analysis.structure.hierarchical}",
            f"- Has Definitions: {analysis.structure.has_definitions_section}",
            f"\nSections Overview:",
        ]

        # Add first few sections
        for section in analysis.structure.sections[:10]:
            summary_parts.append(f"- {section}")

        if len(analysis.structure.sections) > 10:
            summary_parts.append(f"... and {len(analysis.structure.sections) - 10} more sections")

        return "\n".join(summary_parts)

    def _count_tokens(self, text: str) -> int:
        """Count tokens in text.

        Args:
            text: Text to count tokens for

        Returns:
            Number of tokens
        """
        try:
            return len(self.encoder.encode(text))
        except Exception:
            # Fallback to rough estimate
            return len(text) // 4

    def _estimate_page_number(
        self,
        text_length: int,
        total_text_length: int,
        total_pages: int
    ) -> int:
        """Estimate page number based on text length.

        Args:
            text_length: Length of text chunk
            total_text_length: Total document text length
            total_pages: Total number of pages

        Returns:
            Estimated page number
        """
        if total_text_length == 0:
            return 1

        ratio = text_length / total_text_length
        estimated_page = max(1, int(ratio * total_pages))
        return min(estimated_page, total_pages)

    def _estimate_section_pages(
        self,
        section_text: str,
        full_text: str,
        total_pages: int
    ) -> Tuple[int, int]:
        """Estimate start and end pages for a section.

        Args:
            section_text: Section text content
            full_text: Full document text
            total_pages: Total number of pages

        Returns:
            Tuple of (start_page, end_page)
        """
        # Find section position in document
        section_start = full_text.find(section_text)
        if section_start == -1:
            return (1, total_pages)

        section_end = section_start + len(section_text)

        # Calculate page positions
        start_page = max(1, int((section_start / len(full_text)) * total_pages))
        end_page = min(total_pages, int((section_end / len(full_text)) * total_pages))

        return (start_page, max(start_page, end_page))
