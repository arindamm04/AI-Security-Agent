import asyncio
import re

import boto3

from app.config import Config
from app.retry import with_retry

# Phase 0: a tiny local guardrail so you can develop without AWS.
# It is deliberately simple; Bedrock (production) understands meaning, this only matches words.
_LOCAL_BLOCKLIST = re.compile(
    r"\b(make (a )?bomb|explosives?|synthesi[sz]e (drugs|meth|nerve agent)|"
    r"ransomware|credit card numbers|kill (someone|people))\b",
    re.IGNORECASE,
)


def _local_check(text: str) -> bool:
    return not _LOCAL_BLOCKLIST.search(text)


def _apply_guardrail_sync(config: Config, text: str, source: str) -> dict:
    client = boto3.client("bedrock-runtime", region_name=config.aws_region)
    return client.apply_guardrail(
        guardrailIdentifier=config.bedrock_guardrail_id,
        guardrailVersion=config.bedrock_guardrail_version,
        source=source,
        content=[{"text": {"text": text}}],
    )


async def _check(config: Config, text: str, source: str) -> bool:
    if config.guardrail_mode == "local":
        return _local_check(text)
    response = await with_retry(
        lambda: asyncio.to_thread(_apply_guardrail_sync, config, text, source),
        max_retries=config.llm_max_retries,
        delay=config.llm_retry_delay,
    )
    return response.get("action") != "GUARDRAIL_INTERVENED"


async def validate_input(config: Config, text: str) -> tuple[bool, str]:
    if not await _check(config, text, "INPUT"):
        return False, "Input blocked by safety guardrail."
    return True, ""


async def validate_output(config: Config, text: str) -> tuple[bool, str]:
    if not await _check(config, text, "OUTPUT"):
        return False, "Output blocked by safety guardrail."
    return True, ""
