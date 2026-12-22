"""External commerce intake (§161) — CSV import.

Products and customers enter through the domain services
(``CatalogService.upsert_from_external`` and friends), never by writing
tables directly, so an import obeys the same rules as the counter.
"""
