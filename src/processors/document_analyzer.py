"""Document intelligence analyzer for understanding policy documents."""
import json
import re
from typing import Dict, List
from openai import AsyncOpenAI

from config.settings import settings
from src.core.models import (
    DocumentAnalysis,
    DocumentMetadata,
    DocumentStructure,
    DocumentType,
    ConfidenceScore,
)
from src.utils.logging_config import get_logger

logger = get_logger(__name__)


class DocumentAnalyzer:
    """Analyzes documents to understand their type, structure, and complexity."""

    def __init__(self):
        """Initialize the document analyzer."""
        self.logger = logger.bind(component="document_analyzer")
        self.client = AsyncOpenAI(api_key=settings.openai_api_key)

    async def analyze_document(self, extracted_data: Dict) -> DocumentAnalysis:
        """Analyze document to determine type, structure, and processing strategy.

        Args:
            extracted_data: Extracted PDF data from PDFProcessor

        Returns:
            DocumentAnalysis with complete document understanding
        """
        self.logger.info("Starting document analysis")

        # Get a representative sample of the document
        sample_text = self._get_document_sample(extracted_data)

        # Use LLM to analyze the document
        analysis_result = await self._llm_analyze(sample_text, extracted_data)

        # Detect structure programmatically
        structure = self._detect_structure(extracted_data)

        # Calculate complexity
        complexity_score = self._calculate_complexity(extracted_data, structure)

        # Build metadata
        metadata = DocumentMetadata(
            title=analysis_result.get("title") or extracted_data.get("metadata", {}).get("title"),
            document_type=DocumentType(analysis_result.get("document_type", "unknown")),
            domain=analysis_result.get("domain"),
            version=analysis_result.get("version"),
            effective_date=analysis_result.get("effective_date"),
            total_pages=extracted_data["total_pages"],
            has_table_of_contents=structure.has_definitions_section,
            has_appendices="appendix" in sample_text.lower() or "appendices" in sample_text.lower(),
            complexity_score=complexity_score
        )

        # Determine processing strategy
        processing_strategy = self._determine_processing_strategy(
            metadata,
            structure,
            extracted_data["total_pages"]
        )

        # Estimate chunks needed
        estimated_chunks = self._estimate_chunks(extracted_data)

        # Create confidence score
        confidence = ConfidenceScore.from_score(
            analysis_result.get("confidence", 0.8),
            reasoning=f"Analysis based on document structure and content patterns"
        )

        document_analysis = DocumentAnalysis(
            metadata=metadata,
            structure=structure,
            processing_strategy=processing_strategy,
            estimated_chunks=estimated_chunks,
            confidence=confidence
        )

        self.logger.info(
            "Document analysis completed",
            doc_type=metadata.document_type,
            complexity=complexity_score,
            strategy=processing_strategy
        )

        return document_analysis

    def _get_document_sample(self, extracted_data: Dict, max_chars: int = 5000) -> str:
        """Get a representative sample from the document.

        Args:
            extracted_data: Extracted PDF data
            max_chars: Maximum characters to include

        Returns:
            Sample text from beginning, middle, and end of document
        """
        pages = extracted_data.get("pages", [])
        if not pages:
            return ""

        # Get first page, a middle page, and last page
        samples = []

        # First page (usually has title, introduction)
        if pages:
            samples.append(pages[0]["text"][:2000])

        # Middle page
        if len(pages) > 2:
            mid_idx = len(pages) // 2
            samples.append(pages[mid_idx]["text"][:1500])

        # Last page (might have important closing info)
        if len(pages) > 1:
            samples.append(pages[-1]["text"][:1500])

        sample = "\n\n=== PAGE BREAK ===\n\n".join(samples)
        return sample[:max_chars]

    async def _llm_analyze(self, sample_text: str, extracted_data: Dict) -> Dict:
        """Use LLM to analyze document characteristics.

        Args:
            sample_text: Sample text from document
            extracted_data: Full extracted data

        Returns:
            Dictionary with analysis results
        """
        prompt = f"""Analyze this policy document sample and provide a structured analysis.

Document Sample:
{sample_text}

Total Pages: {extracted_data['total_pages']}

Please analyze and return a JSON object with:
1. document_type: One of [insurance, legal, regulatory, corporate, healthcare, financial, unknown]
2. domain: Specific domain/industry (e.g., "health insurance", "employment law", "banking regulations")
3. title: Document title if identifiable
4. version: Version number if present
5. effective_date: Effective date if mentioned (YYYY-MM-DD format)
6. confidence: Your confidence in this analysis (0.0 to 1.0)
7. key_topics: List of main topics covered
8. has_definitions: Whether document has a definitions section
9. structural_notes: Any notes about document structure

Return ONLY valid JSON, no other text."""

        try:
            response = await self.client.chat.completions.create(
                model=settings.openai_model_primary,
                messages=[
                    {
                        "role": "system",
                        "content": "You are a document analysis expert. Analyze policy documents and return structured JSON data."
                    },
                    {"role": "user", "content": prompt}
                ],
                temperature=0.3,
                response_format={"type": "json_object"}
            )

            result = json.loads(response.choices[0].message.content)
            self.logger.debug("LLM analysis completed", result=result)
            return result

        except Exception as e:
            self.logger.error("LLM analysis failed", error=str(e))
            # Return default analysis
            return {
                "document_type": "unknown",
                "domain": None,
                "title": None,
                "version": None,
                "effective_date": None,
                "confidence": 0.5,
                "key_topics": [],
                "has_definitions": False,
                "structural_notes": "Analysis failed, using defaults"
            }

    def _detect_structure(self, extracted_data: Dict) -> DocumentStructure:
        """Detect document structure programmatically.

        Args:
            extracted_data: Extracted PDF data

        Returns:
            DocumentStructure object
        """
        pages = extracted_data.get("pages", [])
        full_text = extracted_data.get("full_text", "")

        # Detect sections
        sections = []
        hierarchical = False
        has_definitions = False
        administrative_sections = []
        cross_references = {}

        # Look for section headers across all pages
        section_patterns = [
            r'(?:^|\n)(\d+\.\s+[A-Z][^\n]{10,100})',  # "1. Section Name"
            r'(?:^|\n)(\d+\.\d+\s+[A-Z][^\n]{10,100})',  # "1.1 Subsection"
            r'(?:^|\n)(Article\s+\d+[:\s]+[A-Z][^\n]{10,100})',  # "Article 1: Name"
            r'(?:^|\n)(Section\s+\d+[:\s]+[A-Z][^\n]{10,100})',  # "Section 1: Name"
            r'(?:^|\n)([A-Z][A-Z\s]{10,80})(?=\n)',  # "ALL CAPS HEADER"
        ]

        for pattern in section_patterns:
            matches = re.findall(pattern, full_text)
            sections.extend([m.strip() for m in matches])

        # Remove duplicates while preserving order
        sections = list(dict.fromkeys(sections))
        sections = sections[:50]  # Limit to first 50 sections

        # Check if hierarchical (has nested numbering)
        if re.search(r'\d+\.\d+', full_text):
            hierarchical = True

        # Check for definitions section
        definitions_keywords = ["definitions", "defined terms", "interpretation", "terminology"]
        for section in sections:
            if any(keyword in section.lower() for keyword in definitions_keywords):
                has_definitions = True
                break

        # Identify administrative sections
        admin_keywords = [
            "table of contents", "contents", "index",
            "bibliography", "references", "appendix", "appendices",
            "glossary", "about this document"
        ]
        for section in sections:
            if any(keyword in section.lower() for keyword in admin_keywords):
                administrative_sections.append(section)

        # Detect cross-references (simplified)
        # Look for patterns like "see Section X" or "refer to Article Y"
        ref_pattern = r'(?:see|refer to|as per|according to)\s+(?:Section|Article|Clause)\s+(\d+(?:\.\d+)?)'
        references = re.findall(ref_pattern, full_text, re.IGNORECASE)

        # Build a simple cross-reference map
        for ref in references[:20]:  # Limit to avoid excessive data
            cross_references[ref] = cross_references.get(ref, [])

        return DocumentStructure(
            sections=sections,
            hierarchical=hierarchical,
            has_definitions_section=has_definitions,
            administrative_sections=administrative_sections,
            cross_references=cross_references
        )

    def _calculate_complexity(self, extracted_data: Dict, structure: DocumentStructure) -> float:
        """Calculate document complexity score.

        Args:
            extracted_data: Extracted PDF data
            structure: Detected document structure

        Returns:
            Complexity score between 0.0 and 1.0
        """
        score = 0.0
        full_text = extracted_data.get("full_text", "")

        # Factor 1: Length (0.0 - 0.3)
        page_count = extracted_data["total_pages"]
        if page_count > 50:
            score += 0.3
        elif page_count > 20:
            score += 0.2
        elif page_count > 10:
            score += 0.1

        # Factor 2: Hierarchical structure (0.0 - 0.2)
        if structure.hierarchical:
            score += 0.2
            # Extra complexity for deep nesting
            if re.search(r'\d+\.\d+\.\d+', full_text):
                score += 0.1

        # Factor 3: Cross-references (0.0 - 0.2)
        if len(structure.cross_references) > 10:
            score += 0.2
        elif len(structure.cross_references) > 5:
            score += 0.1

        # Factor 4: Legal/technical language (0.0 - 0.2)
        complex_terms = [
            "notwithstanding", "aforementioned", "pursuant", "thereof",
            "hereinafter", "whereas", "covenant", "indemnify"
        ]
        term_count = sum(1 for term in complex_terms if term in full_text.lower())
        if term_count > 10:
            score += 0.2
        elif term_count > 5:
            score += 0.1

        # Factor 5: Number of sections (0.0 - 0.1)
        if len(structure.sections) > 30:
            score += 0.1
        elif len(structure.sections) > 15:
            score += 0.05

        return min(score, 1.0)  # Cap at 1.0

    def _determine_processing_strategy(
        self,
        metadata: DocumentMetadata,
        structure: DocumentStructure,
        page_count: int
    ) -> str:
        """Determine the optimal processing strategy.

        Args:
            metadata: Document metadata
            structure: Document structure
            page_count: Number of pages

        Returns:
            String describing the processing strategy
        """
        if page_count <= 10 and metadata.complexity_score < 0.5:
            return "single_pass"

        elif page_count <= 20 and not structure.hierarchical:
            return "sequential_chunks"

        elif structure.hierarchical and len(structure.sections) > 10:
            return "section_based_map_reduce"

        elif page_count > 30 or metadata.complexity_score > 0.7:
            return "hierarchical_map_reduce_with_summary"

        else:
            return "adaptive_chunking"

    def _estimate_chunks(self, extracted_data: Dict) -> int:
        """Estimate the number of chunks needed for processing.

        Args:
            extracted_data: Extracted PDF data

        Returns:
            Estimated number of chunks
        """
        full_text = extracted_data.get("full_text", "")
        # Rough estimate: ~4 characters per token
        estimated_tokens = len(full_text) / 4
        chunk_size = settings.max_chunk_size
        overlap = settings.chunk_overlap

        # Calculate chunks with overlap
        effective_chunk_size = chunk_size - overlap
        chunks = max(1, int(estimated_tokens / effective_chunk_size))

        return chunks
