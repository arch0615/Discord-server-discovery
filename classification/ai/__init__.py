"""AI-assisted classification.

Kept behind an interface so the provider is a configuration choice rather than
a commitment (specification section 57, use case UC-57). Nothing outside this
package knows which model answered.
"""

from classification.ai.base import (
    AIClassifier,
    ClassificationRequest,
    ClassificationVerdict,
    Relevance,
)
from classification.ai.errors import (
    ClassifierError,
    ClassifierNotConfigured,
    ClassifierRateLimited,
    ClassifierUnavailable,
)
from classification.ai.null_classifier import NullClassifier
from classification.ai.registry import build_classifier

__all__ = [
    "AIClassifier",
    "ClassificationRequest",
    "ClassificationVerdict",
    "ClassifierError",
    "ClassifierNotConfigured",
    "ClassifierRateLimited",
    "ClassifierUnavailable",
    "NullClassifier",
    "Relevance",
    "build_classifier",
]
