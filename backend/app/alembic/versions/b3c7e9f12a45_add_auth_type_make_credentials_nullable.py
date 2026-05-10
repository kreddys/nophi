"""Add auth_type to targetdatabase and make username/password nullable

Revision ID: b3c7e9f12a45
Revises: 99b551a57ba1
Create Date: 2026-05-09 12:00:00.000000

"""
from alembic import op
import sqlalchemy as sa
import sqlmodel.sql.sqltypes


revision = 'b3c7e9f12a45'
down_revision = '99b551a57ba1'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        'targetdatabase',
        sa.Column(
            'auth_type',
            sqlmodel.sql.sqltypes.AutoString(length=50),
            nullable=False,
            server_default='stored',
        ),
    )
    op.alter_column(
        'targetdatabase', 'username',
        existing_type=sqlmodel.sql.sqltypes.AutoString(length=255),
        nullable=True,
    )
    op.alter_column(
        'targetdatabase', 'password',
        existing_type=sqlmodel.sql.sqltypes.AutoString(),
        nullable=True,
    )


def downgrade():
    op.alter_column(
        'targetdatabase', 'password',
        existing_type=sqlmodel.sql.sqltypes.AutoString(),
        nullable=False,
    )
    op.alter_column(
        'targetdatabase', 'username',
        existing_type=sqlmodel.sql.sqltypes.AutoString(length=255),
        nullable=False,
    )
    op.drop_column('targetdatabase', 'auth_type')
