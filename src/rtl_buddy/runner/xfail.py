"""Expected-fail (xfail) handling shared by the result records of test, fpv, synth, cdc, pnr and power.

A check is expected to fail when its config sets ``xfail`` or ``xfail_strict``:

- ``FAIL`` becomes ``XFAIL``, which counts as a pass.
- ``PASS`` becomes ``XPASS``, which counts as a pass for a non-strict xfail and a failure for a strict one.
- ``SKIP`` and ``NA`` are unchanged.

The marker excuses only a failure that the tool reported as its verdict. A failure that replaced the verdict
(preproc or compile failure, sim timeout, lost scheduler job) stays ``FAIL``; such a result carries :data:`FAIL_STAGE_KEY`, see :func:`xfail_refusal`.
A config's ``xfail_stage`` names the one stage whose failure it expects instead (a test's ``compile``): that stage's failure is excused when its first error line matches ``xfail_match``, and nothing else is.

An ``xfail_match`` regex narrows the marker to one failure: a ``FAIL`` whose identifying text (see :func:`xfail_match_text`) the regex does not search-match stays ``FAIL``, so a negative control fails when a different check fires.

Result classes delegate ``is_pass()`` to :func:`is_pass_with_xfail`. The command calls :func:`apply_xfail` after the runner returns when the config reports ``is_xfail()``.
"""

import re

from ..errors import FatalRtlBuddyError

# XPASS is handled separately: it passes only when non-strict.
_BASE_PASS = ("PASS", "SKIP", "XFAIL")

# Set in a FAIL results dict to the stage that failed instead of the flow producing its own verdict.
# It lives in the dict, not the class, because a dispatched job's envelope carries only the dict back to the head.
# A dict without the key counts as the flow's own verdict.
FAIL_STAGE_KEY = "fail_stage"

# Stage names are part of the machine-output contract; the phrases appear in summary rows.
FAIL_STAGE_REASONS = {
    "setup": "setup failure",
    "compile": "compile failure",
    "sim_timeout": "sim timeout",
    "sim": "sim ended without a verdict",
    "dispatch": "dispatch failure",
    "tool": "tool failure before a verdict",
    "export": "requested export not delivered",
    "abstract": "hardened abstract not produced",
    "outputs": "routed outputs not finalised",
}

# Appended to a refusal when the config could have named that stage in ``xfail_stage``.
_FAIL_STAGE_HINTS = {
    "compile": "set xfail_stage: compile to expect one",
}

# The stages an ``xfail_stage`` marker may name, each a FAIL_STAGE_REASONS key.
XFAIL_STAGES = ("compile",)


# Set in an ``NA`` results dict that stopped early (``-E``) to the stages that succeeded before the stop, e.g. ``["compile"]``.
# An ``xfail_stage`` marker reads a stop after its stage as that stage passing.
STAGES_PASSED_KEY = "stages_passed"


# Set by a grader in a results dict to the first error/fatal line it saw, e.g. the sim log's first ``ERR:``/``FAT:`` line, first ``UVM_ERROR``/``UVM_FATAL`` report, or a failed compile's first error line.
# ``xfail_match`` searches it alongside the desc.
FIRST_ERROR_KEY = "first_error"


def compile_xfail_match(pattern, *, xfail: bool, where: str) -> "re.Pattern | None":
    """Validate an ``xfail_match`` value at config load and return it compiled, or ``None`` when unset.

    Raises :class:`FatalRtlBuddyError`, naming ``where``, when it is set without ``xfail``/``xfail_strict``, is not a non-empty string, or is not a valid Python regex.
    """
    if pattern is None:
        return None
    if not isinstance(pattern, str) or pattern == "":
        raise FatalRtlBuddyError(
            f"{where}: xfail_match must be a non-empty regex string, got {pattern!r}"
        )
    if not xfail:
        raise FatalRtlBuddyError(
            f"{where}: xfail_match requires xfail: true or xfail_strict: true"
        )
    try:
        return re.compile(pattern)
    except re.error as e:
        raise FatalRtlBuddyError(
            f"{where}: xfail_match {pattern!r} is not a valid regex: {e}"
        ) from e


def compile_xfail_stage(stage, *, xfail: bool, match, where: str) -> str | None:
    """Validate an ``xfail_stage`` value at config load and return it, or ``None`` when unset.

    Raises :class:`FatalRtlBuddyError`, naming ``where``, when it names no stage in :data:`XFAIL_STAGES`, is set without ``xfail``/``xfail_strict``, or is set without ``xfail_match``: without a regex, an unrelated failure of that stage would read as expected.
    """
    if stage is None:
        return None
    if stage not in XFAIL_STAGES:
        allowed = ", ".join(XFAIL_STAGES)
        raise FatalRtlBuddyError(
            f"{where}: xfail_stage must be one of: {allowed}; got {stage!r}"
        )
    if not xfail:
        raise FatalRtlBuddyError(
            f"{where}: xfail_stage requires xfail: true or xfail_strict: true"
        )
    if match is None:
        raise FatalRtlBuddyError(
            f"{where}: xfail_stage requires xfail_match, so that a {stage} failure "
            "other than the expected one still fails the run"
        )
    return stage


def xfail_match_text(results: dict) -> list[str]:
    """Return the texts ``xfail_match`` is searched against: the first error/fatal line, when the grader recorded one, then the desc."""
    texts = []
    first_error = results.get(FIRST_ERROR_KEY)
    if first_error:
        texts.append(str(first_error))
    texts.append(str(results.get("desc", "")))
    return texts


def xfail_mismatch(
    results: dict, pattern: str | None, stage: str | None = None
) -> str | None:
    """Return the reason a ``FAIL`` is not the failure ``pattern`` names, or ``None`` when it is (or no pattern is set).

    The regex is searched (``re.search``), not anchored, in each text of :func:`xfail_match_text`.
    For a failure of the ``xfail_stage`` ``stage``, it is searched in the first error line alone, and a failure without one never matches.
    """
    if not pattern:
        return None
    regex = re.compile(pattern)
    if stage is not None and results.get(FAIL_STAGE_KEY) == stage:
        first_error = results.get(FIRST_ERROR_KEY)
        if not first_error:
            return f"no {stage} error line found to match /{pattern}/"
        texts = [str(first_error)]
    else:
        texts = xfail_match_text(results)
    if any(regex.search(text) for text in texts):
        return None
    return f"failed for a different reason (expected /{pattern}/)"


def is_pass_with_xfail(results: dict) -> bool:
    """``is_pass()`` body shared by all xfail-aware result classes.

    ``PASS``, ``SKIP`` and ``XFAIL`` pass; ``XPASS`` passes unless ``results["xfail_strict"]`` is set; anything else fails.
    """
    result = results.get("result")
    if result in _BASE_PASS:
        return True
    if result == "XPASS":
        return not results.get("xfail_strict", False)
    return False


def xfail_refusal(results: dict, stage: str | None = None) -> str | None:
    """Return the reason an xfail marker must not excuse this result, or ``None``.

    A dict carrying :data:`FAIL_STAGE_KEY` failed before or instead of a verdict, so the marker does not apply. An unknown stage value is returned verbatim.
    With ``stage`` (the config's ``xfail_stage``), the marker applies to a failure of that stage only: one that carries the key with that value, not a verdict failure.
    """
    fail_stage = results.get(FAIL_STAGE_KEY)
    if not fail_stage:
        return None if stage is None else f"expected a {stage} failure"
    if fail_stage == stage:
        return None
    reason = FAIL_STAGE_REASONS.get(fail_stage, str(fail_stage))
    hint = _FAIL_STAGE_HINTS.get(fail_stage) if stage is None else None
    return f"{reason}; {hint}" if hint else reason


def apply_xfail(
    result,
    *,
    strict: bool = False,
    match: str | None = None,
    stage: str | None = None,
):
    """Re-interpret a result record in place under an xfail marker and return it.

    ``result`` is any ``*Results`` object with a mutable ``.results`` dict whose ``is_pass()`` delegates to :func:`is_pass_with_xfail`.
    ``FAIL`` becomes ``XFAIL`` unless :func:`xfail_refusal` gives a reason, in which case the ``FAIL`` stands and its desc says why.
    With ``match`` (the ``xfail_match`` regex), a ``FAIL`` that :func:`xfail_mismatch` rejects also stands, with desc ``xfail: <reason>: <desc>``.
    ``stage`` is the config's ``xfail_stage``; see :func:`xfail_refusal` and :func:`xfail_mismatch`.
    A failure of that stage that reaches the regex gets its first error line appended to the desc, if not already there, so the row shows the line that was matched.
    ``PASS`` becomes ``XPASS``, a failure when ``strict``; so does an ``NA`` that stopped early after ``stage`` succeeded (see :data:`STAGES_PASSED_KEY`). ``SKIP`` and any other ``NA`` are unchanged.
    """
    status = result.results.get("result")
    if (
        status == "NA"
        and stage is not None
        and stage in (result.results.get(STAGES_PASSED_KEY) or ())
    ):
        # The stage the marker expects to fail ran and passed; the stop only skipped what follows it.
        status = "PASS"
    if status == "FAIL":
        refusal = xfail_refusal(result.results, stage)
        mismatch = (
            xfail_mismatch(result.results, match, stage) if refusal is None else None
        )
        desc = str(result.results.get("desc", ""))
        if refusal is not None:
            note = f"xfail not applied ({refusal}): "
        else:
            first_error = result.results.get(FIRST_ERROR_KEY)
            if stage is not None and first_error and str(first_error) not in desc:
                desc = f"{desc}: {first_error}"
            if mismatch is not None:
                note = f"xfail: {mismatch}: "
            else:
                result.results["result"] = "XFAIL"
                note = "xfail (expected fail): "
        result.results["desc"] = note + desc
    elif status == "PASS":
        result.results["result"] = "XPASS"
        result.results["xfail_strict"] = strict
        note = (
            "XPASS (expected fail but passed — strict, failing): "
            if strict
            else "XPASS (expected fail but passed): "
        )
        result.results["desc"] = note + str(result.results.get("desc", ""))
    return result
