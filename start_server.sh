#!/bin/bash

# Policy Document Agent - Startup Script

echo "=========================================="
echo "Policy Document Agent"
echo "=========================================="
echo ""

# Check if .env exists
if [ ! -f ".env" ]; then
    echo "Warning: .env file not found!"
    echo "Copying .env.example to .env..."
    cp .env.example .env
    echo ""
    echo "Please edit .env and add your OpenAI API key:"
    echo "  OPENAI_API_KEY=your_key_here"
    echo ""
    exit 1
fi

# Check if Redis is running
echo "Checking Redis connection..."
redis-cli ping > /dev/null 2>&1
if [ $? -ne 0 ]; then
    echo "Warning: Redis is not running!"
    echo ""
    echo "Please start Redis:"
    echo "  Docker: docker run -d -p 6379:6379 redis:latest"
    echo "  Local:  redis-server"
    echo ""
    exit 1
fi

echo "Redis: OK"
echo ""

# Check if Python dependencies are installed
echo "Checking Python dependencies..."
python -c "import fastapi" > /dev/null 2>&1
if [ $? -ne 0 ]; then
    echo "Installing dependencies..."
    pip install -r requirements.txt
    echo ""
fi

echo "Dependencies: OK"
echo ""

# Start the server
echo "Starting Policy Document Agent API..."
echo "API will be available at: http://localhost:8000"
echo "API Documentation: http://localhost:8000/docs"
echo ""
echo "Press Ctrl+C to stop"
echo "=========================================="
echo ""

python -m src.api.main
