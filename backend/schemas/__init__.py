"""Pydantic request and response schemas.

Naming convention, applied consistently:

``XCreate``   payload accepted when creating an X
``XUpdate``   payload accepted when patching an X — every field optional
``XRead``     representation returned by the API
``XFilters``  query parameters accepted by a list endpoint
"""
