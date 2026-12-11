from datetime import timezone
from typing import Annotated

from pydantic import AfterValidator, AwareDatetime, Field

# Ids are PostgreSQL INTEGER columns: anything outside this range can never exist.
MAX_ID = 2_147_483_647
MAX_SKIP = 1_000_000

DbId = Annotated[int, Field(ge=1, le=MAX_ID)]


def _to_utc(value):
    # e.g. "9999-12-31T23:59:59-23:59" is a valid AwareDatetime but has no UTC form.
    try:
        return value.astimezone(timezone.utc)
    except OverflowError:
        raise ValueError("datetime is out of range once converted to UTC") from None


# Timezone required; normalized to UTC here, so an out-of-range value is a 422, not a 500.
UtcDatetime = Annotated[AwareDatetime, AfterValidator(_to_utc)]
