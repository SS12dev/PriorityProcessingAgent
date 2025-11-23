"""Validation system for decision trees and policy extractions."""
from datetime import datetime
from typing import Dict, List, Set, Tuple
from openai import AsyncOpenAI

from config.settings import settings
from src.core.models import (
    DecisionTree,
    Policy,
    PolicyHierarchy,
    ValidationResult,
    ValidationIssue,
    DecisionNode
)
from src.utils.logging_config import get_logger

logger = get_logger(__name__)


class TreeValidator:
    """Validates decision trees against source policies."""

    def __init__(self):
        """Initialize the tree validator."""
        self.logger = logger.bind(component="tree_validator")
        self.client = AsyncOpenAI(api_key=settings.openai_api_key)

    async def validate_trees(
        self,
        trees: List[DecisionTree],
        hierarchy: PolicyHierarchy
    ) -> List[ValidationResult]:
        """Validate all decision trees.

        Args:
            trees: List of decision trees to validate
            hierarchy: Source policy hierarchy

        Returns:
            List of ValidationResult objects
        """
        self.logger.info("Starting tree validation", trees=len(trees))

        results = []

        for tree in trees:
            try:
                result = await self._validate_single_tree(tree, hierarchy)
                results.append(result)

                self.logger.debug(
                    "Tree validated",
                    tree_id=tree.tree_id,
                    is_valid=result.is_valid,
                    issues=len(result.issues)
                )

            except Exception as e:
                self.logger.error(
                    "Validation failed for tree",
                    tree_id=tree.tree_id,
                    error=str(e)
                )
                # Create failure result
                results.append(ValidationResult(
                    tree_id=tree.tree_id,
                    is_valid=False,
                    completeness_score=0.0,
                    consistency_score=0.0,
                    coverage_score=0.0,
                    issues=[ValidationIssue(
                        severity="critical",
                        category="validation_error",
                        description=f"Validation failed: {str(e)}",
                        affected_items=[tree.tree_id]
                    )],
                    needs_reprocessing=True
                ))

        self.logger.info("Tree validation completed", results=len(results))
        return results

    async def _validate_single_tree(
        self,
        tree: DecisionTree,
        hierarchy: PolicyHierarchy
    ) -> ValidationResult:
        """Validate a single decision tree.

        Args:
            tree: Decision tree to validate
            hierarchy: Policy hierarchy

        Returns:
            ValidationResult
        """
        policy = hierarchy.policies.get(tree.policy_id)
        if not policy:
            return ValidationResult(
                tree_id=tree.tree_id,
                is_valid=False,
                completeness_score=0.0,
                consistency_score=0.0,
                coverage_score=0.0,
                issues=[ValidationIssue(
                    severity="critical",
                    category="missing_policy",
                    description="Source policy not found",
                    affected_items=[tree.tree_id]
                )],
                needs_reprocessing=True
            )

        issues = []

        # 1. Structural validation
        structural_issues = self._validate_structure(tree)
        issues.extend(structural_issues)

        # 2. Completeness validation (all conditions covered)
        completeness_score, completeness_issues = self._validate_completeness(tree, policy)
        issues.extend(completeness_issues)

        # 3. Consistency validation (logical consistency)
        consistency_score, consistency_issues = self._validate_consistency(tree)
        issues.extend(consistency_issues)

        # 4. Coverage validation (all paths lead to outcomes)
        coverage_score, coverage_issues = self._validate_coverage(tree)
        issues.extend(coverage_issues)

        # 5. Source reference validation
        reference_issues = self._validate_references(tree, policy)
        issues.extend(reference_issues)

        # Determine if valid
        critical_issues = [i for i in issues if i.severity == "critical"]
        is_valid = len(critical_issues) == 0

        # Determine if needs reprocessing (low scores or critical issues)
        needs_reprocessing = (
            not is_valid or
            completeness_score < settings.confidence_threshold or
            coverage_score < settings.confidence_threshold
        )

        # Generate recommendations
        recommendations = self._generate_recommendations(issues, tree, policy)

        return ValidationResult(
            tree_id=tree.tree_id,
            is_valid=is_valid,
            completeness_score=completeness_score,
            consistency_score=consistency_score,
            coverage_score=coverage_score,
            issues=issues,
            recommendations=recommendations,
            needs_reprocessing=needs_reprocessing,
            validation_timestamp=datetime.utcnow()
        )

    def _validate_structure(self, tree: DecisionTree) -> List[ValidationIssue]:
        """Validate tree structural integrity.

        Args:
            tree: Decision tree to validate

        Returns:
            List of validation issues
        """
        issues = []

        # Check if root node exists
        if not tree.root_node_id:
            issues.append(ValidationIssue(
                severity="critical",
                category="structure",
                description="Tree has no root node",
                affected_items=[tree.tree_id]
            ))
            return issues

        if tree.root_node_id not in tree.nodes:
            issues.append(ValidationIssue(
                severity="critical",
                category="structure",
                description="Root node ID not found in nodes",
                affected_items=[tree.tree_id, tree.root_node_id]
            ))

        # Check if all referenced nodes exist
        all_referenced_nodes = set()
        for node in tree.nodes.values():
            if node.next_node_map:
                all_referenced_nodes.update(node.next_node_map.values())
            if node.default_next:
                all_referenced_nodes.add(node.default_next)
            if node.child_nodes:
                all_referenced_nodes.update(node.child_nodes)
            if node.question and node.question.options:
                for option in node.question.options:
                    if option.next_node_id:
                        all_referenced_nodes.add(option.next_node_id)

        missing_nodes = all_referenced_nodes - set(tree.nodes.keys())
        if missing_nodes:
            issues.append(ValidationIssue(
                severity="critical",
                category="structure",
                description=f"Referenced nodes not found: {', '.join(list(missing_nodes)[:5])}",
                affected_items=list(missing_nodes)
            ))

        # Check if there are any outcomes
        if not tree.all_outcomes:
            issues.append(ValidationIssue(
                severity="critical",
                category="structure",
                description="Tree has no outcome nodes",
                affected_items=[tree.tree_id]
            ))

        # Check for isolated nodes (not reachable from root)
        reachable_nodes = self._find_reachable_nodes(tree)
        isolated_nodes = set(tree.nodes.keys()) - reachable_nodes
        if isolated_nodes:
            issues.append(ValidationIssue(
                severity="warning",
                category="structure",
                description=f"Isolated nodes found: {len(isolated_nodes)} nodes not reachable from root",
                affected_items=list(isolated_nodes)
            ))

        return issues

    def _validate_completeness(
        self,
        tree: DecisionTree,
        policy: Policy
    ) -> Tuple[float, List[ValidationIssue]]:
        """Validate that all policy conditions are represented.

        Args:
            tree: Decision tree
            policy: Source policy

        Returns:
            Tuple of (completeness_score, issues)
        """
        issues = []

        if not policy.conditions:
            # No conditions to validate
            return (1.0, issues)

        # Get all condition IDs from policy
        policy_conditions = {c.condition_id for c in policy.conditions}

        # Get all condition IDs referenced in tree questions
        referenced_conditions = set()
        for node in tree.nodes.values():
            if node.question:
                referenced_conditions.update(node.question.related_conditions)

        # Find missing conditions
        missing_conditions = policy_conditions - referenced_conditions
        if missing_conditions:
            issues.append(ValidationIssue(
                severity="critical",
                category="completeness",
                description=f"Missing conditions: {len(missing_conditions)} conditions not represented in tree",
                affected_items=list(missing_conditions),
                recommendation="Add questions to address all policy conditions"
            ))

        # Calculate completeness score
        completeness_score = len(referenced_conditions) / len(policy_conditions)

        return (completeness_score, issues)

    def _validate_consistency(
        self,
        tree: DecisionTree
    ) -> Tuple[float, List[ValidationIssue]]:
        """Validate logical consistency.

        Args:
            tree: Decision tree

        Returns:
            Tuple of (consistency_score, issues)
        """
        issues = []
        consistency_problems = 0

        # Check for circular references
        circular_paths = self._detect_circular_references(tree)
        if circular_paths:
            issues.append(ValidationIssue(
                severity="critical",
                category="consistency",
                description="Circular references detected",
                affected_items=circular_paths,
                recommendation="Remove circular references to prevent infinite loops"
            ))
            consistency_problems += len(circular_paths)

        # Check for contradictory paths (simplified check)
        # In production, this would be more sophisticated
        for node in tree.nodes.values():
            if node.node_type == "logic_gate":
                if not node.logic_operator:
                    issues.append(ValidationIssue(
                        severity="warning",
                        category="consistency",
                        description="Logic gate missing operator",
                        affected_items=[node.node_id]
                    ))
                    consistency_problems += 1

        # Calculate consistency score
        total_checks = len(tree.nodes)
        consistency_score = max(0.0, 1.0 - (consistency_problems / max(total_checks, 1)))

        return (consistency_score, issues)

    def _validate_coverage(
        self,
        tree: DecisionTree
    ) -> Tuple[float, List[ValidationIssue]]:
        """Validate that all paths lead to outcomes.

        Args:
            tree: Decision tree

        Returns:
            Tuple of (coverage_score, issues)
        """
        issues = []

        # Find all paths from root to outcomes
        dead_ends = []
        for node_id, node in tree.nodes.items():
            if node.node_type == "outcome":
                continue  # Outcomes are expected to be terminals

            # Check if node has valid next nodes
            has_valid_next = False

            if node.next_node_map:
                has_valid_next = True
            elif node.default_next:
                has_valid_next = True
            elif node.question and node.question.options:
                if any(opt.next_node_id for opt in node.question.options):
                    has_valid_next = True

            if not has_valid_next:
                dead_ends.append(node_id)

        if dead_ends:
            issues.append(ValidationIssue(
                severity="critical",
                category="coverage",
                description=f"Dead-end nodes found: {len(dead_ends)} nodes don't lead to outcomes",
                affected_items=dead_ends,
                recommendation="Ensure all question nodes have next nodes defined"
            ))

        # Calculate coverage score
        total_nodes = len([n for n in tree.nodes.values() if n.node_type != "outcome"])
        coverage_score = max(0.0, 1.0 - (len(dead_ends) / max(total_nodes, 1)))

        return (coverage_score, issues)

    def _validate_references(
        self,
        tree: DecisionTree,
        policy: Policy
    ) -> List[ValidationIssue]:
        """Validate source references.

        Args:
            tree: Decision tree
            policy: Source policy

        Returns:
            List of validation issues
        """
        issues = []

        # Check if questions have source references
        questions_without_sources = []
        for node in tree.nodes.values():
            if node.question:
                if not node.question.source or not node.question.source.quoted_text:
                    questions_without_sources.append(node.node_id)

        if questions_without_sources:
            issues.append(ValidationIssue(
                severity="warning",
                category="references",
                description=f"Questions without source references: {len(questions_without_sources)}",
                affected_items=questions_without_sources,
                recommendation="Add source references for traceability"
            ))

        # Check if outcomes have source references
        outcomes_without_sources = []
        for node in tree.nodes.values():
            if node.outcome:
                if not node.outcome.source_references:
                    outcomes_without_sources.append(node.node_id)

        if outcomes_without_sources:
            issues.append(ValidationIssue(
                severity="warning",
                category="references",
                description=f"Outcomes without source references: {len(outcomes_without_sources)}",
                affected_items=outcomes_without_sources
            ))

        return issues

    def _find_reachable_nodes(self, tree: DecisionTree) -> Set[str]:
        """Find all nodes reachable from root.

        Args:
            tree: Decision tree

        Returns:
            Set of reachable node IDs
        """
        if not tree.root_node_id or tree.root_node_id not in tree.nodes:
            return set()

        reachable = set()
        to_visit = [tree.root_node_id]

        while to_visit:
            node_id = to_visit.pop()
            if node_id in reachable:
                continue

            reachable.add(node_id)
            node = tree.nodes.get(node_id)
            if not node:
                continue

            # Add connected nodes
            if node.next_node_map:
                to_visit.extend(node.next_node_map.values())
            if node.default_next:
                to_visit.append(node.default_next)
            if node.child_nodes:
                to_visit.extend(node.child_nodes)
            if node.question and node.question.options:
                for option in node.question.options:
                    if option.next_node_id:
                        to_visit.append(option.next_node_id)

        return reachable

    def _detect_circular_references(self, tree: DecisionTree) -> List[str]:
        """Detect circular references in tree.

        Args:
            tree: Decision tree

        Returns:
            List of node IDs involved in circular references
        """
        circular_nodes = []

        def has_cycle(node_id: str, visited: Set[str], path: List[str]) -> bool:
            if node_id in path:
                # Found a cycle
                cycle_start = path.index(node_id)
                circular_nodes.extend(path[cycle_start:])
                return True

            if node_id in visited:
                return False

            visited.add(node_id)
            path.append(node_id)

            node = tree.nodes.get(node_id)
            if node:
                next_nodes = []
                if node.next_node_map:
                    next_nodes.extend(node.next_node_map.values())
                if node.default_next:
                    next_nodes.append(node.default_next)
                if node.child_nodes:
                    next_nodes.extend(node.child_nodes)

                for next_node_id in next_nodes:
                    if has_cycle(next_node_id, visited, path.copy()):
                        return True

            return False

        if tree.root_node_id:
            has_cycle(tree.root_node_id, set(), [])

        return list(set(circular_nodes))

    def _generate_recommendations(
        self,
        issues: List[ValidationIssue],
        tree: DecisionTree,
        policy: Policy
    ) -> List[str]:
        """Generate recommendations based on validation issues.

        Args:
            issues: List of validation issues
            tree: Decision tree
            policy: Source policy

        Returns:
            List of recommendation strings
        """
        recommendations = []

        # Count issues by category
        critical_count = len([i for i in issues if i.severity == "critical"])
        warning_count = len([i for i in issues if i.severity == "warning"])

        if critical_count > 0:
            recommendations.append(
                f"Address {critical_count} critical issues before using this tree in production"
            )

        if warning_count > 0:
            recommendations.append(
                f"Review {warning_count} warnings to improve tree quality"
            )

        # Specific recommendations based on issue categories
        categories = {i.category for i in issues}

        if "completeness" in categories:
            recommendations.append(
                "Ensure all policy conditions are represented in the decision tree"
            )

        if "coverage" in categories:
            recommendations.append(
                "Fix dead-end nodes to ensure all paths lead to outcomes"
            )

        if "consistency" in categories:
            recommendations.append(
                "Review logical consistency and remove any circular references"
            )

        if "references" in categories:
            recommendations.append(
                "Add source references to improve traceability"
            )

        # Add issue-specific recommendations
        for issue in issues:
            if issue.recommendation and issue.recommendation not in recommendations:
                recommendations.append(issue.recommendation)

        return recommendations[:10]  # Limit to 10 most important
