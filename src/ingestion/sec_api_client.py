"""
SEC EDGAR API client for fetching filing metadata.

Provides production-grade interface to SEC's official APIs:
- Company Facts API for company metadata  
- Submissions API for filing lists
- Full-text search API for specific filings

Rate limiting and error handling included.
"""

import requests
import time
from datetime import datetime, date
from typing import Dict, List, Optional, Any
import logging
from dataclasses import dataclass
from enum import Enum


logger = logging.getLogger(__name__)


class FilingType(Enum):
    """Enumeration of supported filing types."""
    TEN_K = "10-K"
    TEN_Q = "10-Q"
    EIGHT_K = "8-K"


# SecApiConfig moved to unified config system (config.settings)


@dataclass
class FilingMetadata:
    """Structured filing metadata from SEC API."""
    accession_number: str
    filing_date: date
    report_date: date
    form_type: str
    primary_document: str
    size: Optional[int] = None
    
    def __post_init__(self):
        """Validate accession number format."""
        if not self.accession_number:
            raise ValueError("Accession number is required")
        
        # SEC accession format: NNNNNNNNNN-YY-NNNNNN
        parts = self.accession_number.split('-')
        if len(parts) != 3 or len(parts[0]) != 10:
            raise ValueError(f"Invalid accession number format: {self.accession_number}")


class SecApiClient:
    """Production SEC API client with proper error handling and rate limiting."""
    
    BASE_URL = "https://data.sec.gov"
    
    def __init__(self, config):
        self.config = config
        self.session = self._create_session()
        self.last_request_time = 0.0
        
        logger.info("SEC API client initialized with rate limit: %sms", 
                   int(config.rate_limit_delay * 1000))
    
    def _create_session(self) -> requests.Session:
        """Create configured requests session."""
        session = requests.Session()
        session.headers.update({
            'User-Agent': self.config.user_agent,
            'Accept-Encoding': 'gzip, deflate',
            'Host': 'data.sec.gov'
        })
        return session
    
    def _rate_limit(self):
        """Enforce rate limiting between requests."""
        current_time = time.time()
        time_since_last = current_time - self.last_request_time
        
        if time_since_last < self.config.rate_limit_delay:
            sleep_time = self.config.rate_limit_delay - time_since_last
            time.sleep(sleep_time)
        
        self.last_request_time = time.time()
    
    def _make_request(self, url: str, params: Optional[Dict] = None) -> Dict[str, Any]:
        """Make rate-limited request with retries."""
        self._rate_limit()
        
        for attempt in range(self.config.max_retries):
            try:
                response = self.session.get(
                    url, 
                    params=params,
                    timeout=self.config.timeout_seconds
                )
                
                if response.status_code == 200:
                    return response.json()
                elif response.status_code == 429:
                    # Rate limited - exponential backoff
                    backoff = self.config.retry_backoff_base ** attempt
                    logger.warning("Rate limited, backing off for %ss", backoff)
                    time.sleep(backoff)
                    continue
                else:
                    response.raise_for_status()
                    
            except requests.exceptions.RequestException as e:
                logger.warning("Request attempt %d failed: %s", attempt + 1, str(e))
                if attempt == self.config.max_retries - 1:
                    raise
                
                backoff = self.config.retry_backoff_base ** attempt
                time.sleep(backoff)
        
        raise RuntimeError(f"Failed to fetch {url} after {self.config.max_retries} attempts")
    
    def get_company_submissions(self, cik: str) -> Dict[str, Any]:
        """
        Get all submissions for a company.
        
        Args:
            cik: Company CIK (Central Index Key)
            
        Returns:
            Dict containing company info and recent filings
        """
        # Normalize CIK to 10 digits with leading zeros
        cik_normalized = cik.zfill(10)
        
        url = f"{self.BASE_URL}/submissions/CIK{cik_normalized}.json"
        logger.debug("Fetching submissions for CIK %s", cik_normalized)
        
        return self._make_request(url)
    
    def get_recent_filings(
        self, 
        cik: str, 
        filing_type: FilingType,
        limit: int = 10
    ) -> List[FilingMetadata]:
        """
        Get recent filings of specified type for a company.
        
        Args:
            cik: Company CIK
            filing_type: Type of filing (10-K, 10-Q, etc.)
            limit: Maximum number of filings to return
            
        Returns:
            List of FilingMetadata objects
        """
        try:
            submissions = self.get_company_submissions(cik)
            
            # Extract recent filings from submissions data
            recent_filings = submissions.get('filings', {}).get('recent', {})
            
            if not recent_filings:
                logger.warning("No recent filings found for CIK %s", cik)
                return []
            
            filings = []
            forms = recent_filings.get('form', [])
            accessions = recent_filings.get('accessionNumber', [])
            filing_dates = recent_filings.get('filingDate', [])
            report_dates = recent_filings.get('reportDate', [])
            primary_docs = recent_filings.get('primaryDocument', [])
            sizes = recent_filings.get('size', [])
            
            for i, form in enumerate(forms):
                if form == filing_type.value and len(filings) < limit:
                    try:
                        filing = FilingMetadata(
                            accession_number=accessions[i],
                            filing_date=datetime.strptime(filing_dates[i], '%Y-%m-%d').date(),
                            report_date=datetime.strptime(report_dates[i], '%Y-%m-%d').date(),
                            form_type=form,
                            primary_document=primary_docs[i] if i < len(primary_docs) else '',
                            size=sizes[i] if i < len(sizes) else None
                        )
                        filings.append(filing)
                    except (ValueError, IndexError) as e:
                        logger.warning("Skipping invalid filing data at index %d: %s", i, str(e))
                        continue
            
            logger.info("Found %d %s filings for CIK %s", len(filings), filing_type.value, cik)
            return filings
            
        except Exception as e:
            logger.error("Failed to fetch recent filings for CIK %s: %s", cik, str(e))
            raise
    
    def get_latest_10k(self, cik: str) -> Optional[FilingMetadata]:
        """
        Get the most recent 10-K filing for a company.
        
        Args:
            cik: Company CIK
            
        Returns:
            FilingMetadata for latest 10-K or None if not found
        """
        try:
            filings = self.get_recent_filings(cik, FilingType.TEN_K, limit=1)
            return filings[0] if filings else None
        except Exception as e:
            logger.error("Failed to get latest 10-K for CIK %s: %s", cik, str(e))
            return None
    
    def get_recent_10k_filings(self, cik: str, limit: int = 3) -> List[FilingMetadata]:
        """
        Get the most recent 10-K filings for a company.
        
        Args:
            cik: Company CIK
            limit: Number of recent 10-K filings to retrieve
            
        Returns:
            List of FilingMetadata for recent 10-Ks (sorted by filing date, newest first)
        """
        try:
            filings = self.get_recent_filings(cik, FilingType.TEN_K, limit=limit)
            # Sort by filing date (newest first) to ensure consistent ordering
            filings.sort(key=lambda f: f.filing_date, reverse=True)
            logger.info("Retrieved %d recent 10-K filings for CIK %s", len(filings), cik)
            return filings
        except Exception as e:
            logger.error("Failed to get recent 10-K filings for CIK %s: %s", cik, str(e))
            return []
    
    def get_company_facts(self, cik: str) -> Dict[str, Any]:
        """
        Get company facts (standardized financial data).
        
        Args:
            cik: Company CIK
            
        Returns:
            Dict containing structured financial facts
        """
        cik_normalized = cik.zfill(10)
        url = f"{self.BASE_URL}/api/xbrl/companyfacts/CIK{cik_normalized}.json"
        
        logger.debug("Fetching company facts for CIK %s", cik_normalized)
        return self._make_request(url)
    
    def close(self):
        """Close the HTTP session."""
        if hasattr(self, 'session'):
            self.session.close()
    
    def __enter__(self):
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()


def create_api_client(user_agent: str = None) -> SecApiClient:
    """
    Factory function to create SEC API client with standard configuration.
    
    Args:
        user_agent: User agent string (optional, will use settings if None)
        
    Returns:
        Configured SecApiClient instance
    """
    if user_agent is None:
        # Use unified settings
        from config import get_settings
        settings = get_settings()
        config = settings.get_sec_api_config()
    else:
        # Backward compatibility - create config object with same interface
        if not user_agent or '@' not in user_agent:
            raise ValueError("Valid user agent with email required for SEC API compliance")
        
        from types import SimpleNamespace
        config = SimpleNamespace(
            user_agent=user_agent,
            rate_limit_delay=0.1,  # 10 requests per second max
            timeout_seconds=30,
            max_retries=3
        )
    
    return SecApiClient(config)