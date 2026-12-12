"""Governed publishing layer (Brand Marketing): the Publish Gate.

One gate is the only caller of the platform publish adapters for
marketing content. Every publish is a durable record with an
idempotency key, a hash-bound approval, a fact re-check immediately
before submit, and an AMBIGUOUS state (kernel UNKNOWN pattern) for a
timeout after Meta may have accepted the post: reconciliation probes
the platform before any retry, and a retry is never automatic.

Ships dark behind ``MARKETING_PUBLISH_GATE`` (default ``off``).
"""
