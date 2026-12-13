"""Usage limits for guests (no account), per client IP.

Guests may search without signing in, but every search and transcription
costs model calls, so each IP gets a fixed allowance per hour. Signed-in
users are not limited here.
"""

from fastapi import Depends, HTTPException, Request, status

from auth.dependencies import get_optional_user
from auth.rate_limit import FailedAttemptLimiter


def guest_quota(name, max_requests, window_seconds, message):
    limiter = FailedAttemptLimiter(max_failures=max_requests, window_seconds=window_seconds)

    def dependency(request: Request, user: dict | None = Depends(get_optional_user)):
        if user is not None:
            return
        key = f"{name}:{request.client.host if request.client else 'unknown'}"
        wait = limiter.retry_after(key)
        if wait:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=message,
                headers={"Retry-After": str(wait)},
            )
        limiter.record_failure(key)  # counts each guest request

    dependency.limiter = limiter
    return dependency


guest_search_quota = guest_quota(
    "search", 20, 60 * 60,
    "You've reached the search limit for guests. Sign in or create a free account to keep researching.",
)
guest_voice_quota = guest_quota(
    "voice", 30, 60 * 60,
    "You've reached the voice input limit for guests. Sign in to keep using voice input.",
)
