#!/usr/bin/env python3
"""
Database setup script for Financial RAG project.

This script:
1. Creates the database if it doesn't exist
2. Creates the schema
3. Runs Alembic migrations
4. Seeds initial data if needed

Usage:
    python scripts/setup_database.py
"""

import os
import sys
import subprocess
from pathlib import Path
import psycopg2
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
from dotenv import load_dotenv

# Add src to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root / "src"))

# Load environment variables
load_dotenv()

def parse_database_url(database_url: str) -> dict:
    """Parse PostgreSQL URL into components."""
    # Format: postgresql://user:password@host:port/database
    if not database_url.startswith("postgresql://"):
        raise ValueError("DATABASE_URL must be a PostgreSQL URL")
    
    url_without_protocol = database_url[13:]  # Remove 'postgresql://'
    
    if "@" not in url_without_protocol:
        raise ValueError("Invalid DATABASE_URL format")
    
    auth_part, host_db_part = url_without_protocol.split("@", 1)
    
    if ":" in auth_part:
        username, password = auth_part.split(":", 1)
    else:
        username = auth_part
        password = ""
    
    if "/" not in host_db_part:
        raise ValueError("Invalid DATABASE_URL format - missing database name")
    
    host_port_part, database = host_db_part.split("/", 1)
    
    if ":" in host_port_part:
        host, port = host_port_part.split(":", 1)
        port = int(port)
    else:
        host = host_port_part
        port = 5432
    
    return {
        "host": host,
        "port": port,
        "username": username,
        "password": password,
        "database": database
    }

def create_database_if_not_exists():
    """Create the database if it doesn't exist."""
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise ValueError("DATABASE_URL environment variable is required")
    
    db_config = parse_database_url(database_url)
    
    # Connect to PostgreSQL server (not to our specific database)
    conn = psycopg2.connect(
        host=db_config["host"],
        port=db_config["port"],
        user=db_config["username"],
        password=db_config["password"],
        database="postgres"  # Default database
    )
    conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
    
    cursor = conn.cursor()
    
    # Check if database exists
    cursor.execute(
        "SELECT 1 FROM pg_database WHERE datname = %s",
        (db_config["database"],)
    )
    
    if not cursor.fetchone():
        print(f"Creating database '{db_config['database']}'...")
        cursor.execute(f'CREATE DATABASE "{db_config["database"]}"')
        print("Database created successfully")
    else:
        print(f"Database '{db_config['database']}' already exists")
    
    cursor.close()
    conn.close()

def create_schema():
    """Create the sec_filings schema."""
    database_url = os.getenv("DATABASE_URL")
    db_config = parse_database_url(database_url)
    
    conn = psycopg2.connect(
        host=db_config["host"],
        port=db_config["port"],
        user=db_config["username"],
        password=db_config["password"],
        database=db_config["database"]
    )
    
    cursor = conn.cursor()
    
    # Create schema if it doesn't exist
    cursor.execute("CREATE SCHEMA IF NOT EXISTS sec_filings")
    conn.commit()
    print("Schema 'sec_filings' created/verified")
    
    cursor.close()
    conn.close()

def run_alembic_migrations():
    """Run Alembic migrations."""
    print("Running Alembic migrations...")
    
    # Change to project root directory
    os.chdir(project_root)
    
    try:
        # Generate initial migration if none exist
        result = subprocess.run(
            ["alembic", "current"],
            capture_output=True,
            text=True
        )
        
        if "No revision" in result.stdout:
            print("No migrations found, creating initial migration...")
            subprocess.run(
                ["alembic", "revision", "--autogenerate", "-m", "Initial migration"],
                check=True
            )
        
        # Run migrations
        subprocess.run(["alembic", "upgrade", "head"], check=True)
        print("Migrations completed successfully")
        
    except subprocess.CalledProcessError as e:
        print(f"Error running migrations: {e}")
        sys.exit(1)

def create_data_directories():
    """Create necessary data directories."""
    data_dirs = [
        "data/raw_html",
        "data/parsed_markdown", 
        "data/logs"
    ]
    
    for dir_path in data_dirs:
        full_path = project_root / dir_path
        full_path.mkdir(parents=True, exist_ok=True)
        print(f"Created directory: {dir_path}")

def main():
    """Main setup function."""
    print("Setting up Financial RAG database...\n")
    
    try:
        # Check if .env file exists
        env_file = project_root / ".env"
        if not env_file.exists():
            print(".env file not found!")
            print("Please copy .env.example to .env and configure your settings:")
            print("   cp .env.example .env")
            print("   # Edit .env with your database credentials")
            sys.exit(1)
        
        # Setup steps
        create_database_if_not_exists()
        create_schema()
        run_alembic_migrations()
        create_data_directories()
        
        print("\nDatabase setup completed successfully!")
        print("\nNext steps:")
        print("   1. Review your database connection in .env")
        print("   2. Run: python src/ingestion/sync_companies.py")
        print("   3. Start building your SEC ingestion pipeline")
        
    except Exception as e:
        print(f"\nSetup failed: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()