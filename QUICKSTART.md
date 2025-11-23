# Quick Start Guide

Get up and running with Policy Document Agent in 5 minutes!

## Prerequisites

- Python 3.11+
- Redis
- OpenAI API key

## Installation

### 1. Clone and Setup

```bash
git clone <repository-url>
cd PriorityProcessingAgent
pip install -r requirements.txt
```

### 2. Configure Environment

```bash
cp .env.example .env
```

Edit `.env` and add your OpenAI API key:
```env
OPENAI_API_KEY=your_api_key_here
```

### 3. Start Redis

Using Docker (easiest):
```bash
docker run -d -p 6379:6379 redis:latest
```

Or install locally:
- **Ubuntu**: `sudo apt-get install redis-server && redis-server`
- **macOS**: `brew install redis && redis-server`

### 4. Start the Server

```bash
./start_server.sh
```

Or manually:
```bash
python -m src.api.main
```

The API will be available at: **http://localhost:8000**

API Docs: **http://localhost:8000/docs**

## First Request

### Using cURL

```bash
# Encode your PDF
PDF_BASE64=$(base64 -w 0 your_policy.pdf)

# Submit for processing
curl -X POST "http://localhost:8000/api/process" \
  -H "Content-Type: application/json" \
  -d "{\"document_base64\":\"$PDF_BASE64\"}"
```

### Using Python

```python
import base64
import requests

# Read and encode PDF
with open("your_policy.pdf", "rb") as f:
    pdf_base64 = base64.b64encode(f.read()).decode()

# Submit
response = requests.post(
    "http://localhost:8000/api/process",
    json={"document_base64": pdf_base64}
)

document_id = response.json()["document_id"]
print(f"Processing: {document_id}")
```

### Using the Example Client

```bash
python examples/client_example.py
```

## What Happens Next?

1. **PDF Processing** - Text extraction from your document
2. **Document Analysis** - Understanding document type and structure
3. **Chunking** - Breaking into processable pieces
4. **Policy Extraction** - Identifying all policies and conditions
5. **Decision Tree Generation** - Creating interactive eligibility questions
6. **Validation** - Ensuring accuracy and completeness

## Monitor Progress

### Stream Real-time Updates

```bash
curl -N "http://localhost:8000/api/process/{document_id}/stream"
```

### Check Status

```bash
curl "http://localhost:8000/api/process/{document_id}/status"
```

### Get Result

```bash
curl "http://localhost:8000/api/process/{document_id}/result"
```

## Expected Output

You'll receive a comprehensive JSON response containing:

- **Document Metadata** - Type, title, complexity
- **Policy Hierarchy** - All extracted policies with conditions
- **Decision Trees** - Interactive eligibility questions
- **Validation Results** - Quality scores and recommendations
- **Source References** - Exact quotes from the document

## Performance

Expected processing times:
- **5-10 pages**: ~10-20 seconds
- **10-20 pages**: ~20-40 seconds
- **20-30 pages**: ~40-90 seconds

## Troubleshooting

### API Won't Start

Check if Redis is running:
```bash
redis-cli ping
# Should return: PONG
```

### "Invalid API Key"

Verify your OpenAI API key in `.env`:
```bash
cat .env | grep OPENAI_API_KEY
```

### PDF Processing Fails

For scanned PDFs, install Tesseract:
```bash
# Ubuntu
sudo apt-get install tesseract-ocr

# macOS
brew install tesseract
```

### Slow Processing

Large or complex documents take longer. Use the streaming endpoint to monitor progress in real-time.

## Next Steps

- Read the full [README.md](README.md) for detailed documentation
- Check [examples/client_example.py](examples/client_example.py) for more usage patterns
- Visit [http://localhost:8000/docs](http://localhost:8000/docs) for interactive API documentation

## Need Help?

- Check logs for error details
- Ensure all dependencies are installed
- Verify Redis and OpenAI API are accessible
- Review the [README.md](README.md) troubleshooting section

## Example Use Cases

- **Insurance Policies** - Generate eligibility questionnaires
- **Legal Documents** - Extract requirements and conditions
- **Regulatory Compliance** - Map compliance requirements
- **Corporate Policies** - Create interactive policy guides
- **Healthcare Policies** - Build patient eligibility tools

Happy Processing! 🚀
