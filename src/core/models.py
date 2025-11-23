"""Data models for the Policy Document Agent."""
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional, Union
from pydantic import BaseModel, Field, ConfigDict


# ============================================================================
# Enums
# ============================================================================

class DocumentType(str, Enum):
    """Types of policy documents."""
    INSURANCE = "insurance"
    LEGAL = "legal"
    REGULATORY = "regulatory"
    CORPORATE = "corporate"
    HEALTHCARE = "healthcare"
    FINANCIAL = "financial"
    UNKNOWN = "unknown"


class ProcessingStatus(str, Enum):
    """Status of document processing."""
    PENDING = "pending"
    ANALYZING = "analyzing"
    EXTRACTING = "extracting"
    GENERATING_TREES = "generating_trees"
    VALIDATING = "validating"
    COMPLETED = "completed"
    FAILED = "failed"


class QuestionType(str, Enum):
    """Types of questions in decision trees."""
    YES_NO = "yes_no"
    MULTIPLE_CHOICE = "multiple_choice"
    NUMERIC_RANGE = "numeric_range"
    TEXT_INPUT = "text_input"
    DATE = "date"
    CURRENCY = "currency"


class ConfidenceLevel(str, Enum):
    """Confidence levels for extractions."""
    HIGH = "high"  # >= 0.8
    MEDIUM = "medium"  # >= 0.6
    LOW = "low"  # < 0.6


# ============================================================================
# Source Reference Models
# ============================================================================

class SourceReference(BaseModel):
    """Reference to source material in the document."""
    model_config = ConfigDict(frozen=True)

    section: str = Field(..., description="Section identifier or number")
    page: int = Field(..., description="Page number in the document")
    quoted_text: str = Field(..., description="Exact text from the source")
    context: Optional[str] = Field(None, description="Surrounding context if helpful")


class ConfidenceScore(BaseModel):
    """Confidence scoring for extractions."""
    score: float = Field(..., ge=0.0, le=1.0, description="Confidence score between 0 and 1")
    level: ConfidenceLevel = Field(..., description="Categorical confidence level")
    reasoning: Optional[str] = Field(None, description="Explanation for the confidence score")

    @classmethod
    def from_score(cls, score: float, reasoning: Optional[str] = None) -> "ConfidenceScore":
        """Create ConfidenceScore from a numeric score."""
        if score >= 0.8:
            level = ConfidenceLevel.HIGH
        elif score >= 0.6:
            level = ConfidenceLevel.MEDIUM
        else:
            level = ConfidenceLevel.LOW
        return cls(score=score, level=level, reasoning=reasoning)


# ============================================================================
# Document Analysis Models
# ============================================================================

class DocumentMetadata(BaseModel):
    """Metadata extracted from the document."""
    title: Optional[str] = None
    document_type: DocumentType
    domain: Optional[str] = None
    version: Optional[str] = None
    effective_date: Optional[str] = None
    total_pages: int
    has_table_of_contents: bool = False
    has_appendices: bool = False
    complexity_score: float = Field(..., ge=0.0, le=1.0)


class DocumentStructure(BaseModel):
    """Structural information about the document."""
    sections: List[str] = Field(default_factory=list)
    hierarchical: bool = Field(default=False, description="Whether document uses hierarchical numbering")
    has_definitions_section: bool = False
    administrative_sections: List[str] = Field(
        default_factory=list,
        description="Sections to filter out (TOC, bibliography, etc.)"
    )
    cross_references: Dict[str, List[str]] = Field(
        default_factory=dict,
        description="Map of section references to other sections"
    )


class DocumentAnalysis(BaseModel):
    """Complete analysis of the document."""
    metadata: DocumentMetadata
    structure: DocumentStructure
    processing_strategy: str = Field(..., description="Recommended processing approach")
    estimated_chunks: int = Field(..., description="Estimated number of chunks needed")
    confidence: ConfidenceScore


# ============================================================================
# Policy Models
# ============================================================================

class PolicyDefinition(BaseModel):
    """A key term or definition extracted from the policy."""
    term: str
    definition: str
    source: SourceReference
    related_terms: List[str] = Field(default_factory=list)


class PolicyCondition(BaseModel):
    """A single condition within a policy."""
    condition_id: str = Field(..., description="Unique identifier for this condition")
    description: str
    condition_type: str = Field(..., description="Type of condition (eligibility, exclusion, requirement, etc.)")
    source: SourceReference
    dependencies: List[str] = Field(
        default_factory=list,
        description="IDs of other conditions this depends on"
    )
    logical_operator: Optional[str] = Field(None, description="AND/OR if part of complex logic")


class Policy(BaseModel):
    """A policy or sub-policy extracted from the document."""
    policy_id: str = Field(..., description="Unique identifier")
    title: str
    description: str
    level: int = Field(..., description="Hierarchy level (0 = top level)")
    parent_id: Optional[str] = Field(None, description="Parent policy ID if sub-policy")
    conditions: List[PolicyCondition] = Field(default_factory=list)
    definitions: List[PolicyDefinition] = Field(default_factory=list)
    source: SourceReference
    sub_policies: List[str] = Field(default_factory=list, description="IDs of sub-policies")
    confidence: ConfidenceScore


class PolicyHierarchy(BaseModel):
    """Complete hierarchical structure of all policies."""
    document_id: str
    policies: Dict[str, Policy] = Field(
        default_factory=dict,
        description="Map of policy_id to Policy"
    )
    root_policies: List[str] = Field(
        default_factory=list,
        description="IDs of top-level policies"
    )
    total_policies: int = 0
    extraction_timestamp: datetime = Field(default_factory=datetime.utcnow)


# ============================================================================
# Decision Tree Models
# ============================================================================

class QuestionOption(BaseModel):
    """An option for multiple choice questions."""
    option_id: str
    text: str
    value: Any = Field(..., description="The value this option represents")
    next_node_id: Optional[str] = Field(None, description="ID of next node if this option is selected")


class Question(BaseModel):
    """A question in the decision tree."""
    question_id: str = Field(..., description="Unique identifier")
    question_type: QuestionType
    text: str = Field(..., description="The question text")
    explanation: Optional[str] = Field(None, description="Additional context or help text")
    required: bool = True

    # Type-specific fields
    options: Optional[List[QuestionOption]] = Field(None, description="For multiple choice")
    min_value: Optional[float] = Field(None, description="For numeric range")
    max_value: Optional[float] = Field(None, description="For numeric range")
    validation_pattern: Optional[str] = Field(None, description="Regex for text input")

    # Source and metadata
    source: SourceReference
    related_conditions: List[str] = Field(
        default_factory=list,
        description="Policy condition IDs this question addresses"
    )


class DecisionOutcome(BaseModel):
    """An outcome/result from the decision tree."""
    outcome_id: str
    result: str = Field(..., description="The decision result")
    explanation: str = Field(..., description="Detailed explanation of this outcome")
    policy_references: List[str] = Field(
        default_factory=list,
        description="Policy IDs that led to this outcome"
    )
    source_references: List[SourceReference] = Field(default_factory=list)
    confidence: ConfidenceScore


class DecisionNode(BaseModel):
    """A node in the decision tree."""
    node_id: str
    node_type: str = Field(..., description="question, outcome, or logic_gate")

    # For question nodes
    question: Optional[Question] = None

    # For outcome nodes
    outcome: Optional[DecisionOutcome] = None

    # For logic nodes (AND/OR gates)
    logic_operator: Optional[str] = None
    child_nodes: List[str] = Field(default_factory=list)

    # Navigation
    next_node_map: Dict[str, str] = Field(
        default_factory=dict,
        description="Maps answer values to next node IDs"
    )
    default_next: Optional[str] = Field(None, description="Default next node")


class DecisionTree(BaseModel):
    """A complete decision tree for a policy."""
    tree_id: str
    policy_id: str = Field(..., description="The policy this tree represents")
    title: str
    description: str
    root_node_id: str = Field(..., description="Starting node of the tree")
    nodes: Dict[str, DecisionNode] = Field(
        default_factory=dict,
        description="Map of node_id to DecisionNode"
    )
    all_outcomes: List[str] = Field(
        default_factory=list,
        description="IDs of all possible outcome nodes"
    )
    confidence: ConfidenceScore
    generation_timestamp: datetime = Field(default_factory=datetime.utcnow)


# ============================================================================
# Validation Models
# ============================================================================

class ValidationIssue(BaseModel):
    """An issue found during validation."""
    severity: str = Field(..., description="critical, warning, or info")
    category: str = Field(..., description="Category of the issue")
    description: str
    affected_items: List[str] = Field(
        default_factory=list,
        description="IDs of affected policies, trees, or nodes"
    )
    recommendation: Optional[str] = None


class ValidationResult(BaseModel):
    """Result of validating a decision tree."""
    tree_id: str
    is_valid: bool
    completeness_score: float = Field(..., ge=0.0, le=1.0)
    consistency_score: float = Field(..., ge=0.0, le=1.0)
    coverage_score: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="How well the tree covers all policy conditions"
    )
    issues: List[ValidationIssue] = Field(default_factory=list)
    recommendations: List[str] = Field(default_factory=list)
    needs_reprocessing: bool = False
    validation_timestamp: datetime = Field(default_factory=datetime.utcnow)


# ============================================================================
# Processing Models
# ============================================================================

class ProcessingProgress(BaseModel):
    """Progress update for streaming."""
    status: ProcessingStatus
    current_stage: str
    current_section: Optional[str] = None
    progress_percentage: float = Field(..., ge=0.0, le=100.0)
    message: str
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class DocumentChunk(BaseModel):
    """A chunk of the document for processing."""
    chunk_id: str
    content: str
    page_start: int
    page_end: int
    section: Optional[str] = None
    token_count: int
    metadata: Dict[str, Any] = Field(default_factory=dict)


# ============================================================================
# API Models
# ============================================================================

class DocumentInput(BaseModel):
    """Input for document processing."""
    document_base64: str = Field(..., description="Base64-encoded PDF document")
    document_id: Optional[str] = Field(None, description="Optional ID for tracking")
    options: Dict[str, Any] = Field(
        default_factory=dict,
        description="Processing options and overrides"
    )


class ProcessingResult(BaseModel):
    """Complete result of document processing."""
    document_id: str
    metadata: DocumentMetadata
    policy_hierarchy: PolicyHierarchy
    decision_trees: List[DecisionTree]
    validation_results: List[ValidationResult]
    processing_stats: Dict[str, Any] = Field(
        default_factory=dict,
        description="Statistics about the processing"
    )
    overall_confidence: ConfidenceScore
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class ErrorResponse(BaseModel):
    """Error response model."""
    error: str
    detail: Optional[str] = None
    error_code: Optional[str] = None
    timestamp: datetime = Field(default_factory=datetime.utcnow)
