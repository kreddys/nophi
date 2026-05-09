import argparse
import logging
from sqlalchemy import create_engine, text, MetaData, Table, Column, Integer, String, Date, Numeric, DateTime, ForeignKey, Text
from sqlalchemy.sql import func
from urllib.parse import urlparse

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def create_database_if_not_exists(uri: str) -> str:
    parsed = urlparse(uri)
    db_name = parsed.path.lstrip('/')
    
    if parsed.scheme.startswith('postgresql'):
        base_uri = uri.replace(f"/{db_name}", "/postgres")
        db_exists_query = f"SELECT 1 FROM pg_database WHERE datname='{db_name}'"
    elif parsed.scheme.startswith('mysql'):
        base_uri = uri.replace(f"/{db_name}", "/")
        db_exists_query = f"SELECT SCHEMA_NAME FROM INFORMATION_SCHEMA.SCHEMATA WHERE SCHEMA_NAME = '{db_name}'"
    elif parsed.scheme.startswith('mssql'):
        base_uri = uri.replace(f"/{db_name}", "/master")
        db_exists_query = f"SELECT name FROM sys.databases WHERE name = '{db_name}'"
    else:
        logger.warning(f"Unsupported scheme {parsed.scheme} for automatic db creation.")
        return uri
        
    engine = create_engine(base_uri, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as conn:
            exists = conn.execute(text(db_exists_query)).scalar()
            if not exists:
                logger.info(f"Database {db_name} does not exist. Creating...")
                conn.execute(text(f"CREATE DATABASE {db_name}"))
            else:
                logger.info(f"Database {db_name} already exists.")
    except Exception as e:
        logger.error(f"Error creating database: {e}")
    finally:
        engine.dispose()
        
    return uri

def seed_database(uri: str):
    logger.info(f"Seeding database at {uri}")
    engine = create_engine(uri)
    metadata = MetaData()

    patients = Table(
        'patients', metadata,
        Column('id', Integer, primary_key=True, autoincrement=True),
        Column('first_name', String(100)),
        Column('last_name', String(100)),
        Column('ssn', String(20)),
        Column('dob', Date),
        Column('email', String(255)),
        Column('phone', String(30)),
        Column('address', String(255)),
        Column('city', String(100)),
        Column('state', String(2)),
        Column('zip', String(10)),
        Column('member_id', String(30)),
        Column('created_at', DateTime, server_default=func.now())
    )

    claims = Table(
        'claims', metadata,
        Column('id', Integer, primary_key=True, autoincrement=True),
        Column('patient_id', Integer, ForeignKey('patients.id')),
        Column('claim_id', String(30)),
        Column('npi', String(20)),
        Column('amount', Numeric(10, 2)),
        Column('status', String(20)),
        Column('service_date', Date),
        Column('notes', Text)
    )

    free_text_notes = Table(
        'free_text_notes', metadata,
        Column('id', Integer, primary_key=True, autoincrement=True),
        Column('patient_id', Integer, ForeignKey('patients.id')),
        Column('note', Text)
    )

    # Drop tables if they exist, then create
    logger.info("Recreating tables...")
    metadata.drop_all(engine)
    metadata.create_all(engine)

    # Seed Data
    logger.info("Inserting patients...")
    patient_data = [
        {'first_name': 'Alice', 'last_name': 'Johnson', 'ssn': '123-45-6789', 'dob': '1985-03-12', 'email': 'alice.johnson@example.com', 'phone': '(555) 867-5309', 'address': '123 Maple St', 'city': 'Springfield', 'state': 'IL', 'zip': '62701', 'member_id': 'MEM-100001'},
        {'first_name': 'Bob', 'last_name': 'Martinez', 'ssn': '234-56-7890', 'dob': '1972-07-04', 'email': 'bob.martinez@example.com', 'phone': '555.234.5678', 'address': '456 Oak Ave', 'city': 'Shelbyville', 'state': 'IL', 'zip': '62565', 'member_id': 'MEM-100002'},
        {'first_name': 'Carol', 'last_name': 'Lee', 'ssn': '345-67-8901', 'dob': '1990-11-22', 'email': 'carol.lee@example.com', 'phone': '(312) 555-0192', 'address': '789 Pine Rd', 'city': 'Chicago', 'state': 'IL', 'zip': '60601', 'member_id': 'MEM-100003'},
        {'first_name': 'David', 'last_name': 'Kim', 'ssn': '456-78-9012', 'dob': '1965-01-30', 'email': 'david.kim@example.com', 'phone': '+1-800-555-1234', 'address': '101 Elm St', 'city': 'Peoria', 'state': 'IL', 'zip': '61602', 'member_id': 'MEM-100004'},
        {'first_name': 'Eve', 'last_name': 'Nguyen', 'ssn': '567-89-0123', 'dob': '2000-08-15', 'email': 'eve.nguyen@example.com', 'phone': '773-555-9876', 'address': '202 Birch Blvd', 'city': 'Rockford', 'state': 'IL', 'zip': '61101', 'member_id': 'MEM-100005'}
    ]

    claims_data = [
        {'patient_id': 1, 'claim_id': 'CLM-2024-001', 'npi': '1234567890', 'amount': 250.00, 'status': 'APPROVED', 'service_date': '2024-01-15', 'notes': 'Routine checkup'},
        {'patient_id': 2, 'claim_id': 'CLM-2024-002', 'npi': '0987654321', 'amount': 1200.50, 'status': 'PENDING', 'service_date': '2024-02-20', 'notes': 'MRI scan - lower back'},
        {'patient_id': 3, 'claim_id': 'CLM-2024-003', 'npi': '1122334455', 'amount': 75.00, 'status': 'APPROVED', 'service_date': '2024-03-05', 'notes': 'Lab work'},
        {'patient_id': 4, 'claim_id': 'CLM-2024-004', 'npi': '5544332211', 'amount': 3400.00, 'status': 'DENIED', 'service_date': '2024-04-10', 'notes': 'Surgery - knee'},
        {'patient_id': 5, 'claim_id': 'CLM-2024-005', 'npi': '9988776655', 'amount': 150.00, 'status': 'APPROVED', 'service_date': '2024-05-18', 'notes': 'Annual physical'}
    ]

    notes_data = [
        {'patient_id': 1, 'note': 'Patient Alice called on 03/12/1985. Her SSN is 123-45-6789. Contact: alice.johnson@example.com'},
        {'patient_id': 2, 'note': 'Follow up with bob.martinez@example.com or call 555.234.5678. DOB: 07/04/1972.'},
        {'patient_id': 3, 'note': 'Billing note: card ending 4111 1111 1111 1111 on file. Member since 11/22/1990.'},
        {'patient_id': 4, 'note': 'Patient social: 456-78-9012. Claim submitted under NPI 5544332211.'},
        {'patient_id': 5, 'note': 'Emergency contact reachable at +1-800-555-1234. Secondary email: eve.nguyen@example.com'}
    ]

    with engine.begin() as conn:
        conn.execute(patients.insert(), patient_data)
        conn.execute(claims.insert(), claims_data)
        conn.execute(free_text_notes.insert(), notes_data)
        
    logger.info(f"Database {uri} seeded successfully!")

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--uri', required=True, help="Database URI to seed")
    args = parser.parse_args()
    create_database_if_not_exists(args.uri)
    seed_database(args.uri)
