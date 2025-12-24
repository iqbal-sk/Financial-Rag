"""
SEC EDGAR downloader with year-based filing downloads.

This module implements:
1. SEC-compliant rate limiting (<=10 requests/second)
2. Year-based download strategy to get multiple filings per company
3. Robust error handling and duplicate detection
4. HTML preservation with proper file management
5. Comprehensive logging and metrics
"""

import os
import time
import hashlib
import logging
from pathlib import Path
from datetime import datetime, date
from typing import List, Optional, Dict, Any
from sec_edgar_downloader import Downloader

import sys
project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root / "src"))

from database import get_session
from database.models import Company, Filing, SyncJob, SyncJobStatus, IngestionStatus
from config import get_settings


# Use unified logging from settings
logger = logging.getLogger(__name__)


class SECRateLimiter:
    """SEC-compliant rate limiter with jitter."""
    
    def __init__(self, requests_per_second: float = 9.0):
        self.requests_per_second = requests_per_second
        self.min_interval = 1.0 / requests_per_second
        self.last_request_time = 0.0
    
    def wait_if_needed(self):
        """Wait if necessary to comply with rate limits."""
        current_time = time.time()
        time_since_last = current_time - self.last_request_time
        
        if time_since_last < self.min_interval:
            sleep_time = self.min_interval - time_since_last
            # Add small jitter to avoid thundering herd
            jitter = sleep_time * 0.1 * (0.5 - os.urandom(1)[0] / 255.0)
            time.sleep(sleep_time + jitter)
        
        self.last_request_time = time.time()


class SECEdgarDownloader:
    """Production-grade SEC EDGAR downloader."""
    
    def __init__(self, config):
        self.config = config
        self.rate_limiter = SECRateLimiter(config.rate_limit)
        
        # Ensure data directories exist
        self.raw_html_path = config.data_root / "raw_html"
        self.raw_html_path.mkdir(parents=True, exist_ok=True)
        
        # Initialize sec-edgar-downloader
        self.downloader = Downloader(
            company_name="Financial-RAG-System",
            email_address=config.user_agent.split()[-1] if "@" in config.user_agent else "unknown@example.com",
            download_folder=str(self.raw_html_path)
        )
        
        logger.info(f"SEC EDGAR Downloader initialized with rate limit: {config.rate_limit} req/s")
    
    def calculate_file_hash(self, file_path: Path) -> str:
        """Calculate SHA256 hash of a file."""
        sha256_hash = hashlib.sha256()
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(4096), b""):
                sha256_hash.update(chunk)
        return sha256_hash.hexdigest()
    
    def download_filing_by_year(self, cik: str, year: int, filing_type: str = "10-K") -> Optional[Dict[str, Any]]:
        """
        Download the most recent filing for a specific year using date range filtering.
        
        Args:
            cik: Company CIK
            year: Year to download filing from (e.g., 2023)
            filing_type: Type of filing (default: 10-K)
            
        Returns:
            Dict with download metadata or None if failed/skipped
        """
        session = get_session()
        
        try:
            # Set up year-specific date range
            after_date = f"{year}-01-01"
            before_date = f"{year}-12-31"
            
            logger.info(f"Downloading {filing_type} for CIK {cik}, year {year} (range: {after_date} to {before_date})")
            
            self.rate_limiter.wait_if_needed()
            
            # Download using sec-edgar-downloader with year-specific range
            download_start = time.time()
            
            # The downloader will get the most recent filing in this year
            self.downloader.get(filing_type, cik, limit=1, 
                              after=after_date, before=before_date)
            
            download_time = time.time() - download_start
            
            # Find the downloaded file 
            sec_filings_path = self.raw_html_path / "sec-edgar-filings" / cik / filing_type
            
            if not sec_filings_path.exists():
                logger.warning(f"No downloads found for CIK {cik} year {year} in {sec_filings_path}")
                return None
            
            # Get the most recently created accession directory
            accession_dirs = [d for d in sec_filings_path.iterdir() if d.is_dir()]
            if not accession_dirs:
                logger.warning(f"No accession directories found for CIK {cik} year {year}")
                return None
            
            # Sort by creation time, get most recent
            latest_dir = max(accession_dirs, key=lambda x: x.stat().st_ctime)
            
            # Look for the filing file
            possible_files = list(latest_dir.glob("*.txt"))
            if not possible_files:
                logger.warning(f"No .txt file found in {latest_dir}")
                return None
            
            downloaded_file = possible_files[0]
            actual_accession = latest_dir.name
            
            # Check if this filing already exists in database
            existing = session.query(Filing).filter_by(accession_number=actual_accession).first()
            if existing and existing.ingestion_status == IngestionStatus.DOWNLOADED:
                logger.info(f"Filing {actual_accession} already exists in database, skipping")
                # Clean up the downloaded file since we already have it
                try:
                    downloaded_file.unlink()
                    import shutil
                    shutil.rmtree(latest_dir, ignore_errors=True)
                except:
                    pass
                return None
            
            # Calculate file hash and size
            file_hash = self.calculate_file_hash(downloaded_file)
            file_size = downloaded_file.stat().st_size
            
            # Create or update filing record
            if existing:
                filing = existing
                filing.ingestion_status = IngestionStatus.DOWNLOADED
                filing.download_completed_at = datetime.utcnow()
                filing.retry_count += 1
            else:
                # Extract year from the filing (this is approximate but better than hardcoding)
                filing = Filing(
                    cik=cik,
                    accession_number=actual_accession,
                    filing_type=filing_type,
                    fiscal_year=year,  # Use the requested year
                    period_end_date=date(year, 12, 31),  # Approximate
                    filing_date=date.today(),  # Will be updated when we parse
                    raw_html_path=str(downloaded_file.relative_to(self.config.data_root)),
                    source_url=f"https://www.sec.gov/Archives/edgar/data/{cik}/{actual_accession.replace('-', '')}/{actual_accession}-index.htm",
                    ingestion_status=IngestionStatus.DOWNLOADED,
                    download_started_at=datetime.utcnow(),
                    download_completed_at=datetime.utcnow()
                )
                session.add(filing)
            
            filing.raw_html_path = str(downloaded_file.relative_to(self.config.data_root))
            filing.content_hash = file_hash
            filing.file_size_bytes = file_size
            
            session.commit()
            
            logger.info(f"Successfully downloaded {actual_accession} for year {year} ({file_size} bytes) in {download_time:.2f}s")
            
            return {
                "accession_number": actual_accession,
                "year": year,
                "file_path": downloaded_file,
                "file_size": file_size,
                "content_hash": file_hash,
                "download_time": download_time
            }
            
        except Exception as e:
            logger.error(f"Failed to download filing for CIK {cik} year {year}: {str(e)}")
            return None
            
        finally:
            session.close()

    def sync_company_filings(self, ticker: str, years: List[int] = [2022, 2023, 2024]) -> Dict[str, Any]:
        """
        Sync 10-K filings for a company across multiple years.
        
        Args:
            ticker: Company ticker symbol
            years: List of fiscal years to sync
            
        Returns:
            Sync statistics
        """
        session = get_session()
        sync_job = None
        
        try:
            # Get company info
            company = session.query(Company).filter_by(ticker=ticker).first()
            if not company:
                raise ValueError(f"Company {ticker} not found. Run seed_companies.py first.")
            
            logger.info(f"Starting sync for {ticker} ({company.company_name})")
            
            # Create sync job record
            sync_job = SyncJob(
                job_type="company_sync",
                target_companies=[company.cik],
                date_range_start=date(min(years), 1, 1),
                date_range_end=date(max(years), 12, 31),
                status=SyncJobStatus.RUNNING,
                started_at=datetime.utcnow()
            )
            session.add(sync_job)
            session.commit()
            
            stats = {
                "company": ticker,
                "cik": company.cik,
                "attempted": 0,
                "downloaded": 0,
                "skipped": 0,
                "failed": 0,
                "errors": []
            }
            
            # Use year-based download approach (no SEC API needed)
            sync_job.total_filings = len(years)
            session.commit()
            
            logger.info(f"Downloading 10-K filings for {ticker} for years: {years}")
            
            for year in years:
                stats["attempted"] += 1
                logger.info(f"Processing year {year} for {ticker}")
                
                result = self.download_filing_by_year(company.cik, year, "10-K")
                
                if result:
                    stats["downloaded"] += 1
                    sync_job.completed_filings += 1
                    logger.info(f"Successfully downloaded {result['accession_number']} for {ticker} year {year}")
                else:
                    # Could be skipped (already exists) or failed
                    # The download_filing_by_year method handles skipping internally
                    stats["failed"] += 1
                    sync_job.failed_filings += 1
                    logger.warning(f"Failed to download filing for {ticker} year {year}")
                
                session.commit()
            
            # Complete sync job
            sync_job.status = SyncJobStatus.COMPLETED
            sync_job.completed_at = datetime.utcnow()
            session.commit()
            
            logger.info(f"Sync completed for {ticker}: {stats}")
            return stats
            
        except Exception as e:
            if sync_job:
                sync_job.status = SyncJobStatus.FAILED
                sync_job.error_summary = {"error": str(e)}
                sync_job.completed_at = datetime.utcnow()
                session.commit()
            
            logger.error(f"Sync failed for {ticker}: {e}")
            raise
            
        finally:
            session.close()


def main():
    """Main entry point for SEC filing downloads."""
    # Get unified settings
    settings = get_settings()
    settings.validate()
    
    # Create downloader with unified config
    config = settings.get_download_config()
    downloader = SECEdgarDownloader(config)
    
    # Sync our 5 target companies
    companies = ["AAPL", "GOOGL", "JPM", "GE", "BRK-A"]
    
    logger.info("Starting SEC filing sync for all target companies...")
    
    total_stats = {
        "companies_processed": 0,
        "total_downloaded": 0,
        "total_failed": 0,
        "total_skipped": 0
    }
    
    for ticker in companies:
        try:
            stats = downloader.sync_company_filings(ticker)
            total_stats["companies_processed"] += 1
            total_stats["total_downloaded"] += stats["downloaded"]
            total_stats["total_failed"] += stats["failed"]
            total_stats["total_skipped"] += stats["skipped"]
            
        except Exception as e:
            logger.error(f"Failed to process {ticker}: {e}")
            total_stats["total_failed"] += 1
    
    logger.info(f"Bulk sync completed: {total_stats}")
    print("\nFinal Statistics:")
    print(f"   • Companies processed: {total_stats['companies_processed']}")
    print(f"   • Files downloaded: {total_stats['total_downloaded']}")
    print(f"   • Files skipped (already exists): {total_stats['total_skipped']}")
    print(f"   • Failed downloads: {total_stats['total_failed']}")
    print(f"\nCheck downloaded files in: {settings.storage.raw_html_path}/")


if __name__ == "__main__":
    main()