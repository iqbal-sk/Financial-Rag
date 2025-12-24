# Financial RAG - Development Makefile
# Simplifies common development tasks

.PHONY: help install setup seed sync status validate resume clean

# Default target
help:
	@echo "Financial RAG - SEC Filing Analysis System"
	@echo ""
	@echo "Available commands:"
	@echo "  make install    - Install dependencies"
	@echo "  make setup      - Setup database and environment"
	@echo "  make seed       - Seed target companies"
	@echo "  make sync       - Download SEC filings"
	@echo "  make status     - Show sync status"
	@echo "  make validate   - Validate HTML ingestion"
	@echo "  make resume     - Resume failed downloads"
	@echo "  make clean      - Clean downloaded data"
	@echo ""
	@echo "Quick start: make install setup seed sync validate"

# Install Python dependencies
install:
	@echo "Installing dependencies..."
	pip install -r requirements.txt

# Setup database and environment
setup:
	@echo "Setting up database..."
	python scripts/setup_database.py

# Seed target companies
seed:
	@echo "Seeding target companies..."
	python scripts/seed_companies.py

# Download SEC filings
sync:
	@echo "Downloading SEC filings..."
	PYTHONPATH=$(PWD)/src python src/ingestion/edgar_downloader.py

# Show sync status
status:
	@echo "Checking sync status..."
	@find data/raw_html -name '*.txt' | wc -l | awk '{print "Downloaded files: " $$1}'

# Validate HTML ingestion
validate:
	@echo "Validating HTML ingestion..."
	python scripts/validate_setup.py

# Resume failed downloads
resume:
	@echo "Re-running sync (year-based downloads are idempotent)..."
	PYTHONPATH=$(PWD)/src python src/ingestion/edgar_downloader.py

# Clean downloaded data (use with caution)
clean:
	@echo "Cleaning downloaded data..."
	rm -rf data/raw_html/*
	rm -rf data/parsed_markdown/*
	@echo "Remember to reset filing status in database if needed"

# Development shortcuts
dev-reset: clean setup seed
	@echo "Development environment reset complete"

quick-start: install setup seed sync validate
	@echo "Quick start complete! System ready for SEC filing analysis."