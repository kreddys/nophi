#! /usr/bin/env bash
set -e
set -x

python app/tests_pre_start.py

# Seed target databases
python scripts/seed_dummy_db.py --uri "mysql+pymysql://root:nophi_test@mysql:3306/intake_db"
python scripts/seed_dummy_db.py --uri "mssql+pymssql://sa:Nophi_test_123!@sqlserver:1433/intake_db"
python scripts/seed_dummy_db.py --uri "postgresql+psycopg://postgres:VwOGtqaanB48QQ5z1N_xgfT9GTqvsKq9mTiNn5q17L0@db:5432/intake_db"
python scripts/seed_dummy_db.py --uri "oracle+oracledb://nophi:nophi_test@oracle:1521/?service_name=FREEPDB1"
bash scripts/test.sh "$@"
