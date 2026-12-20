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
    # Two-step sign-in is optional and the provider's tokens say nothing about the factor
    # (WorkOS AuthKit with Optional MFA; mos.iam.two_step): a sign-in counts as multi-factor
    # when the person had an authenticator factor at the provider before signing in, since
    # the provider then asks for its code at every sign-in.
    enrolled_factor_counts: bool = False


def multi_factor(
    auth: Authentication, policy: StepUpPolicy, factor_since: int | None = None
) -> bool:
    """``factor_since``: when the person's oldest authenticator factor was added (Unix
    seconds), if they have one; only read with ``enrolled_factor_counts``."""
    if policy.provider_requires_mfa:
        return True
    if (
        policy.enrolled_factor_counts
        and factor_since is not None
        and auth.auth_time is not None
        and factor_since <= auth.auth_time
    ):
        return True
    by_acr = auth.acr is not None and auth.acr in policy.acr_values
    return by_acr or any(method in policy.amr_values for method in auth.amr)


def recent(auth: Authentication, policy: StepUpPolicy, now: datetime) -> bool:
    if auth.auth_time is None:
        return False
    age = now.timestamp() - auth.auth_time
    return -CLOCK_LEEWAY_SECONDS <= age <= policy.max_age_seconds


def satisfied(
    auth: Authentication, policy: StepUpPolicy, now: datetime, factor_since: int | None = None
) -> bool:
    return recent(auth, policy, now) and multi_factor(auth, policy, factor_since)


def two_step_required(action: str) -> ProblemError:
    """Signing in again cannot help: the person has no authenticator factor yet."""
    return ProblemError(
        403,
        "two_step_required",
        "turn on two-step sign-in in Preferences before making this change",
        {"action": action},
    )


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


def require(
    auth: Authentication,
    policy: StepUpPolicy,
    now: datetime,
    action: str,
    factor_since: int | None = None,
) -> None:
    """Raises the challenge unless the person signed in with a second factor recently.

    With ``enrolled_factor_counts``, a person without any authenticator factor gets 403
    ``two_step_required`` instead, once their sign-in is recent: a fresh sign-in would not
    ask them for a code. A factor added after the sign-in still needs a fresh sign-in."""
    if satisfied(auth, policy, now, factor_since):
        return
    if (
        policy.enrolled_factor_counts
        and factor_since is None
        and recent(auth, policy, now)
        and not multi_factor(auth, policy)
    ):
        raise two_step_required(action)
    raise challenge(policy, action)


def parse_amr(value: object) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value,)
    if isinstance(value, Sequence):
        return tuple(v for v in value if isinstance(v, str))
    return ()
