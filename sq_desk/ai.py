"""Optional model calls. Every caller must handle None (no key, --no-ai, API error, refusal)."""
import json
import os

FIT_SCHEMA = {
    "type": "object",
    "properties": {
        "fit_score": {"type": "integer"},
        "reasons": {"type": "string"},
        "flags": {"type": "array", "items": {"type": "string", "enum": [
            "gov", "fedramp", "has_security_team", "too_small", "low_confidence"]}},
        "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
    },
    "required": ["fit_score", "reasons", "flags", "confidence"],
    "additionalProperties": False,
}

OPENER_SCHEMA = {
    "type": "object",
    "properties": {"opening_line": {"type": "string"}, "post_topic": {"type": "string"}},
    "required": ["opening_line", "post_topic"],
    "additionalProperties": False,
}


def get_client(no_ai: bool):
    """Return (client, reason). client is None when AI is off or unavailable."""
    if no_ai:
        return None, "--no-ai"
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return None, "ANTHROPIC_API_KEY not set; running as --no-ai"
    import anthropic
    return anthropic.Anthropic(), ""


def ask_json(client, model: str, system: str, prompt: str, schema: dict) -> dict | None:
    import anthropic
    try:
        resp = client.messages.create(
            model=model, max_tokens=2000, system=system,
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
        )
    except anthropic.APIError:
        return None
    if resp.stop_reason != "end_turn":  # refusal or truncated
        return None
    text = next((b.text for b in resp.content if b.type == "text"), "")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None
