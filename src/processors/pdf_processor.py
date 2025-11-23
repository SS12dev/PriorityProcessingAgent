"""PDF processing module for extracting text and structure from policy documents."""
import base64
import io
import re
from typing import Dict, List, Optional, Tuple
import PyPDF2
import pdfplumber
from PIL import Image
from pdf2image import convert_from_bytes
import pytesseract

from src.utils.logging_config import get_logger

logger = get_logger(__name__)


class PDFProcessor:
    """Handles PDF parsing, text extraction, and OCR."""

    def __init__(self):
        """Initialize the PDF processor."""
        self.logger = logger.bind(component="pdf_processor")

    async def process_pdf(self, base64_content: str) -> Dict:
        """Process a base64-encoded PDF and extract all content.

        Args:
            base64_content: Base64-encoded PDF content

        Returns:
            Dict containing extracted text, metadata, and structure

        Raises:
            ValueError: If PDF cannot be decoded or processed
        """
        self.logger.info("Starting PDF processing")

        try:
            # Decode base64
            pdf_bytes = base64.b64decode(base64_content)
            self.logger.debug("PDF decoded successfully", size=len(pdf_bytes))

            # Extract text and metadata
            extracted_data = await self._extract_with_multiple_methods(pdf_bytes)

            self.logger.info(
                "PDF processing completed",
                pages=extracted_data["total_pages"],
                method=extracted_data["extraction_method"]
            )

            return extracted_data

        except base64.binascii.Error as e:
            self.logger.error("Failed to decode base64 content", error=str(e))
            raise ValueError(f"Invalid base64 content: {e}")
        except Exception as e:
            self.logger.error("PDF processing failed", error=str(e))
            raise ValueError(f"Failed to process PDF: {e}")

    async def _extract_with_multiple_methods(self, pdf_bytes: bytes) -> Dict:
        """Try multiple extraction methods to get the best results.

        Args:
            pdf_bytes: Raw PDF bytes

        Returns:
            Dict with extracted content and metadata
        """
        # Method 1: Try pdfplumber (best for structured PDFs)
        try:
            result = await self._extract_with_pdfplumber(pdf_bytes)
            if self._is_extraction_quality_good(result):
                result["extraction_method"] = "pdfplumber"
                return result
        except Exception as e:
            self.logger.warning("pdfplumber extraction failed", error=str(e))

        # Method 2: Try PyPDF2 (fallback for text extraction)
        try:
            result = await self._extract_with_pypdf2(pdf_bytes)
            if self._is_extraction_quality_good(result):
                result["extraction_method"] = "pypdf2"
                return result
        except Exception as e:
            self.logger.warning("PyPDF2 extraction failed", error=str(e))

        # Method 3: OCR (for scanned documents or when other methods fail)
        self.logger.info("Attempting OCR extraction")
        result = await self._extract_with_ocr(pdf_bytes)
        result["extraction_method"] = "ocr"
        return result

    async def _extract_with_pdfplumber(self, pdf_bytes: bytes) -> Dict:
        """Extract text using pdfplumber (preserves layout and tables).

        Args:
            pdf_bytes: Raw PDF bytes

        Returns:
            Extracted content dictionary
        """
        pages_content = []
        tables = []
        metadata = {}

        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            metadata = {
                "title": pdf.metadata.get("Title", ""),
                "author": pdf.metadata.get("Author", ""),
                "subject": pdf.metadata.get("Subject", ""),
                "creator": pdf.metadata.get("Creator", ""),
            }

            for page_num, page in enumerate(pdf.pages, 1):
                # Extract text
                text = page.extract_text() or ""

                # Extract tables
                page_tables = page.extract_tables()
                if page_tables:
                    tables.extend([
                        {
                            "page": page_num,
                            "data": table
                        }
                        for table in page_tables
                    ])

                # Detect structure elements
                structure = self._detect_page_structure(text)

                pages_content.append({
                    "page_number": page_num,
                    "text": text,
                    "char_count": len(text),
                    "structure": structure
                })

        return {
            "pages": pages_content,
            "total_pages": len(pages_content),
            "metadata": metadata,
            "tables": tables,
            "full_text": "\n\n".join(p["text"] for p in pages_content)
        }

    async def _extract_with_pypdf2(self, pdf_bytes: bytes) -> Dict:
        """Extract text using PyPDF2 (simpler, more compatible).

        Args:
            pdf_bytes: Raw PDF bytes

        Returns:
            Extracted content dictionary
        """
        pages_content = []
        metadata = {}

        pdf_reader = PyPDF2.PdfReader(io.BytesIO(pdf_bytes))

        # Extract metadata
        if pdf_reader.metadata:
            metadata = {
                "title": pdf_reader.metadata.get("/Title", ""),
                "author": pdf_reader.metadata.get("/Author", ""),
                "subject": pdf_reader.metadata.get("/Subject", ""),
                "creator": pdf_reader.metadata.get("/Creator", ""),
            }

        # Extract text from each page
        for page_num, page in enumerate(pdf_reader.pages, 1):
            text = page.extract_text() or ""
            structure = self._detect_page_structure(text)

            pages_content.append({
                "page_number": page_num,
                "text": text,
                "char_count": len(text),
                "structure": structure
            })

        return {
            "pages": pages_content,
            "total_pages": len(pages_content),
            "metadata": metadata,
            "tables": [],
            "full_text": "\n\n".join(p["text"] for p in pages_content)
        }

    async def _extract_with_ocr(self, pdf_bytes: bytes) -> Dict:
        """Extract text using OCR for scanned documents.

        Args:
            pdf_bytes: Raw PDF bytes

        Returns:
            Extracted content dictionary
        """
        self.logger.info("Converting PDF to images for OCR")

        # Convert PDF to images
        images = convert_from_bytes(pdf_bytes)

        pages_content = []
        for page_num, image in enumerate(images, 1):
            self.logger.debug("Processing page with OCR", page=page_num)

            # Perform OCR
            text = pytesseract.image_to_string(image)
            structure = self._detect_page_structure(text)

            pages_content.append({
                "page_number": page_num,
                "text": text,
                "char_count": len(text),
                "structure": structure,
                "ocr": True
            })

        return {
            "pages": pages_content,
            "total_pages": len(pages_content),
            "metadata": {},
            "tables": [],
            "full_text": "\n\n".join(p["text"] for p in pages_content),
            "ocr_used": True
        }

    def _detect_page_structure(self, text: str) -> Dict:
        """Detect structural elements in page text.

        Args:
            text: Page text content

        Returns:
            Dictionary with detected structural elements
        """
        structure = {
            "has_numbered_sections": False,
            "has_bullets": False,
            "has_tables": False,
            "section_headers": [],
            "numbered_items": []
        }

        # Detect numbered sections (e.g., "1.", "1.1", "Article 1")
        numbered_patterns = [
            r'^\d+\.\s+[A-Z]',  # "1. Something"
            r'^\d+\.\d+\s+[A-Z]',  # "1.1 Something"
            r'^Article\s+\d+',  # "Article 1"
            r'^Section\s+\d+',  # "Section 1"
            r'^\d+\)\s+[A-Z]',  # "1) Something"
        ]

        for pattern in numbered_patterns:
            matches = re.findall(pattern, text, re.MULTILINE)
            if matches:
                structure["has_numbered_sections"] = True
                structure["numbered_items"].extend(matches)

        # Detect bullet points
        if re.search(r'[•●○■▪▫◆◇]', text):
            structure["has_bullets"] = True

        # Detect potential section headers (ALL CAPS lines)
        headers = re.findall(r'^[A-Z][A-Z\s]{10,}$', text, re.MULTILINE)
        structure["section_headers"] = headers[:10]  # Limit to first 10

        # Detect table-like structures (multiple tabs or aligned spacing)
        if re.search(r'\t{2,}|\s{5,}\w+\s{5,}', text):
            structure["has_tables"] = True

        return structure

    def _is_extraction_quality_good(self, result: Dict) -> bool:
        """Determine if extraction quality is acceptable.

        Args:
            result: Extraction result dictionary

        Returns:
            True if quality is good, False otherwise
        """
        if not result.get("pages"):
            return False

        # Check if we got reasonable amount of text
        avg_chars_per_page = sum(p["char_count"] for p in result["pages"]) / len(result["pages"])

        # If average is less than 100 characters per page, quality is poor
        if avg_chars_per_page < 100:
            return False

        # Check if text looks corrupted (too many special characters)
        full_text = result.get("full_text", "")
        if full_text:
            special_char_ratio = len(re.findall(r'[^\w\s.,;:!?()-]', full_text)) / len(full_text)
            if special_char_ratio > 0.3:  # More than 30% special characters
                return False

        return True

    def extract_sections(self, pages_content: List[Dict]) -> List[Dict]:
        """Extract logical sections from pages.

        Args:
            pages_content: List of page content dictionaries

        Returns:
            List of section dictionaries with content and metadata
        """
        sections = []
        current_section = None
        current_content = []

        for page in pages_content:
            text = page["text"]
            page_num = page["page_number"]

            # Split into lines
            lines = text.split("\n")

            for line in lines:
                line = line.strip()
                if not line:
                    continue

                # Detect section headers
                if self._is_section_header(line):
                    # Save previous section
                    if current_section and current_content:
                        sections.append({
                            "title": current_section,
                            "content": "\n".join(current_content),
                            "start_page": sections[-1]["end_page"] + 1 if sections else 1,
                            "end_page": page_num
                        })

                    # Start new section
                    current_section = line
                    current_content = []
                else:
                    current_content.append(line)

        # Add last section
        if current_section and current_content:
            sections.append({
                "title": current_section,
                "content": "\n".join(current_content),
                "start_page": sections[-1]["end_page"] + 1 if sections else 1,
                "end_page": pages_content[-1]["page_number"]
            })

        return sections

    def _is_section_header(self, line: str) -> bool:
        """Determine if a line is likely a section header.

        Args:
            line: Text line to check

        Returns:
            True if likely a section header
        """
        # Check various header patterns
        patterns = [
            r'^\d+\.\s+[A-Z]',  # "1. Header"
            r'^\d+\.\d+\s+[A-Z]',  # "1.1 Header"
            r'^Article\s+\d+',  # "Article 1"
            r'^Section\s+\d+',  # "Section 1"
            r'^[A-Z][A-Z\s]{5,}$',  # "ALL CAPS HEADER"
            r'^\d+\)\s+[A-Z]',  # "1) Header"
        ]

        for pattern in patterns:
            if re.match(pattern, line):
                return True

        # Check if it's short and starts with capital
        if len(line) < 100 and line[0].isupper() and not line.endswith("."):
            # More likely to be a header
            return True

        return False
