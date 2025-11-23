"""Policy extraction engine for extracting structured policy information."""
import json
import uuid
from datetime import datetime
from typing import Dict, List, Optional
from openai import AsyncOpenAI
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type
)

from config.settings import settings
from src.core.models import (
    Policy,
    PolicyCondition,
    PolicyDefinition,
    PolicyHierarchy,
    SourceReference,
    ConfidenceScore,
    DocumentChunk,
    DocumentAnalysis
)
from src.utils.logging_config import get_logger

logger = get_logger(__name__)


class PolicyExtractor:
    """Extracts policies, conditions, and definitions from document chunks."""

    def __init__(self):
        """Initialize the policy extractor."""
        self.logger = logger.bind(component="policy_extractor")
        self.client = AsyncOpenAI(api_key=settings.openai_api_key)

    async def extract_policies(
        self,
        chunks: List[DocumentChunk],
        analysis: DocumentAnalysis,
        document_id: str
    ) -> PolicyHierarchy:
        """Extract all policies from document chunks.

        Args:
            chunks: List of document chunks
            analysis: Document analysis
            document_id: Unique document identifier

        Returns:
            PolicyHierarchy with all extracted policies
        """
        self.logger.info("Starting policy extraction", chunks=len(chunks))

        all_policies = {}
        all_definitions = {}

        # First pass: Extract definitions if document has them
        if analysis.structure.has_definitions_section:
            definitions = await self._extract_definitions(chunks)
            for defn in definitions:
                all_definitions[defn.term] = defn
            self.logger.info("Extracted definitions", count=len(definitions))

        # Second pass: Extract policies from each chunk
        for i, chunk in enumerate(chunks):
            self.logger.debug(
                "Processing chunk for policy extraction",
                chunk_index=i,
                section=chunk.section
            )

            try:
                chunk_policies = await self._extract_policies_from_chunk(
                    chunk,
                    analysis,
                    all_definitions
                )

                for policy in chunk_policies:
                    all_policies[policy.policy_id] = policy

            except Exception as e:
                self.logger.error(
                    "Failed to extract policies from chunk",
                    chunk_id=chunk.chunk_id,
                    error=str(e)
                )
                continue

        # Third pass: Build hierarchy and relationships
        self.logger.info("Building policy hierarchy", total_policies=len(all_policies))
        hierarchy = await self._build_hierarchy(all_policies, document_id)

        # Add global definitions to policies
        for policy in hierarchy.policies.values():
            policy.definitions.extend(all_definitions.values())

        self.logger.info(
            "Policy extraction completed",
            total_policies=hierarchy.total_policies,
            root_policies=len(hierarchy.root_policies)
        )

        return hierarchy

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type(Exception)
    )
    async def _extract_policies_from_chunk(
        self,
        chunk: DocumentChunk,
        analysis: DocumentAnalysis,
        definitions: Dict[str, PolicyDefinition]
    ) -> List[Policy]:
        """Extract policies from a single chunk using LLM.

        Args:
            chunk: Document chunk to process
            analysis: Document analysis
            definitions: Previously extracted definitions

        Returns:
            List of extracted Policy objects
        """
        # Determine which model to use based on complexity
        model = settings.openai_model_primary
        if analysis.metadata.complexity_score > 0.7:
            model = settings.openai_model_complex

        prompt = self._build_extraction_prompt(chunk, analysis, definitions)

        response = await self.client.chat.completions.create(
            model=model,
            messages=[
                {
                    "role": "system",
                    "content": self._get_system_prompt()
                },
                {"role": "user", "content": prompt}
            ],
            temperature=0.2,
            response_format={"type": "json_object"}
        )

        result = json.loads(response.choices[0].message.content)

        # Convert JSON to Policy objects
        policies = self._parse_extraction_result(result, chunk)

        return policies

    def _build_extraction_prompt(
        self,
        chunk: DocumentChunk,
        analysis: DocumentAnalysis,
        definitions: Dict[str, PolicyDefinition]
    ) -> str:
        """Build the extraction prompt for the LLM.

        Args:
            chunk: Document chunk
            analysis: Document analysis
            definitions: Known definitions

        Returns:
            Formatted prompt string
        """
        definitions_context = ""
        if definitions:
            defs = [f"- {term}: {defn.definition}" for term, defn in list(definitions.items())[:10]]
            definitions_context = f"\n\nKnown Definitions:\n" + "\n".join(defs)

        prompt = f"""Extract all policies, sub-policies, and conditions from this document section.

Document Type: {analysis.metadata.document_type}
Section: {chunk.section or 'Unknown'}
Pages: {chunk.page_start}-{chunk.page_end}
{definitions_context}

Content:
{chunk.content}

Please extract and return a JSON object with the following structure:
{{
    "policies": [
        {{
            "title": "Policy title or identifier",
            "description": "Clear description of what this policy covers",
            "level": 0,  // Hierarchy level (0 = top level, 1 = sub-policy, etc.)
            "conditions": [
                {{
                    "description": "Specific condition or requirement",
                    "condition_type": "eligibility|exclusion|requirement|restriction|benefit",
                    "source_text": "Exact quote from document",
                    "page": {chunk.page_start},
                    "dependencies": [],  // Other condition descriptions this depends on
                    "logical_operator": "AND|OR|null"
                }}
            ],
            "source_text": "Exact quote establishing this policy",
            "page": {chunk.page_start},
            "confidence": 0.9  // 0.0 to 1.0
        }}
    ]
}}

Requirements:
1. Extract ALL policies and sub-policies, no matter how small
2. For each policy, identify ALL conditions
3. Provide exact quotes from the source text
4. Assign appropriate condition types
5. Identify dependencies between conditions
6. Be precise with confidence scores (lower if uncertain)
7. Maintain hierarchy levels correctly
8. Don't make assumptions - only extract what's explicitly stated

Return ONLY valid JSON, no other text."""

        return prompt

    def _get_system_prompt(self) -> str:
        """Get the system prompt for policy extraction.

        Returns:
            System prompt string
        """
        return """You are an expert policy analyst specializing in extracting structured information from policy documents.

Your task is to:
1. Carefully read and understand policy documents
2. Extract all policies, sub-policies, and conditions
3. Preserve exact source references and quotes
4. Identify relationships and dependencies
5. Maintain accurate confidence scores
6. Return well-structured JSON data

Be thorough, precise, and conservative with confidence scores. Every extraction must be traceable to source text."""

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type(Exception)
    )
    async def _extract_definitions(self, chunks: List[DocumentChunk]) -> List[PolicyDefinition]:
        """Extract term definitions from the document.

        Args:
            chunks: Document chunks (will look for definitions section)

        Returns:
            List of PolicyDefinition objects
        """
        # Find definition chunks
        def_chunks = [
            c for c in chunks
            if c.section and any(
                keyword in c.section.lower()
                for keyword in ["definition", "defined terms", "terminology", "interpretation"]
            )
        ]

        if not def_chunks:
            return []

        self.logger.info("Extracting definitions", chunks=len(def_chunks))

        all_definitions = []

        for chunk in def_chunks:
            prompt = f"""Extract all term definitions from this section.

Content:
{chunk.content}

Return a JSON object:
{{
    "definitions": [
        {{
            "term": "The term being defined",
            "definition": "The definition",
            "source_text": "Exact quote from document",
            "page": {chunk.page_start},
            "related_terms": ["list", "of", "related", "terms"]
        }}
    ]
}}

Extract ALL definitions. Return ONLY valid JSON."""

            response = await self.client.chat.completions.create(
                model=settings.openai_model_primary,
                messages=[
                    {"role": "system", "content": "You are a definitions extraction expert. Extract all term definitions from policy documents and return structured JSON."},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.1,
                response_format={"type": "json_object"}
            )

            result = json.loads(response.choices[0].message.content)

            for defn_data in result.get("definitions", []):
                definition = PolicyDefinition(
                    term=defn_data["term"],
                    definition=defn_data["definition"],
                    source=SourceReference(
                        section=chunk.section or "Definitions",
                        page=defn_data.get("page", chunk.page_start),
                        quoted_text=defn_data.get("source_text", defn_data["definition"])[:500]
                    ),
                    related_terms=defn_data.get("related_terms", [])
                )
                all_definitions.append(definition)

        return all_definitions

    def _parse_extraction_result(
        self,
        result: Dict,
        chunk: DocumentChunk
    ) -> List[Policy]:
        """Parse LLM extraction result into Policy objects.

        Args:
            result: JSON result from LLM
            chunk: Source chunk

        Returns:
            List of Policy objects
        """
        policies = []

        for policy_data in result.get("policies", []):
            # Create conditions
            conditions = []
            for cond_data in policy_data.get("conditions", []):
                condition = PolicyCondition(
                    condition_id=str(uuid.uuid4()),
                    description=cond_data["description"],
                    condition_type=cond_data.get("condition_type", "requirement"),
                    source=SourceReference(
                        section=chunk.section or "Unknown",
                        page=cond_data.get("page", chunk.page_start),
                        quoted_text=cond_data.get("source_text", cond_data["description"])[:500]
                    ),
                    dependencies=cond_data.get("dependencies", []),
                    logical_operator=cond_data.get("logical_operator")
                )
                conditions.append(condition)

            # Create policy
            policy = Policy(
                policy_id=str(uuid.uuid4()),
                title=policy_data["title"],
                description=policy_data["description"],
                level=policy_data.get("level", 0),
                parent_id=None,  # Will be set during hierarchy building
                conditions=conditions,
                definitions=[],  # Will be added later
                source=SourceReference(
                    section=chunk.section or "Unknown",
                    page=policy_data.get("page", chunk.page_start),
                    quoted_text=policy_data.get("source_text", policy_data["description"])[:500]
                ),
                sub_policies=[],  # Will be populated during hierarchy building
                confidence=ConfidenceScore.from_score(
                    policy_data.get("confidence", 0.8)
                )
            )

            policies.append(policy)

        return policies

    async def _build_hierarchy(
        self,
        policies: Dict[str, Policy],
        document_id: str
    ) -> PolicyHierarchy:
        """Build hierarchical structure of policies.

        Args:
            policies: Dictionary of policy_id -> Policy
            document_id: Document identifier

        Returns:
            PolicyHierarchy object
        """
        # Group policies by level
        levels = {}
        for policy in policies.values():
            level = policy.level
            if level not in levels:
                levels[level] = []
            levels[level].append(policy)

        # Establish parent-child relationships
        # This is a simplified version - in production, you'd use more sophisticated matching
        for level in sorted(levels.keys()):
            if level == 0:
                continue

            for policy in levels[level]:
                # Find potential parent in previous level
                potential_parents = levels.get(level - 1, [])

                # Simple heuristic: assign to parent based on section proximity
                if potential_parents:
                    # For now, assign to first parent at previous level
                    # In production, use more sophisticated matching based on:
                    # - Section numbering
                    # - Content similarity
                    # - Page proximity
                    parent = potential_parents[0]
                    policy.parent_id = parent.policy_id
                    parent.sub_policies.append(policy.policy_id)

        # Identify root policies
        root_policies = [p.policy_id for p in policies.values() if p.level == 0]

        return PolicyHierarchy(
            document_id=document_id,
            policies=policies,
            root_policies=root_policies,
            total_policies=len(policies),
            extraction_timestamp=datetime.utcnow()
        )
