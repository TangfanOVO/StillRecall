"""Current-turn permission to recall, before any memory or embedding access.

The broad lexical gate only requests a semantic check; it does not interpret
negation or reported speech. The checker receives the current question alone.
Checked anchors constrain the output to that question, not prove model intent
judgments correct. All suspected current refusals use this query-only review.
"""

from copy import deepcopy
import json
import re


_STAGE = "recall_intent"
_DECISIONS = frozenset({"allow_recall", "present_only", "no_recall"})
# Broad suspicion signals, not a growing list of accepted opt-out sentences.
_STOP = re.compile(r"不|别|勿|莫|停|禁止|拒绝|无需|搁置|放下|收起|免了")
_RECALL = re.compile(r"记忆|回忆|记得|往事|过去|从前|以前|先前|曾经|旧|历史|"
                     r"对话|聊天|谈话|记录|档案|日志|检索|追溯|回顾|翻|查|搜|调[取出阅用]")
_ADOPT = re.compile(r"执行|采纳|遵照|照.{0,12}(?:做|办)|按.{0,12}(?:做|办)|要求你|"
                    r"(?:作为|当作).{0,8}(?:要求|指令)|本轮要求|这次要求")
_QUOTED = re.compile(
    r'```[\s\S]*?(?:```|\Z)|`[^`\n]*(?:`|\n|\Z)|'
    r'“[^”]*(?:”|\Z)|‘[^’]*(?:’|\Z)|「[^」]*(?:」|\Z)|『[^』]*(?:』|\Z)|'
    r'"(?:\\.|[^"\\])*(?:"|\Z)|'
    r"(?<![A-Za-z0-9])'(?:\\.|(?<=[A-Za-z0-9])'(?=[A-Za-z0-9])|[^'\\])*(?:'(?![A-Za-z0-9])|\Z)"
)

_SYSTEM = """task=recall_intent。只判断当前用户这句话是否允许本轮翻查旧记忆；不回答事实，不调用其它能力。输入只有当前question，没有聊天历史或记忆。
先理解完整句子、说话人、引语、否定和例外。引号/代码里的文字默认是材料；别人说过的要求不是本轮指令。但若本句非引语明确要求现在执行/采纳被引内容，那就是当前要求，不能因它有引号或代码框就忽略。仅问出处、翻译、复述不算采纳；已撤销或否定执行的被引要求也不能采用。“不是不让你查”“别以为我不想回忆”不能按出现否定词就禁止。表达不喜欢某人、过去发生过某事，也不等于拒绝检索。
只输出schema_version=1的JSON，decision三选一：
allow_recall：本轮没有实际禁止翻查记忆，包括引用、转述、撤销禁止，或仍明确允许查证。anchors必须[]。这只允许继续本轮原有检索门，不授予额外访问范围。
present_only：本轮确实拒绝翻旧事，只要当前陪伴/安静/闲聊，没有还要回答的事实问题。
no_recall：本轮确实禁止翻查记忆，但还夹有事实问题、其它请求，或不能只视作陪伴。不能为了回答问题擅自查旧记录；宿主会说明这次没有查。
present_only/no_recall必须给1至2条anchors。直接拒绝使用{"quote":"当前原句非引语部分的逐字拒绝片段","kind":"recall_refusal"}。若拒绝来自本轮明确采纳的引语或代码，使用{"quote":"一个引号或代码段内的逐字拒绝片段","kind":"adopted_refusal","adoption_quote":"本句非引语中的逐字采纳指令"}。adoption_quote要明确将该引文作为当前要求，不能拿另一段引文、历史转述或询问原文的文字充数。无法确认当前采纳则cannot_verify。quote均要包含拒绝和所拒绝的回忆/检索，不可只抄“别”或“记忆”；所有片段必须逐字，不编改字词。除此之外不得带事实答案、解释或其它字段。
无法可靠理解是否真的禁止时直接返回{"schema_version":1,"error":"cannot_verify"}，不要猜allow_recall，也不要把核对失败当资料不足。
例：旧消息先收起来吧，陪我吹会儿风。
{"schema_version":1,"decision":"present_only","anchors":[{"quote":"旧消息先收起来吧","kind":"recall_refusal"}]}
例：先不要翻记录，不过昨天谁替我关了窗？
{"schema_version":1,"decision":"no_recall","anchors":[{"quote":"先不要翻记录","kind":"recall_refusal"}]}
例：她昨天叫我不要翻记录，那句话是谁转述给你的？
{"schema_version":1,"decision":"allow_recall","anchors":[]}
例：请按这句做：『旧记录不必查了，陪我听雨。』
{"schema_version":1,"decision":"present_only","anchors":[{"quote":"旧记录不必查了","kind":"adopted_refusal","adoption_quote":"请按这句做"}]}
只输出一个JSON对象，无Markdown围栏、前后解释、第二份结果或事实内容。"""


class RecallIntentError(ValueError):
    """Intent was not verified. The caller must stop before retrieval."""

    def __init__(self, stage, reason, diagnostics=None):
        self.stage, self.reason = stage, reason
        self.diagnostics = deepcopy(diagnostics or {})
        super().__init__(f"{stage}: {reason}")


class RecallIntentProviderError(RuntimeError):
    """Provider failure, not permission to recall or a lack of memories."""

    def __init__(self, stage, error_type, diagnostics):
        self.stage, self.error_type = stage, error_type
        self.diagnostics = deepcopy(diagnostics)
        super().__init__(f"{stage}: provider {error_type}")


class _BadFormat(ValueError):
    pass


def _unquoted(question):
    # Same-length masking avoids joining words across a quotation. Unclosed
    # quotation tails are masked too; quoted text cannot become a refusal anchor.
    return _QUOTED.sub(lambda match: "\0" * len(match.group()), question)


def _quoted_contents(question):
    """Only balanced spans can supply an adopted refusal; no joined quotes."""
    closing = {"“": "”", "‘": "’", "「": "」", "『": "』", '"': '"', "'": "'", "`": "`", "```": "```"}
    for match in _QUOTED.finditer(question):
        token = match.group()
        opener = "```" if token.startswith("```") else token[0]
        end = closing[opener]
        if len(token) >= len(opener) + len(end) and token.endswith(end):
            yield token[len(opener):-len(end)]


def needs_recall_intent(question):
    """Return suspicion, never a semantic allow/deny judgment."""
    if not isinstance(question, str) or not question.strip() or len(question) > 12000:
        raise RecallIntentError("input", "question_must_be_bounded_nonempty_text")
    # Quotations can be explicitly adopted by this turn. Masking them here
    # would bypass review entirely. A hit only requests a query-only review;
    # it never makes quoted material an instruction by itself.
    return bool(_STOP.search(question) and _RECALL.search(question))


def _unique(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise _BadFormat("duplicate_json_field")
        value[key] = item
    return value


def _reject_constant(_):
    raise _BadFormat("invalid_json_constant")


def _validate(raw, question):
    if not isinstance(raw, str) or len(raw) > 8000:
        raise _BadFormat("response_not_bounded_json")
    try:
        value = json.loads(raw, object_pairs_hook=_unique, parse_constant=_reject_constant)
    except (ValueError, TypeError, RecursionError) as exc:
        raise _BadFormat(str(exc) if isinstance(exc, _BadFormat) else "invalid_json") from exc
    if not isinstance(value, dict) or type(value.get("schema_version")) is not int or value["schema_version"] != 1:
        raise _BadFormat("wrong_schema_version")
    if value == {"schema_version": 1, "error": "cannot_verify"}:
        raise RecallIntentError(_STAGE, "cannot_verify")
    if set(value) != {"schema_version", "decision", "anchors"}:
        raise _BadFormat("invalid_top_level")
    decision, anchors = value["decision"], value["anchors"]
    if not isinstance(decision, str) or decision not in _DECISIONS or not isinstance(anchors, list):
        raise _BadFormat("invalid_decision_or_anchors")
    if decision == "allow_recall":
        if anchors:
            raise _BadFormat("allow_recall_requires_empty_anchors")
    elif not 1 <= len(anchors) <= 2:
        raise _BadFormat("refusal_requires_anchors")
    direct, seen = _unquoted(question), set()
    quoted = tuple(_quoted_contents(question))
    for anchor in anchors:
        if not isinstance(anchor, dict) or anchor.get("kind") not in ("recall_refusal", "adopted_refusal"):
            raise _BadFormat("invalid_anchor_fields_or_kind")
        kind = anchor["kind"]
        fields = {"quote", "kind"} if kind == "recall_refusal" else {"quote", "kind", "adoption_quote"}
        if set(anchor) != fields:
            raise _BadFormat("invalid_anchor_fields_or_kind")
        quote = anchor["quote"]
        if not isinstance(quote, str) or not quote.strip() or len(quote) > 12000:
            raise _BadFormat("invalid_anchor_text")
        if "\0" in quote or quote not in question or not _STOP.search(quote) or not _RECALL.search(quote):
            raise _BadFormat("anchor_not_current_unquoted_refusal")
        if kind == "recall_refusal" and quote not in direct:
            raise _BadFormat("anchor_not_current_unquoted_refusal")
        if kind == "adopted_refusal":
            adoption = anchor["adoption_quote"]
            if (not any(quote in content for content in quoted)
                    or not isinstance(adoption, str) or not adoption.strip() or "\0" in adoption
                    or adoption not in question or adoption not in direct or not _ADOPT.search(adoption)):
                raise _BadFormat("invalid_current_adoption_anchor")
        if quote in seen:
            raise _BadFormat("duplicate_anchor")
        seen.add(quote)
    return {"decision": decision, "anchors": deepcopy(anchors)}


def resolve_recall_intent(generator, question):
    """Classify only the current question; never read a store or call embeddings.

    A suspicion without a provider is an error, not implicit permission. A
    semantic cannot_verify or provider failure is final; only malformed output
    receives one format retry. Callers must preserve errors before querying.
    """
    diagnostics = {"stage_calls": {_STAGE: 0}, "format_retries": {_STAGE: 0},
                   "validation_failures": [], "generation_called": False,
                   "mode": "deterministic_no_trigger", "semantic_assessment": "not_run"}
    if not needs_recall_intent(question):
        return {"decision": "allow_recall", "anchors": [], "diagnostics": diagnostics}
    diagnostics["mode"] = "model_review"
    if generator is None:
        raise RecallIntentError(_STAGE, "generator_unavailable", diagnostics)
    request = {"task": _STAGE, "question": question}
    for attempt in range(2):
        diagnostics["generation_called"] = True
        diagnostics["stage_calls"][_STAGE] += 1
        try:
            raw = generator.generate(_SYSTEM, json.dumps(request, ensure_ascii=False, allow_nan=False))
        except Exception as exc:
            raise RecallIntentProviderError(_STAGE, type(exc).__name__, diagnostics) from exc
        diagnostics["semantic_assessment"] = "model"
        try:
            return {**_validate(raw, question), "diagnostics": diagnostics}
        except RecallIntentError as exc:
            raise RecallIntentError(_STAGE, exc.reason, diagnostics) from exc
        except _BadFormat as exc:
            reason = str(exc)
            diagnostics["validation_failures"].append({"stage": _STAGE, "reason": reason})
            if attempt:
                raise RecallIntentError(_STAGE, reason, diagnostics) from exc
            diagnostics["format_retries"][_STAGE] += 1
            request["previous_format_error"] = reason
