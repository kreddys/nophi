import uuid

from sqlmodel import Session

from app.models import RedactionRule, RedactionRuleCreate
from tests.utils.utils import random_lower_string


def create_random_rule(session: Session, database_id: uuid.UUID) -> RedactionRule:
    rule_in = RedactionRuleCreate(
        database_id=database_id,
        table_name=random_lower_string(),
        column_name=random_lower_string(),
        phi_type="EMAIL",
        is_active=True,
    )
    
    rule_obj = RedactionRule.model_validate(rule_in)
    session.add(rule_obj)
    session.commit()
    session.refresh(rule_obj)
    return rule_obj
