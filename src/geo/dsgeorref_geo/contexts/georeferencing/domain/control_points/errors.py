"""Errors of the typed ground control points (EPIC-063, ADR-070)."""


class ControlPointError(ValueError):
    """A ground control point document or change that cannot be trusted."""
