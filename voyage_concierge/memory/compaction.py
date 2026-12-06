"""Context bloat management: ADK EventsCompactionConfig + token-aware sliding window."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from voyage_concierge.config.settings import Settings, get_settings


@dataclass(frozen=True)
class CompactionResult:
    """Outcome of compacting a conversation history."""

    original_turn_count: int
    compacted_turn_count: int
    estimated_tokens_before: int
    estimated_tokens_after: int
    summary_prefix: str | None
    retained_turns: list[dict[str, str]]


class ConversationHistoryCompactor:
    """Manages context bloat via token-budget sliding window and structured summarization.

    Pairs with ADK's `EventsCompactionConfig` (and optional Vertex AI Context Caching)
    so multi-turn travel planning sessions remain fast and within token budgets.
    """

    def __init__(
        self,
        max_token_budget: int = 4000,
        overlap_turns: int = 2,
    ) -> None:
        self._max_token_budget = max_token_budget
        self._overlap_turns = overlap_turns

    @staticmethod
    def estimate_tokens(turns: list[dict[str, str]]) -> int:
        """Fast deterministic token estimator (~4 chars per token)."""
        total_chars = sum(len(t.get("role", "")) + len(t.get("content", "")) for t in turns)
        return max(1, total_chars // 4) if turns else 0

    def compact(self, turns: list[dict[str, str]]) -> CompactionResult:
        """Summarize older turns while retaining the most recent overlap window verbatim."""
        tokens_before = self.estimate_tokens(turns)
        if tokens_before <= self._max_token_budget or len(turns) <= self._overlap_turns:
            return CompactionResult(
                original_turn_count=len(turns),
                compacted_turn_count=len(turns),
                estimated_tokens_before=tokens_before,
                estimated_tokens_after=tokens_before,
                summary_prefix=None,
                retained_turns=list(turns),
            )

        older_turns = turns[: -self._overlap_turns]
        recent_turns = turns[-self._overlap_turns :]

        highlights = [
            f"- {t.get('role', 'user')}: {t.get('content', '').strip()[:120]}"
            for t in older_turns
        ]
        summary_text = (
            "[COMPACTED_HISTORY_SUMMARY] Earlier conversation decisions:\n"
            + "\n".join(highlights[:10])
        )
        compacted_turns = [{"role": "system", "content": summary_text}, *recent_turns]
        tokens_after = self.estimate_tokens(compacted_turns)

        return CompactionResult(
            original_turn_count=len(turns),
            compacted_turn_count=len(compacted_turns),
            estimated_tokens_before=tokens_before,
            estimated_tokens_after=tokens_after,
            summary_prefix=summary_text,
            retained_turns=compacted_turns,
        )


def build_adk_compaction_config(settings: Settings | None = None) -> Any:
    """Build native Google ADK EventsCompactionConfig when available in the installed ADK."""
    cfg = settings or get_settings()
    try:
        from google.adk.apps.app import EventsCompactionConfig

        return EventsCompactionConfig(
            compaction_interval=cfg.compaction_interval,
            overlap_size=cfg.compaction_overlap_size,
        )
    except Exception:
        return {
            "compaction_interval": cfg.compaction_interval,
            "overlap_size": cfg.compaction_overlap_size,
        }
