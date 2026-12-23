from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_pascal


class PolicyLookup(BaseModel):
    policy_number: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")


class Policy(BaseModel):
    # SOAP uses PascalCase. Keep the rest of the application in snake_case.
    model_config = ConfigDict(alias_generator=to_pascal, populate_by_name=True)

    policy_number: str
    plan: str
    member_name: str
    age: int = Field(ge=0)
    gender: str
    date_of_birth: date
    sum_insured: Decimal = Field(ge=0)
    first_policy_start_date: date
