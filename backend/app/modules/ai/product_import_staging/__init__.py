"""Product import staging, PREPARE ONLY (FIHRIST v2 Phase 4, Team B).

Flag ``AI_V2_PRODUCT_IMPORT_STAGING`` default off. Staging reuses the
existing import engine's extraction/normalization/validation, separates
ready rows from duplicate/missing/conflict/invalid rows, and binds the
ready set into one immutable L4 Plan through the shadow preparer.
Nothing here executes or writes to the catalog. See ``staging.py`` and
``README.md``.
"""

from .staging import (
    CAPABILITY,
    MERCHANT_REQUEST,
    CatalogSnapshot,
    ExtractedSheet,
    ExtractedWorkbook,
    InMemoryStagingStore,
    IntakeRef,
    LookupCatalogPort,
    PasteExtractionPort,
    ProductImportStaging,
    ReaderExtractionPort,
    StagingMode,
    StagingRefusal,
    StagingReport,
    StagingResult,
    build_import_contract,
    build_staging_registry,
    stage_workbook,
    staging_mode,
)

__all__ = [
    "CAPABILITY",
    "MERCHANT_REQUEST",
    "CatalogSnapshot",
    "ExtractedSheet",
    "ExtractedWorkbook",
    "InMemoryStagingStore",
    "IntakeRef",
    "LookupCatalogPort",
    "PasteExtractionPort",
    "ProductImportStaging",
    "ReaderExtractionPort",
    "StagingMode",
    "StagingRefusal",
    "StagingReport",
    "StagingResult",
    "build_import_contract",
    "build_staging_registry",
    "stage_workbook",
    "staging_mode",
]
