"""Optional Gemini-based LLM-as-a-Judge evaluator with strict JSON schema & verification guards."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional

from nl2sql_eval.dataset.golden_dataset import GoldenQuestion
from nl2sql_eval.db.schema import get_schema_ddl_summary

VALID_VERDICTS = {"CORRECT", "PARTIALLY_CORRECT", "INCORRECT"}


@dataclass
class LLMJudgeResult:
    """Structured output from Gemini-based semantic evaluation."""

    status: str  # "VERIFIED" | "UNCERTAIN" | "UNAVAILABLE"
    model: str
    temperature: float
    score: Optional[float]  # 0-100 or None when unavailable
    verdict: Optional[str]  # CORRECT | PARTIALLY_CORRECT | INCORRECT | None
    missing_requirements: List[str] = field(default_factory=list)
    incorrect_requirements: List[str] = field(default_factory=list)
    reasoning: List[str] = field(default_factory=list)
    suggestions: List[str] = field(default_factory=list)
    evidence_verified: bool = False
    same_model_bias_warning: bool = False
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def build_judge_prompt(
    question: GoldenQuestion,
    generated_sql: str,
    generated_result: Dict[str, Any],
    reference_result: Dict[str, Any],
) -> str:
    """Construct the structured evaluation prompt containing all required context."""
    schema_summary = get_schema_ddl_summary()
    payload = {
        "natural_language_question": question.natural_language_question,
        "database_schema": schema_summary,
        "expected_intent": question.expected_intent,
        "reference_sql": question.reference_sql,
        "generated_sql": generated_sql,
        "reference_results": {
            "columns": reference_result.get("columns", []),
            "rows": reference_result.get("rows", [])[:25],
            "row_count": reference_result.get("row_count", 0),
        },
        "actual_generated_results": {
            "columns": generated_result.get("columns", []),
            "rows": generated_result.get("rows", [])[:25],
            "row_count": generated_result.get("row_count", 0),
            "error": generated_result.get("error"),
        },
    }
    return (
        "You are an impartial senior SQL evaluator. Assess semantic correctness, "
        "completeness, business logic, and natural-language intent alignment.\n"
        "Rules:\n"
        "1. Base every claim strictly on concrete evidence from the SQL clauses and executed result rows.\n"
        "2. Do not assume equivalence if row counts, filters, NULL handling, joins, or sorting differ.\n"
        "3. Return ONLY valid JSON with exact keys:\n"
        '{"score": <0-100 integer>, "verdict": "CORRECT | PARTIALLY_CORRECT | INCORRECT", '
        '"missing_requirements": [<strings with evidence>], '
        '"incorrect_requirements": [<strings with evidence>], '
        '"reasoning": [<strings citing specific SQL/result evidence>], '
        '"suggestions": [<actionable SQL fixes>], '
        '"uncertain": <boolean>}\n\n'
        f"Evaluation Context:\n{json.dumps(payload, indent=2)}"
    )


def _call_gemini_rest(
    prompt: str,
    api_key: str,
    model: str = "gemini-2.5-flash",
    temperature: float = 0.0,
    timeout: float = 20.0,
) -> str:
    """Call Gemini REST generateContent endpoint using Python stdlib."""
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={api_key}"
    )
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": temperature,
            "responseMimeType": "application/json",
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    candidates = data.get("candidates") or []
    if not candidates:
        raise RuntimeError(f"No candidates returned by Gemini: {data}")
    parts = candidates[0].get("content", {}).get("parts", [])
    text = "".join(p.get("text", "") for p in parts).strip()
    if not text:
        raise RuntimeError("Empty text response from Gemini judge.")
    return text


def _call_deepseek_rest(
    prompt: str,
    api_key: str,
    model: str = "deepseek-chat",
    temperature: float = 0.0,
    base_url: str = "https://api.deepseek.com",
    timeout: float = 25.0,
) -> str:
    """Call DeepSeek OpenAI-compatible chat completions endpoint using Python stdlib."""
    url = f"{base_url.rstrip('/')}/chat/completions"
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": "You are an impartial senior SQL evaluator. Respond strictly in JSON."},
            {"role": "user", "content": prompt},
        ],
        "temperature": temperature,
        "response_format": {"type": "json_object"},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError(f"No choices returned by DeepSeek: {data}")
    text = (choices[0].get("message") or {}).get("content", "").strip()
    if not text:
        raise RuntimeError("Empty text response from DeepSeek judge.")
    return text


def validate_judge_payload(
    raw_json_text: str,
    judge_model: str,
    temperature: float,
    generator_model: str | None = None,
) -> LLMJudgeResult:
    """Parse, validate schema & evidence requirements, and detect uncertain/same-model cases."""
    same_model = bool(
        generator_model and judge_model.strip().lower() == generator_model.strip().lower()
    )
    cleaned = raw_json_text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.startswith("json"):
            cleaned = cleaned[4:].strip()

    parsed = json.loads(cleaned)
    score = float(parsed["score"])
    score = max(0.0, min(100.0, score))
    verdict = str(parsed["verdict"]).strip().upper()
    if verdict not in VALID_VERDICTS:
        raise ValueError(f"Invalid judge verdict '{verdict}'.")

    missing = [str(x) for x in parsed.get("missing_requirements", [])]
    incorrect = [str(x) for x in parsed.get("incorrect_requirements", [])]
    reasoning = [str(x) for x in parsed.get("reasoning", [])]
    suggestions = [str(x) for x in parsed.get("suggestions", [])]
    uncertain_flag = bool(parsed.get("uncertain", False))

    evidence_verified = len(reasoning) > 0 and all(len(r.strip()) >= 8 for r in reasoning)
    if same_model or uncertain_flag or not evidence_verified:
        status = "UNCERTAIN"
    else:
        status = "VERIFIED"

    return LLMJudgeResult(
        status=status,
        model=judge_model,
        temperature=temperature,
        score=round(score, 2),
        verdict=verdict,
        missing_requirements=missing,
        incorrect_requirements=incorrect,
        reasoning=reasoning,
        suggestions=suggestions,
        evidence_verified=evidence_verified,
        same_model_bias_warning=same_model,
        error=None,
    )


def evaluate_with_gemini_judge(
    question: GoldenQuestion,
    generated_sql: str,
    generated_result: Dict[str, Any],
    reference_result: Dict[str, Any],
    api_key: Optional[str] = None,
    judge_model: str = "gemini-2.5-flash",
    temperature: float = 0.0,
    generator_model: Optional[str] = None,
    transport_fn: Optional[Callable[[str, str, str, float], str]] = None,
    provider: str = "auto",
    deepseek_api_key: Optional[str] = None,
    deepseek_base_url: Optional[str] = None,
    deepseek_model: str = "deepseek-chat",
) -> LLMJudgeResult:
    """Run Gemini or DeepSeek LLM-as-a-Judge when enabled and configured; never fabricates scores."""
    gemini_key = api_key or os.environ.get("GEMINI_API_KEY") or None
    ds_key = deepseek_api_key or os.environ.get("DEEPSEEK_API_KEY") or None
    ds_base = deepseek_base_url or os.environ.get("DEEPSEEK_BASE_URL") or "https://api.deepseek.com"

    use_deepseek = (
        provider == "deepseek"
        or (provider == "auto" and not gemini_key and bool(ds_key))
        or judge_model.lower().startswith("deepseek")
    )

    if use_deepseek:
        active_model = deepseek_model if not judge_model.lower().startswith("deepseek") else judge_model
        resolved_key = ds_key
        missing_msg = "DEEPSEEK_API_KEY not configured"
        default_caller = lambda p, k, m, t: _call_deepseek_rest(p, k, m, t, base_url=ds_base)
    else:
        active_model = judge_model
        resolved_key = gemini_key
        missing_msg = "GEMINI_API_KEY not configured"
        default_caller = _call_gemini_rest

    if not resolved_key and transport_fn is None:
        return LLMJudgeResult(
            status="UNAVAILABLE",
            model=active_model,
            temperature=temperature,
            score=None,
            verdict=None,
            reasoning=[f"LLM judge skipped because {missing_msg}."],
            same_model_bias_warning=bool(
                generator_model and generator_model.lower() == active_model.lower()
            ),
            error=missing_msg,
        )

    prompt = build_judge_prompt(question, generated_sql, generated_result, reference_result)
    caller = transport_fn or default_caller
    try:
        raw_text = caller(prompt, resolved_key or "", active_model, min(0.2, max(0.0, temperature)))
        return validate_judge_payload(
            raw_text,
            judge_model=active_model,
            temperature=min(0.2, max(0.0, temperature)),
            generator_model=generator_model,
        )
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError, ValueError, RuntimeError) as exc:
        return LLMJudgeResult(
            status="UNAVAILABLE",
            model=active_model,
            temperature=temperature,
            score=None,
            verdict=None,
            reasoning=[f"LLM judge failed or returned invalid JSON: {exc}"],
            same_model_bias_warning=bool(
                generator_model and generator_model.lower() == active_model.lower()
            ),
            error=str(exc),
        )


evaluate_with_llm_judge = evaluate_with_gemini_judge
