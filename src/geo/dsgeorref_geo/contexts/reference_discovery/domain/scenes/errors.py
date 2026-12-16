"""Errors of the reference scene search (EPIC-059)."""


class SceneError(ValueError):
    """A request, profile, scene or result that breaks its contract: never searched."""
