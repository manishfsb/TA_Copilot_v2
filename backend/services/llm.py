import logging

logger = logging.getLogger(__name__)


def response_text(response) -> str:
    """Join the text blocks of a Messages API response.

    Haiku 5.5 and Sonnet 5.5 think by default, so a response can start with
    thinking blocks; content[0] is not always the answer. Returns "" when the
    model declined (stop_reason "refusal") or wrote no text, which the callers'
    JSON parsing treats as a failed call (flagged for manual review).
    """
    if response.stop_reason == "refusal":
        details = getattr(response, "stop_details", None)
        logger.warning("Claude declined the request: %s", details)
        return ""
    if response.stop_reason == "max_tokens":
        logger.warning("Claude response hit max_tokens; output may be truncated")
    return "".join(b.text for b in response.content if b.type == "text")
