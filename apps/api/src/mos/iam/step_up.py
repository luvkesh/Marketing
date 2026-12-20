"""MFA step-up for sensitive changes (backlog 1.2.8, SECURITY_AND_GOVERNANCE.md §2).

Provider-neutral (OD-06 is still open): the API reads how and when the person last signed in
from the access token, as RFC 9068 §2.2.1 describes (``auth_time``, ``acr``, and ``amr``
where the provider adds it). A sensitive change needs a sign-in within the last few minutes
that used a second factor. When the token does not show one, the API answers with the
RFC 9470 challenge (401, ``WWW-Authenticate: Bearer error="insufficient_user_authentication"``
with ``max_age`` and, if configured, ``acr_values``) and the web app signs the person in again
with those parameters.

Which ``acr`` or ``amr`` values count as multi-factor depends on the provider, so both lists
are configuration (``MOS_STEP_UP_ACR_VALUES``, ``MOS_STEP_UP_AMR_VALUES``).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from mos.core.errors import ProblemError

CHALLENGE_ERROR = "insufficient_user_authentication"
# A sign-in dated this far in the future still counts (clock differences between servers).
CLOCK_LEEWAY_SECONDS = 30


@dataclass(frozen=True)
class Authentication:
    """How and when the person last signed in, from the access token."""

    auth_time: int | None = None
    acr: str | None = None
    amr: tuple[str, ...] = ()


# A token that says nothing about the sign-in: never enough for a sensitive change.
UNKNOWN = Authentication()


@dataclass(frozen=True)
class StepUpPolicy:
    max_age_seconds: int = 300
    # A sign-in counts as multi-factor when its acr is one of these, or its amr has one of
    # these methods. Empty lists match nothing.
    acr_values: tuple[str, ...] = ()
    amr_values: tuple[str, ...] = ("mfa",)
    # The provider refuses every sign-in without a second factor (WorkOS AuthKit with
    # environment-wide Required MFA), and its tokens say nothing about the factor: a
    # recent sign-in then counts as multi-factor.
    provider_requires_mfa: bool = False


def multi_factor(auth: Authentication, policy: StepUpPolicy) -> bool:
    if policy.provider_requires_mfa:
        return True
    by_acr = auth.acr is not None and auth.acr in policy.acr_values
    return by_acr or any(method in policy.amr_values for method in auth.amr)


def recent(auth: Authentication, policy: StepUpPolicy, now: datetime) -> bool:
    if auth.auth_time is None:
        return False
    age = now.timestamp() - auth.auth_time
    return -CLOCK_LEEWAY_SECONDS <= age <= policy.max_age_seconds


def satisfied(auth: Authentication, policy: StepUpPolicy, now: datetime) -> bool:
    return recent(auth, policy, now) and multi_factor(auth, policy)


def challenge(policy: StepUpPolicy, action: str) -> ProblemError:
    """RFC 9470 §3: the problem carries the same requirements as the header, for clients
    that read the body."""
    params = [f'error="{CHALLENGE_ERROR}"']
    params.append('error_description="A recent sign-in with a second factor is required"')
    if policy.acr_values:
        params.append(f'acr_values="{" ".join(policy.acr_values)}"')
    params.append(f'max_age="{policy.max_age_seconds}"')
    return ProblemError(
        401,
        CHALLENGE_ERROR,
        "confirm it's you: sign in again with your second factor",
        {
            "action": action,
            "max_age": policy.max_age_seconds,
            "acr_values": list(policy.acr_values),
        },
        headers={"WWW-Authenticate": "Bearer " + ", ".join(params)},
    )


def require(auth: Authentication, policy: StepUpPolicy, now: datetime, action: str) -> None:
    """Raises the challenge unless the person signed in with a second factor recently."""
    if not satisfied(auth, policy, now):
        raise challenge(policy, action)


def parse_amr(value: object) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value,)
    if isinstance(value, Sequence):
        return tuple(v for v in value if isinstance(v, str))
    return ()
