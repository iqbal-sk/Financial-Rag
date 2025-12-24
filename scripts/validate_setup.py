#!/usr/bin/env python3
"""
Validation script to ensure HTML vs PDF ingestion is working correctly.

This script validates:
1. HTML file format preservation 
2. Table structure integrity
3. Semantic tag preservation
4. No PDF conversion artifacts
"""

import sys
from pathlib import Path
import re
from typing import Dict, Any, List
import logging

# Add src to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root / "src"))

from database.config import get_session
from database.models import Filing

logger = logging.getLogger(__name__)


def analyze_file_format(file_path: Path) -> Dict[str, Any]:
    """Analyze if file is proper HTML/text format, not PDF converted."""
    
    with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
        content = f.read(1000)  # Read first 1KB
    
    analysis = {
        "file_path": str(file_path),
        "is_html_format": False,
        "has_table_tags": False,
        "has_semantic_structure": False,
        "pdf_artifacts": [],
        "html_indicators": [],
        "issues": []
    }
    
    # Check for HTML indicators
    html_patterns = [
        r'<html',
        r'<table',
        r'<tr>',
        r'<td>',
        r'<div',
        r'<span',
        r'<p>',
        r'<!DOCTYPE'
    ]
    
    for pattern in html_patterns:
        if re.search(pattern, content, re.IGNORECASE):
            analysis["html_indicators"].append(pattern)
    
    analysis["is_html_format"] = len(analysis["html_indicators"]) >= 3
    
    # Check for table structures
    table_indicators = [r'<table', r'<tr>', r'<td>', r'<th>']
    analysis["has_table_tags"] = any(
        re.search(pattern, content, re.IGNORECASE) for pattern in table_indicators
    )
    
    # Check for semantic structure
    semantic_indicators = [r'<div class=', r'<span style=', r'<b>', r'<i>', r'<strong>']
    analysis["has_semantic_structure"] = any(
        re.search(pattern, content, re.IGNORECASE) for pattern in semantic_indicators
    )
    
    # Check for PDF conversion artifacts
    pdf_artifacts = [
        (r'%PDF-1\.\d', "PDF header found"),
        (r'>>startxref', "PDF xref table"),
        (r'/Type\s*/Page', "PDF page object"),
        (r'stream\s*\n.*?\nendstream', "PDF stream object"),
        (r'[A-Za-z]\s+[A-Za-z]\s+[A-Za-z]\s+[A-Za-z]', "Excessive spacing (OCR artifact)")
    ]
    
    for pattern, description in pdf_artifacts:
        if re.search(pattern, content):
            analysis["pdf_artifacts"].append(description)
    
    # Identify issues
    if not analysis["is_html_format"]:
        analysis["issues"].append("File does not appear to be HTML format")
    
    if analysis["pdf_artifacts"]:
        analysis["issues"].append("PDF conversion artifacts detected")
    
    if not analysis["has_table_tags"]:
        analysis["issues"].append("No HTML table tags found - may impact parsing")
    
    return analysis


def validate_table_structure(file_path: Path) -> Dict[str, Any]:
    """Validate that table structures are preserved properly."""
    
    try:
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()
    except Exception as e:
        return {"error": f"Could not read file: {e}"}
    
    validation = {
        "file_path": str(file_path),
        "total_tables": 0,
        "complete_tables": 0,
        "broken_tables": [],
        "table_health_score": 0.0
    }
    
    # Find all table structures
    table_pattern = r'<table[^>]*>.*?</table>'
    tables = re.findall(table_pattern, content, re.DOTALL | re.IGNORECASE)
    validation["total_tables"] = len(tables)
    
    if validation["total_tables"] == 0:
        # Look for potential broken table structures
        if '<table' in content.lower():
            validation["broken_tables"].append("Found <table> tags but no complete table structures")
        return validation
    
    for i, table in enumerate(tables):
        issues = []
        
        # Check for basic table integrity
        if '<tr' not in table.lower():
            issues.append("No table rows found")
        
        if '<td' not in table.lower() and '<th' not in table.lower():
            issues.append("No table cells found")
        
        # Check for common structural issues
        tr_count = len(re.findall(r'<tr[^>]*>', table, re.IGNORECASE))
        td_th_count = len(re.findall(r'<t[dh][^>]*>', table, re.IGNORECASE))
        
        if tr_count > 0 and td_th_count == 0:
            issues.append("Rows without cells")
        
        if not issues:
            validation["complete_tables"] += 1
        else:
            validation["broken_tables"].append(f"Table {i+1}: {'; '.join(issues)}")
    
    # Calculate health score
    if validation["total_tables"] > 0:
        validation["table_health_score"] = validation["complete_tables"] / validation["total_tables"]
    
    return validation


def analyze_financial_content(file_path: Path) -> Dict[str, Any]:
    """Analyze if financial data is properly preserved."""
    
    try:
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()
    except Exception as e:
        return {"error": f"Could not read file: {e}"}
    
    analysis = {
        "file_path": str(file_path),
        "financial_indicators": [],
        "currency_patterns": 0,
        "date_patterns": 0,
        "financial_sections": [],
        "potential_issues": []
    }
    
    # Financial indicators
    financial_keywords = [
        "revenue", "income", "assets", "liabilities", "cash", "expenses",
        "earnings", "profit", "loss", "equity", "debt", "margin"
    ]
    
    for keyword in financial_keywords:
        count = len(re.findall(rf'\b{keyword}\b', content, re.IGNORECASE))
        if count > 0:
            analysis["financial_indicators"].append((keyword, count))
    
    # Currency patterns
    currency_patterns = [
        r'\$[\d,]+(?:\.\d{2})?',  # Dollar amounts
        r'\([\d,]+\)',           # Negative amounts in parentheses
        r'\d+\.\d{2}%',          # Percentages
    ]
    
    for pattern in currency_patterns:
        analysis["currency_patterns"] += len(re.findall(pattern, content))
    
    # Date patterns
    date_patterns = [
        r'\b\d{4}\b',            # Years
        r'\b\d{1,2}/\d{1,2}/\d{4}\b',  # MM/DD/YYYY
        r'\b[A-Za-z]{3,9}\s+\d{1,2},\s+\d{4}\b'  # Month DD, YYYY
    ]
    
    for pattern in date_patterns:
        analysis["date_patterns"] += len(re.findall(pattern, content))
    
    # Financial sections
    section_patterns = [
        (r'consolidated statements? of operations', 'Income Statement'),
        (r'consolidated balance sheets?', 'Balance Sheet'),
        (r'consolidated statements? of cash flows?', 'Cash Flow Statement'),
        (r'notes to consolidated financial statements', 'Notes'),
        (r'item 7[.\s]*management', 'MD&A Section')
    ]
    
    for pattern, name in section_patterns:
        if re.search(pattern, content, re.IGNORECASE):
            analysis["financial_sections"].append(name)
    
    # Identify potential issues
    if analysis["currency_patterns"] < 10:
        analysis["potential_issues"].append("Very few currency amounts found")
    
    if len(analysis["financial_indicators"]) < 5:
        analysis["potential_issues"].append("Limited financial terminology found")
    
    if not analysis["financial_sections"]:
        analysis["potential_issues"].append("No standard financial statement sections identified")
    
    return analysis


def validate_all_downloaded_files():
    """Validate all downloaded files for HTML format and structure."""
    session = get_session()
    
    try:
        downloaded_filings = session.query(Filing).filter_by(
            ingestion_status="downloaded"
        ).all()
        
        if not downloaded_filings:
            print("No downloaded files found to validate")
            print("   Run: python scripts/seed_companies.py")
            print("   Then: python src/ingestion/edgar_downloader.py")
            return
        
        print(f"Validating {len(downloaded_filings)} downloaded SEC filings...\n")
        
        validation_summary = {
            "total_files": len(downloaded_filings),
            "html_format_files": 0,
            "table_structure_ok": 0,
            "financial_content_ok": 0,
            "issues_found": []
        }
        
        for filing in downloaded_filings:
            print(f"Analyzing {filing.accession_number} ({filing.filing_type})...")
            
            if not filing.raw_html_path:
                validation_summary["issues_found"].append(f"{filing.accession_number}: No file path")
                continue
                
            file_path = Path("data") / filing.raw_html_path
            
            if not file_path.exists():
                validation_summary["issues_found"].append(f"{filing.accession_number}: File missing")
                continue
            
            # Format analysis
            format_analysis = analyze_file_format(file_path)
            if format_analysis["is_html_format"]:
                validation_summary["html_format_files"] += 1
                print("   HTML format confirmed")
            else:
                validation_summary["issues_found"].append(f"{filing.accession_number}: Not HTML format")
                print("   Not proper HTML format")
            
            if format_analysis["pdf_artifacts"]:
                print(f"   PDF artifacts: {', '.join(format_analysis['pdf_artifacts'])}")
            
            # Table structure
            table_analysis = validate_table_structure(file_path)
            if table_analysis["table_health_score"] >= 0.8:
                validation_summary["table_structure_ok"] += 1
                print(f"   Table structure healthy ({table_analysis['complete_tables']}/{table_analysis['total_tables']} tables)")
            else:
                print(f"   Table issues: {table_analysis['table_health_score']:.1%} healthy")
                if table_analysis["broken_tables"]:
                    for issue in table_analysis["broken_tables"][:2]:  # Show first 2
                        print(f"      - {issue}")
            
            # Financial content
            financial_analysis = analyze_financial_content(file_path)
            if len(financial_analysis["financial_sections"]) >= 2:
                validation_summary["financial_content_ok"] += 1
                print(f"   Financial sections found: {', '.join(financial_analysis['financial_sections'])}")
            else:
                print("   Limited financial content identified")
            
            print()  # Blank line between files
        
        # Summary
        print("=" * 60)
        print("VALIDATION SUMMARY")
        print("=" * 60)
        print(f"Total files analyzed: {validation_summary['total_files']}")
        print(f"HTML format files: {validation_summary['html_format_files']}")
        print(f"Good table structure: {validation_summary['table_structure_ok']}")
        print(f"Financial content OK: {validation_summary['financial_content_ok']}")
        
        if validation_summary["issues_found"]:
            print(f"\nIssues found ({len(validation_summary['issues_found'])}):")
            for issue in validation_summary["issues_found"]:
                print(f"   - {issue}")
        
        # Success criteria
        html_success_rate = validation_summary["html_format_files"] / validation_summary["total_files"]
        
        print(f"\nSUCCESS METRICS:")
        print(f"   HTML Format Success: {html_success_rate:.1%}")
        print(f"   Table Structure Success: {validation_summary['table_structure_ok']/validation_summary['total_files']:.1%}")
        print(f"   Financial Content Success: {validation_summary['financial_content_ok']/validation_summary['total_files']:.1%}")
        
        if html_success_rate >= 0.8:
            print("\nVALIDATION PASSED: HTML ingestion is working correctly!")
            print("   Ready to proceed with document parsing (LlamaParse)")
        else:
            print("\nVALIDATION FAILED: Issues with HTML format preservation")
            print("   Review ingestion pipeline for PDF conversion")
        
    finally:
        session.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    validate_all_downloaded_files()