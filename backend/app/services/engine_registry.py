from __future__ import annotations

import importlib
import logging
from typing import Any

from app.services.placeholders import (
    PlaceholderAIEngine,
    PlaceholderCleaningEngine,
    PlaceholderProfilingEngine,
)

logger = logging.getLogger(__name__)

_PROFILING_METHODS = ("profile_dataset", "detect_issues", "compute_quality", "detect_drift")
_CLEANING_METHODS = ("propose_operations", "preview_operation", "apply_operations")
_AI_METHODS = ("explain_issue", "build_context")


class EngineValidationError(RuntimeError):
    """Raised when a teammate's real engine class is missing a required interface method."""


def _validate_engine_methods(engine: Any, class_name: str, required_methods: tuple[str, ...]) -> None:
    """Ensure a real engine implements every method defined in services/interfaces.py."""
    for method_name in required_methods:
        if not hasattr(engine, method_name) or not callable(getattr(engine, method_name)):
            raise EngineValidationError(
                f"Engine '{class_name}' is missing required method '{method_name}'."
            )


def _load_engine(
    module_path: str,
    class_name: str,
    required_methods: tuple[str, ...],
    placeholder_cls: type,
    label: str,
) -> Any:
    """
    Try importing `module_path.class_name`; fall back to `placeholder_cls` if absent.

    If the real module/class exists, validate all required methods before returning it.
    """
    try:
        module = importlib.import_module(module_path)
        engine_cls = getattr(module, class_name)
    except (ModuleNotFoundError, AttributeError) as exc:
        # Only fall back if the target module/class itself does not exist yet;
        # surface broken internal imports inside a teammate's real module.
        if isinstance(exc, ModuleNotFoundError) and exc.name not in {
            module_path,
            "app.services",
            "app",
        }:
            raise
        logger.info("Using PLACEHOLDER %s engine", label)
        return placeholder_cls()

    instance = engine_cls()
    _validate_engine_methods(instance, class_name, required_methods)
    logger.info("Using REAL %s engine (%s)", label, class_name)
    return instance


def get_profiling() -> Any:
    """Return RealProfilingEngine if available, otherwise PlaceholderProfilingEngine."""
    return _load_engine(
        module_path="app.services.profiling",
        class_name="RealProfilingEngine",
        required_methods=_PROFILING_METHODS,
        placeholder_cls=PlaceholderProfilingEngine,
        label="profiling",
    )


def get_cleaning() -> Any:
    """Return RealCleaningEngine if available, otherwise PlaceholderCleaningEngine."""
    return _load_engine(
        module_path="app.services.cleaning",
        class_name="RealCleaningEngine",
        required_methods=_CLEANING_METHODS,
        placeholder_cls=PlaceholderCleaningEngine,
        label="cleaning",
    )


def get_ai() -> Any:
    """Return RealAIEngine if available, otherwise PlaceholderAIEngine."""
    return _load_engine(
        module_path="app.services.ai_engine",
        class_name="RealAIEngine",
        required_methods=_AI_METHODS,
        placeholder_cls=PlaceholderAIEngine,
        label="ai",
    )


def is_placeholder(engine: Any) -> bool:
    """Return True if the given engine instance is a Phase 4A placeholder."""
    return bool(getattr(engine, "PLACEHOLDER", False))


def get_engine_status() -> dict[str, str]:
    """Report whether each engine ('profiling', 'cleaning', 'ai') is 'real' or 'placeholder'."""
    return {
        "profiling": "placeholder" if is_placeholder(get_profiling()) else "real",
        "cleaning": "placeholder" if is_placeholder(get_cleaning()) else "real",
        "ai": "placeholder" if is_placeholder(get_ai()) else "real",
    }
