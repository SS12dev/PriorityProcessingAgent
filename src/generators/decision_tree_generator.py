"""Decision tree generator for converting policies into interactive eligibility trees."""
import json
import uuid
from datetime import datetime
from typing import Dict, List, Optional, Tuple
from openai import AsyncOpenAI
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from config.settings import settings
from src.core.models import (
    DecisionTree,
    DecisionNode,
    DecisionOutcome,
    Question,
    QuestionOption,
    QuestionType,
    Policy,
    PolicyHierarchy,
    SourceReference,
    ConfidenceScore
)
from src.utils.logging_config import get_logger

logger = get_logger(__name__)


class DecisionTreeGenerator:
    """Generates decision trees with eligibility questions from policies."""

    def __init__(self):
        """Initialize the decision tree generator."""
        self.logger = logger.bind(component="decision_tree_generator")
        self.client = AsyncOpenAI(api_key=settings.openai_api_key)

    async def generate_trees(
        self,
        policy_hierarchy: PolicyHierarchy
    ) -> List[DecisionTree]:
        """Generate decision trees for all policies.

        Args:
            policy_hierarchy: Extracted policy hierarchy

        Returns:
            List of DecisionTree objects
        """
        self.logger.info(
            "Starting decision tree generation",
            total_policies=policy_hierarchy.total_policies
        )

        trees = []

        # Generate trees for root policies and their sub-policies
        for policy_id in policy_hierarchy.root_policies:
            policy = policy_hierarchy.policies[policy_id]

            try:
                tree = await self._generate_tree_for_policy(policy, policy_hierarchy)
                trees.append(tree)

                self.logger.debug(
                    "Generated decision tree",
                    policy_id=policy_id,
                    nodes=len(tree.nodes)
                )

            except Exception as e:
                self.logger.error(
                    "Failed to generate tree for policy",
                    policy_id=policy_id,
                    error=str(e)
                )
                continue

        self.logger.info("Decision tree generation completed", trees=len(trees))
        return trees

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type(Exception)
    )
    async def _generate_tree_for_policy(
        self,
        policy: Policy,
        hierarchy: PolicyHierarchy
    ) -> DecisionTree:
        """Generate a decision tree for a specific policy.

        Args:
            policy: Policy to generate tree for
            hierarchy: Full policy hierarchy for context

        Returns:
            DecisionTree object
        """
        self.logger.debug("Generating tree for policy", policy_id=policy.policy_id)

        # Get sub-policies if any
        sub_policies = [
            hierarchy.policies[sub_id]
            for sub_id in policy.sub_policies
            if sub_id in hierarchy.policies
        ]

        # Use LLM to generate decision tree structure
        tree_structure = await self._llm_generate_tree_structure(policy, sub_policies)

        # Build decision tree from structure
        tree = await self._build_decision_tree(tree_structure, policy, hierarchy)

        return tree

    async def _llm_generate_tree_structure(
        self,
        policy: Policy,
        sub_policies: List[Policy]
    ) -> Dict:
        """Use LLM to generate the decision tree structure.

        Args:
            policy: Main policy
            sub_policies: List of sub-policies

        Returns:
            Dictionary representing tree structure
        """
        prompt = self._build_tree_generation_prompt(policy, sub_policies)

        # Use complex model if policy has many conditions
        model = settings.openai_model_primary
        if len(policy.conditions) > 5 or len(sub_policies) > 3:
            model = settings.openai_model_complex

        response = await self.client.chat.completions.create(
            model=model,
            messages=[
                {
                    "role": "system",
                    "content": self._get_system_prompt()
                },
                {"role": "user", "content": prompt}
            ],
            temperature=0.3,
            response_format={"type": "json_object"}
        )

        result = json.loads(response.choices[0].message.content)
        return result

    def _build_tree_generation_prompt(
        self,
        policy: Policy,
        sub_policies: List[Policy]
    ) -> str:
        """Build prompt for tree generation.

        Args:
            policy: Main policy
            sub_policies: Sub-policies

        Returns:
            Formatted prompt string
        """
        conditions_text = "\n".join([
            f"{i+1}. {cond.description} (Type: {cond.condition_type})"
            + (f" - Depends on: {cond.dependencies}" if cond.dependencies else "")
            + (f" - Logic: {cond.logical_operator}" if cond.logical_operator else "")
            for i, cond in enumerate(policy.conditions)
        ])

        sub_policies_text = ""
        if sub_policies:
            sub_policies_text = "\n\nSub-Policies:\n" + "\n".join([
                f"- {sp.title}: {sp.description}"
                for sp in sub_policies
            ])

        definitions_text = ""
        if policy.definitions:
            defs = [f"- {d.term}: {d.definition}" for d in policy.definitions[:5]]
            definitions_text = "\n\nKey Definitions:\n" + "\n".join(defs)

        prompt = f"""Create a decision tree with eligibility questions for this policy.

Policy: {policy.title}
Description: {policy.description}

Conditions:
{conditions_text}
{sub_policies_text}
{definitions_text}

Generate a decision tree that:
1. Converts each condition into clear, specific questions
2. Determines the appropriate question type (yes_no, multiple_choice, numeric_range, text_input, date, currency)
3. Creates logical branching based on answers
4. Handles dependencies between conditions (AND/OR logic)
5. Defines all possible outcomes (eligible, not eligible, conditional eligibility, etc.)
6. Includes source references for each question

Return JSON with this structure:
{{
    "nodes": [
        {{
            "node_id": "unique_id",
            "node_type": "question",
            "question": {{
                "text": "Clear question text?",
                "question_type": "yes_no|multiple_choice|numeric_range|text_input|date|currency",
                "explanation": "Optional context or help text",
                "options": [  // Only for multiple_choice
                    {{"option_id": "opt1", "text": "Option text", "value": "value", "next_node_id": "node_id"}}
                ],
                "min_value": 0,  // Only for numeric_range
                "max_value": 100,
                "validation_pattern": "regex",  // Only for text_input
                "source_section": "Section reference",
                "source_page": 1,
                "source_text": "Exact quote from policy",
                "related_condition_indices": [0, 1]  // Which conditions this addresses
            }},
            "next_node_map": {{  // For yes_no and other types
                "yes": "next_node_id",
                "no": "other_node_id"
            }},
            "default_next": "fallback_node_id"
        }},
        {{
            "node_id": "outcome_id",
            "node_type": "outcome",
            "outcome": {{
                "result": "Eligible|Not Eligible|Conditional|etc",
                "explanation": "Detailed explanation",
                "policy_references": ["policy_id"],
                "source_section": "Section",
                "source_page": 1,
                "source_text": "Exact quote",
                "confidence": 0.9
            }}
        }},
        {{
            "node_id": "logic_gate_id",
            "node_type": "logic_gate",
            "logic_operator": "AND|OR",
            "child_nodes": ["node1", "node2"],
            "next_node_map": {{
                "all_true": "outcome_id",  // For AND
                "any_true": "outcome_id",  // For OR
                "all_false": "other_outcome_id"
            }}
        }}
    ],
    "root_node_id": "first_node_id",
    "confidence": 0.85
}}

Requirements:
1. Every condition must be represented in the tree
2. Questions must be clear and unambiguous
3. All possible paths must lead to outcomes
4. Include exact source references
5. Handle complex logic (AND/OR) with logic_gate nodes
6. Make questions user-friendly while maintaining accuracy
7. Provide helpful explanations
8. Be conservative with confidence scores

Return ONLY valid JSON."""

        return prompt

    def _get_system_prompt(self) -> str:
        """Get system prompt for tree generation.

        Returns:
            System prompt string
        """
        return """You are an expert in policy analysis and decision tree design.

Your task is to convert complex policy conditions into clear, interactive decision trees with eligibility questions.

You must:
1. Ensure every policy condition is represented in the tree
2. Create user-friendly questions that accurately reflect policy requirements
3. Design logical flow that handles all scenarios
4. Include proper source references for traceability
5. Handle complex conditional logic (AND/OR) correctly
6. Define all possible outcomes
7. Provide clear explanations at each step

Be thorough, accurate, and ensure the tree is complete and navigable."""

    async def _build_decision_tree(
        self,
        structure: Dict,
        policy: Policy,
        hierarchy: PolicyHierarchy
    ) -> DecisionTree:
        """Build DecisionTree object from LLM-generated structure.

        Args:
            structure: Tree structure from LLM
            policy: Source policy
            hierarchy: Full policy hierarchy

        Returns:
            Complete DecisionTree object
        """
        nodes = {}
        all_outcomes = []

        # Parse and create nodes
        for node_data in structure.get("nodes", []):
            node_id = node_data["node_id"]
            node_type = node_data["node_type"]

            if node_type == "question":
                node = self._create_question_node(node_data, policy)
            elif node_type == "outcome":
                node = self._create_outcome_node(node_data, policy)
                all_outcomes.append(node_id)
            elif node_type == "logic_gate":
                node = self._create_logic_gate_node(node_data)
            else:
                self.logger.warning("Unknown node type", type=node_type)
                continue

            nodes[node_id] = node

        # Build the tree
        tree = DecisionTree(
            tree_id=str(uuid.uuid4()),
            policy_id=policy.policy_id,
            title=f"Decision Tree: {policy.title}",
            description=f"Eligibility decision tree for {policy.title}",
            root_node_id=structure.get("root_node_id"),
            nodes=nodes,
            all_outcomes=all_outcomes,
            confidence=ConfidenceScore.from_score(
                structure.get("confidence", 0.8),
                reasoning="Generated from policy conditions"
            ),
            generation_timestamp=datetime.utcnow()
        )

        return tree

    def _create_question_node(self, node_data: Dict, policy: Policy) -> DecisionNode:
        """Create a question node.

        Args:
            node_data: Node data from LLM
            policy: Source policy

        Returns:
            DecisionNode with question
        """
        question_data = node_data["question"]

        # Create options if multiple choice
        options = None
        if question_data.get("options"):
            options = [
                QuestionOption(
                    option_id=opt["option_id"],
                    text=opt["text"],
                    value=opt["value"],
                    next_node_id=opt.get("next_node_id")
                )
                for opt in question_data["options"]
            ]

        # Get related conditions
        related_condition_indices = question_data.get("related_condition_indices", [])
        related_conditions = [
            policy.conditions[i].condition_id
            for i in related_condition_indices
            if i < len(policy.conditions)
        ]

        question = Question(
            question_id=str(uuid.uuid4()),
            question_type=QuestionType(question_data["question_type"]),
            text=question_data["text"],
            explanation=question_data.get("explanation"),
            required=True,
            options=options,
            min_value=question_data.get("min_value"),
            max_value=question_data.get("max_value"),
            validation_pattern=question_data.get("validation_pattern"),
            source=SourceReference(
                section=question_data.get("source_section", policy.source.section),
                page=question_data.get("source_page", policy.source.page),
                quoted_text=question_data.get("source_text", "")[:500]
            ),
            related_conditions=related_conditions
        )

        return DecisionNode(
            node_id=node_data["node_id"],
            node_type="question",
            question=question,
            next_node_map=node_data.get("next_node_map", {}),
            default_next=node_data.get("default_next")
        )

    def _create_outcome_node(self, node_data: Dict, policy: Policy) -> DecisionNode:
        """Create an outcome node.

        Args:
            node_data: Node data from LLM
            policy: Source policy

        Returns:
            DecisionNode with outcome
        """
        outcome_data = node_data["outcome"]

        outcome = DecisionOutcome(
            outcome_id=str(uuid.uuid4()),
            result=outcome_data["result"],
            explanation=outcome_data["explanation"],
            policy_references=outcome_data.get("policy_references", [policy.policy_id]),
            source_references=[
                SourceReference(
                    section=outcome_data.get("source_section", policy.source.section),
                    page=outcome_data.get("source_page", policy.source.page),
                    quoted_text=outcome_data.get("source_text", "")[:500]
                )
            ],
            confidence=ConfidenceScore.from_score(
                outcome_data.get("confidence", 0.85)
            )
        )

        return DecisionNode(
            node_id=node_data["node_id"],
            node_type="outcome",
            outcome=outcome
        )

    def _create_logic_gate_node(self, node_data: Dict) -> DecisionNode:
        """Create a logic gate node (AND/OR).

        Args:
            node_data: Node data from LLM

        Returns:
            DecisionNode representing logic gate
        """
        return DecisionNode(
            node_id=node_data["node_id"],
            node_type="logic_gate",
            logic_operator=node_data.get("logic_operator"),
            child_nodes=node_data.get("child_nodes", []),
            next_node_map=node_data.get("next_node_map", {})
        )
