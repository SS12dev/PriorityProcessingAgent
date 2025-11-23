"""Example client for using the Policy Document Agent API."""
import base64
import json
import time
import requests
from pathlib import Path


class PolicyDocumentClient:
    """Client for interacting with Policy Document Agent API."""

    def __init__(self, base_url: str = "http://localhost:8000"):
        """Initialize the client.

        Args:
            base_url: Base URL of the API
        """
        self.base_url = base_url

    def process_document(
        self,
        pdf_path: str,
        document_id: str = None,
        stream_progress: bool = True
    ) -> dict:
        """Process a PDF document.

        Args:
            pdf_path: Path to PDF file
            document_id: Optional custom document ID
            stream_progress: Whether to stream progress updates

        Returns:
            Processing result dictionary
        """
        # Read and encode PDF
        with open(pdf_path, "rb") as f:
            pdf_base64 = base64.b64encode(f.read()).decode()

        # Submit for processing
        print(f"Submitting document: {pdf_path}")
        response = requests.post(
            f"{self.base_url}/api/process",
            json={
                "document_base64": pdf_base64,
                "document_id": document_id
            }
        )
        response.raise_for_status()

        result = response.json()
        document_id = result["document_id"]
        print(f"Document ID: {document_id}")
        print(f"Status: {result['status']}")

        # Stream progress if requested
        if stream_progress:
            self._stream_progress(document_id)

        # Get final result
        return self.get_result(document_id)

    def _stream_progress(self, document_id: str) -> None:
        """Stream progress updates.

        Args:
            document_id: Document identifier
        """
        print("\nStreaming progress updates:")
        print("-" * 60)

        stream_url = f"{self.base_url}/api/process/{document_id}/stream"

        try:
            response = requests.get(stream_url, stream=True, timeout=300)
            response.raise_for_status()

            for line in response.iter_lines():
                if line:
                    line = line.decode('utf-8')

                    if line.startswith('data: '):
                        data = json.loads(line[6:])

                        if 'status' in data:
                            status = data['status']
                            progress = data.get('progress_percentage', 0)
                            message = data.get('message', '')

                            print(f"[{progress:5.1f}%] {status:15s} - {message}")

                            if status in ['completed', 'failed']:
                                break

        except Exception as e:
            print(f"Error streaming progress: {e}")

        print("-" * 60)

    def get_result(self, document_id: str) -> dict:
        """Get processing result.

        Args:
            document_id: Document identifier

        Returns:
            Processing result
        """
        print(f"\nFetching result for document: {document_id}")

        # Poll until result is available
        max_attempts = 60
        for attempt in range(max_attempts):
            try:
                response = requests.get(
                    f"{self.base_url}/api/process/{document_id}/result"
                )

                if response.status_code == 200:
                    return response.json()
                elif response.status_code == 404:
                    # Result not ready yet
                    time.sleep(2)
                    continue
                else:
                    response.raise_for_status()

            except Exception as e:
                if attempt < max_attempts - 1:
                    time.sleep(2)
                    continue
                raise

        raise TimeoutError("Result not available after maximum attempts")

    def get_status(self, document_id: str) -> dict:
        """Get processing status.

        Args:
            document_id: Document identifier

        Returns:
            Status dictionary
        """
        response = requests.get(
            f"{self.base_url}/api/process/{document_id}/status"
        )
        response.raise_for_status()
        return response.json()

    def process_sync(self, pdf_path: str) -> dict:
        """Process document synchronously.

        Args:
            pdf_path: Path to PDF file

        Returns:
            Processing result
        """
        # Read and encode PDF
        with open(pdf_path, "rb") as f:
            pdf_base64 = base64.b64encode(f.read()).decode()

        print(f"Processing document synchronously: {pdf_path}")
        print("(This may take a while...)")

        response = requests.post(
            f"{self.base_url}/api/process/sync",
            json={"document_base64": pdf_base64},
            timeout=600  # 10 minutes timeout
        )
        response.raise_for_status()

        return response.json()

    def print_summary(self, result: dict) -> None:
        """Print a summary of the processing result.

        Args:
            result: Processing result dictionary
        """
        print("\n" + "=" * 60)
        print("PROCESSING SUMMARY")
        print("=" * 60)

        # Metadata
        metadata = result.get("metadata", {})
        print(f"\nDocument Type: {metadata.get('document_type', 'Unknown')}")
        print(f"Title: {metadata.get('title', 'Untitled')}")
        print(f"Pages: {metadata.get('total_pages', 0)}")
        print(f"Complexity: {metadata.get('complexity_score', 0):.2f}")

        # Policies
        hierarchy = result.get("policy_hierarchy", {})
        print(f"\nTotal Policies: {hierarchy.get('total_policies', 0)}")
        print(f"Root Policies: {len(hierarchy.get('root_policies', []))}")

        # Decision Trees
        trees = result.get("decision_trees", [])
        print(f"\nDecision Trees: {len(trees)}")

        if trees:
            for i, tree in enumerate(trees[:3], 1):  # Show first 3
                print(f"\n  Tree {i}: {tree.get('title', 'Untitled')}")
                print(f"    Nodes: {len(tree.get('nodes', {}))}")
                print(f"    Outcomes: {len(tree.get('all_outcomes', []))}")
                print(f"    Confidence: {tree.get('confidence', {}).get('score', 0):.2f}")

        # Validation
        validation = result.get("validation_results", [])
        if validation:
            print(f"\nValidation Results:")
            valid_count = sum(1 for v in validation if v.get('is_valid'))
            print(f"  Valid Trees: {valid_count}/{len(validation)}")

            for v in validation[:3]:  # Show first 3
                print(f"\n  Tree: {v.get('tree_id', 'Unknown')}")
                print(f"    Completeness: {v.get('completeness_score', 0):.2f}")
                print(f"    Consistency: {v.get('consistency_score', 0):.2f}")
                print(f"    Coverage: {v.get('coverage_score', 0):.2f}")
                print(f"    Issues: {len(v.get('issues', []))}")

        # Overall
        overall = result.get("overall_confidence", {})
        print(f"\nOverall Confidence: {overall.get('score', 0):.2f} ({overall.get('level', 'unknown')})")

        # Stats
        stats = result.get("processing_stats", {})
        print(f"\nProcessing Stats:")
        print(f"  Chunks: {stats.get('total_chunks', 0)}")
        print(f"  Extraction Method: {stats.get('extraction_method', 'unknown')}")
        print(f"  Strategy: {stats.get('processing_strategy', 'unknown')}")
        print(f"  Validation Passed: {stats.get('validation_passed', False)}")

        print("\n" + "=" * 60)


def main():
    """Main example function."""
    # Initialize client
    client = PolicyDocumentClient()

    # Check if API is running
    try:
        response = requests.get(f"{client.base_url}/health")
        print(f"API Status: {response.json()}")
    except Exception as e:
        print(f"Error: Cannot connect to API at {client.base_url}")
        print(f"Make sure the API is running: python -m src.api.main")
        return

    # Example 1: Process with streaming
    print("\n" + "=" * 60)
    print("EXAMPLE 1: Process Document with Streaming")
    print("=" * 60)

    # You would replace this with an actual PDF path
    # pdf_path = "path/to/your/policy.pdf"
    # result = client.process_document(pdf_path, stream_progress=True)
    # client.print_summary(result)

    # Save result to file
    # with open("result.json", "w") as f:
    #     json.dump(result, f, indent=2, default=str)
    # print("\nResult saved to: result.json")

    print("\nTo run this example:")
    print("1. Make sure the API is running: python -m src.api.main")
    print("2. Uncomment the code above and provide a PDF path")
    print("3. Run: python examples/client_example.py")

    # Example 2: Check status
    print("\n" + "=" * 60)
    print("EXAMPLE 2: Check Processing Status")
    print("=" * 60)

    # document_id = "your-document-id"
    # status = client.get_status(document_id)
    # print(json.dumps(status, indent=2))

    print("\nProvide a document_id to check status")


if __name__ == "__main__":
    main()
