#!/usr/bin/env python3
"""
Seed script for the 5 target companies with strategic complexity diversity.

Companies selected based on filing complexity analysis:
- AAPL: Clean tables, consistent structure (Simple baseline)
- BRK-A: Insurance complexity, restatements (Complex)  
- GOOGL: Segment reporting complexity (Tech)
- GE: Historical restructuring (Industrial)
- JPM: Regulatory tables (Financial)
"""

import sys
from pathlib import Path

# Add src to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root / "src"))

from database.config import get_session
from database.models import Company


# Strategic company selection for filing complexity diversity
SEED_COMPANIES = [
    {
        "cik": "0000320193",
        "ticker": "AAPL",
        "company_name": "Apple Inc.",
        "sic_code": 3571,
        "industry_sector": "Technology Hardware",
        "complexity_notes": "Clean tables, consistent structure - ideal baseline"
    },
    {
        "cik": "0001067983", 
        "ticker": "BRK-A",
        "company_name": "Berkshire Hathaway Inc.",
        "sic_code": 6331,
        "industry_sector": "Insurance",
        "complexity_notes": "Insurance complexity, frequent restatements"
    },
    {
        "cik": "0001652044",
        "ticker": "GOOGL", 
        "company_name": "Alphabet Inc.",
        "sic_code": 7370,
        "industry_sector": "Technology Services",
        "complexity_notes": "Complex segment reporting, multiple business units"
    },
    {
        "cik": "0000040545",
        "ticker": "GE",
        "company_name": "General Electric Company", 
        "sic_code": 3510,
        "industry_sector": "Industrial Conglomerates",
        "complexity_notes": "Historical restructuring, discontinued operations"
    },
    {
        "cik": "0000019617",
        "ticker": "JPM",
        "company_name": "JPMorgan Chase & Co.",
        "sic_code": 6021,
        "industry_sector": "Banking",
        "complexity_notes": "Heavy regulatory tables, loan loss provisions"
    }
]


def seed_companies():
    """Seed the database with our target companies."""
    session = get_session()
    
    try:
        print("Seeding target companies for SEC filing ingestion...\n")
        
        created_count = 0
        updated_count = 0
        
        for company_data in SEED_COMPANIES:
            # Extract complexity notes (not stored in DB)
            complexity_notes = company_data.pop("complexity_notes")
            
            # Check if company already exists
            existing = session.query(Company).filter_by(cik=company_data["cik"]).first()
            
            if existing:
                # Update existing company
                for key, value in company_data.items():
                    setattr(existing, key, value)
                updated_count += 1
                status = "Updated"
            else:
                # Create new company
                company = Company(**company_data)
                session.add(company)
                created_count += 1
                status = "Created"
            
            print(f"{status}: {company_data['ticker']} ({company_data['company_name']})")
            print(f"    CIK: {company_data['cik']} | SIC: {company_data['sic_code']}")
            print(f"    Complexity: {complexity_notes}")
            print()
        
        session.commit()
        
        print(f"Summary:")
        print(f"   • {created_count} companies created")
        print(f"   • {updated_count} companies updated")
        print(f"   • {len(SEED_COMPANIES)} total companies ready for ingestion")
        print()
        print("Next steps:")
        print("   1. Run: python src/ingestion/edgar_downloader.py")
        print("   2. Monitor progress in sec_filings.sync_jobs table")
        print("   3. Review downloaded files in data/raw_html/")
        
    except Exception as e:
        session.rollback()
        print(f"Error seeding companies: {e}")
        raise
    finally:
        session.close()


def verify_companies():
    """Verify all companies are correctly seeded."""
    session = get_session()
    
    try:
        companies = session.query(Company).all()
        print(f"\nVerification: Found {len(companies)} companies in database:")
        
        for company in companies:
            print(f"   • {company.ticker}: {company.company_name} (CIK: {company.cik})")
        
        return len(companies) == len(SEED_COMPANIES)
        
    finally:
        session.close()


if __name__ == "__main__":
    seed_companies()
    
    if verify_companies():
        print("\nAll companies successfully seeded and verified!")
    else:
        print("\nCompany seeding verification failed!")
        sys.exit(1)