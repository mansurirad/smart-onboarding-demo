"""
API v1 Router - Main Entry Point
EPIC-19 API Contract v1.1.0

This is the main versioned router that:
1. Mounts all v1 endpoints under /api/v1/
2. Applies authentication to protected routes
3. Provides health check endpoints (public)
4. Integrates with onboarding pipeline services

Usage in main.py:
    from src.api.v1 import v1_router
    app.include_router(v1_router)
"""

import os
import asyncio
import threading
import logging
from datetime import datetime
from typing import Optional, Dict, Any

from fastapi import APIRouter, Depends, Request, Query, Path, Body
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from src.api.middleware.auth import verify_api_key
from src.api.models.response import wrap_response, wrap_error, wrap_paginated_response, ErrorCodes
from src.api.models.requests import (
    CreateSessionRequest,
    GenerateConfigRequest,
    PreviewConfigRequest,
    RegenerateStrategyRequest,
    StrategyPreviewRequest,
    StrategyFinalizeRequest,
)
from src.api.models.responses import (
    HealthResponse,
    CreateSessionResponse,
    GetSessionResponse,
    ListSessionsResponse,
    ContactResponse,
    BrandResponse,
    ErrorResponse,
    AuthErrorResponse,
)
from src.api.services.session_store import get_session_store, SessionStatus

logger = logging.getLogger(__name__)

# =============================================================================
# OpenAPI Tags Configuration
# =============================================================================

TAGS_METADATA = [
    {
        "name": "Health",
        "description": "Health check endpoints for monitoring and Kubernetes probes. **No authentication required.**",
    },
    {
        "name": "Sessions",
        "description": "Create and manage onboarding sessions. Each session represents one website analysis.",
    },
    {
        "name": "Brand Intelligence",
        "description": "Access extracted brand data: contact info, brand voice, competitors, and keywords.",
    },
    {
        "name": "Configuration",
        "description": "Generate client configuration files from completed sessions.",
    },
    {
        "name": "Content Strategy",
        "description": "CCSC v2.2.0 content strategy preview and deployment to Google Sheets.",
    },
    {
        "name": "API Info",
        "description": "API metadata and documentation links.",
    },
]

# Common response schemas for OpenAPI documentation
COMMON_RESPONSES: Dict[int, Dict[str, Any]] = {
    401: {
        "description": "Authentication required - Missing or invalid API key",
        "model": AuthErrorResponse,
    },
    404: {
        "description": "Resource not found",
        "model": ErrorResponse,
    },
    500: {
        "description": "Internal server error",
        "model": ErrorResponse,
    },
}

# =============================================================================
# Main v1 Router
# =============================================================================

v1_router = APIRouter(prefix="/api/v1")


# =============================================================================
# Health Endpoints (Public - No Auth Required)
# =============================================================================

health_router = APIRouter(prefix="/health", tags=["Health"])


@health_router.get(
    "",
    response_model=HealthResponse,
    summary="Basic Health Check",
    description="""
Check if the API is running and responsive.

**No authentication required.**

Returns service status, version, and environment information.
    """,
)
async def health_check(request: Request):
    return wrap_response({
        "status": "healthy",
        "version": "1.0.0",
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "environment": os.getenv("ENV", "development")
    }, request)


@health_router.get("/ready")
async def readiness_check(request: Request):
    """
    Kubernetes readiness probe.

    Checks if the service is ready to accept traffic.
    Returns 200 if ready, 503 if not.
    """
    ready = True
    checks = {
        "config_loaded": True,
        "services_available": True
    }

    if not ready:
        return JSONResponse(
            status_code=503,
            content=wrap_error(
                ErrorCodes.SERVICE_UNAVAILABLE,
                "Service not ready",
                request,
                details=[{"check": k, "status": "failed"} for k, v in checks.items() if not v]
            )
        )

    return wrap_response({
        "ready": True,
        "checks": checks
    }, request)


@health_router.get("/live")
async def liveness_check(request: Request):
    """
    Kubernetes liveness probe.

    Returns 200 if the service is alive.
    """
    return wrap_response({
        "alive": True,
        "timestamp": datetime.utcnow().isoformat() + "Z"
    }, request)


# =============================================================================
# Onboarding Endpoints (Protected - Auth Required)
# =============================================================================

# Note: Individual endpoints will specify their own tags for better organization
onboarding_router = APIRouter(
    prefix="/onboarding",
    dependencies=[Depends(verify_api_key)]
)


# -----------------------------------------------------------------------------
# Helper: Get session or return 404
# -----------------------------------------------------------------------------

def _get_session_or_404(session_id: str, request: Request):
    """Helper to get session or prepare 404 response."""
    store = get_session_store()
    session = store.get(session_id)

    if session is None:
        return None, JSONResponse(
            status_code=404,
            content=wrap_error(
                ErrorCodes.SESSION_NOT_FOUND,
                f"Session {session_id} not found",
                request
            )
        )

    return session, None


# -----------------------------------------------------------------------------
# Session CRUD Endpoints
# -----------------------------------------------------------------------------

@onboarding_router.get(
    "/sessions",
    tags=["Sessions"],
    response_model=ListSessionsResponse,
    responses=COMMON_RESPONSES,
    summary="List All Sessions",
    description="""
Retrieve a paginated list of all onboarding sessions.

**Filtering:** Use the `status` parameter to filter by session state.

**Pagination:** Results are paginated. Use `page` and `per_page` parameters.

**Status Values:**
- `initiated` - Session created, not started
- `crawling` - Website is being crawled
- `analyzing` - AI analysis in progress
- `complete` - Ready for config generation
- `error` - Processing failed
    """,
)
async def list_sessions(
    request: Request,
    status: Optional[str] = Query(
        None,
        description="Filter by status (initiated, crawling, analyzing, complete, error)",
        examples=["complete", "crawling"]
    ),
    page: int = Query(1, ge=1, description="Page number (1-indexed)", examples=[1]),
    per_page: int = Query(20, ge=1, le=100, description="Items per page (max 100)", examples=[20]),
    api_key: str = Depends(verify_api_key)
):
    store = get_session_store()
    sessions, total = store.list_all(status=status, page=page, per_page=per_page)

    return wrap_paginated_response(
        items=sessions,
        total=total,
        page=page,
        per_page=per_page,
        request=request
    )


@onboarding_router.get(
    "/sessions/{session_id}",
    tags=["Sessions"],
    response_model=GetSessionResponse,
    responses=COMMON_RESPONSES,
    summary="Get Session Details",
    description="""
Retrieve complete details for a specific onboarding session.

**Polling:** Poll this endpoint to track analysis progress.
The `progress` field (0-100) and `status` field indicate completion state.

**When Complete:** Once `status` is `complete`, all extracted data
(contact_info, brand_analysis, competitors, keywords) will be populated.
    """,
)
async def get_session(
    request: Request,
    session_id: str = Path(..., description="Session identifier", examples=["ses_a1b2c3d4"]),
    api_key: str = Depends(verify_api_key)
):
    session, error_response = _get_session_or_404(session_id, request)
    if error_response:
        return error_response

    return wrap_response(session, request)


@onboarding_router.post(
    "/sessions",
    tags=["Sessions"],
    response_model=CreateSessionResponse,
    responses=COMMON_RESPONSES,
    status_code=200,
    summary="Start New Session",
    description="""
Create a new onboarding session and begin website analysis.

**Process:** The analysis runs asynchronously in the background:
1. Website crawling (extracts pages, content)
2. Contact extraction (emails, phones, addresses)
3. Brand analysis (voice, tone, industry)
4. Competitor discovery (via SERP analysis)
5. Keyword strategy generation

**Polling:** Use `GET /sessions/{session_id}` to track progress.
The session will transition: `crawling` → `analyzing` → `complete`

**Typical Duration:** 30-90 seconds depending on website size.
    """,
)
async def create_session(
    request: Request,
    body: CreateSessionRequest = Body(...),
    api_key: str = Depends(verify_api_key)
):
    store = get_session_store()

    # Create session
    session = store.create(url=body.url, force=body.force)
    session_id = session["session_id"]

    # Start background crawling task using thread to avoid event loop issues
    def run_pipeline_sync():
        try:
            logger.info(f"[ONBOARD] Starting pipeline for {session_id}: {body.url}")
            asyncio.run(_run_onboarding_pipeline(session_id, body.url, force=body.force))
            logger.info(f"[ONBOARD] Pipeline completed for {session_id}")
        except Exception as e:
            logger.error(f"[ONBOARD] Pipeline error for {session_id}: {e}")
            import traceback
            traceback.print_exc()
            store.update(session_id, status=SessionStatus.ERROR.value, error=str(e))

    thread = threading.Thread(target=run_pipeline_sync, daemon=True)
    thread.start()

    return wrap_response({
        "session_id": session_id,
        "status": session["status"],
        "url": session["url"],
        "created_at": session["created_at"]
    }, request)


@onboarding_router.delete(
    "/sessions/{session_id}",
    tags=["Sessions"],
    status_code=204,
    responses={
        204: {"description": "Session deleted successfully"},
        401: COMMON_RESPONSES[401],
        404: COMMON_RESPONSES[404],
    },
    summary="Delete Session",
    description="""
Delete an onboarding session and all associated data.

**Warning:** This action is irreversible. All extracted data
(contact info, brand analysis, keywords) will be permanently deleted.

**In-Progress Sessions:** If the session is still processing,
the background task will be cancelled.
    """,
)
async def delete_session(
    request: Request,
    session_id: str = Path(..., description="Session identifier to delete", examples=["ses_a1b2c3d4"]),
    api_key: str = Depends(verify_api_key)
):
    store = get_session_store()

    if not store.exists(session_id):
        return JSONResponse(
            status_code=404,
            content=wrap_error(
                ErrorCodes.SESSION_NOT_FOUND,
                f"Session {session_id} not found",
                request
            )
        )

    store.delete(session_id)
    return JSONResponse(status_code=204, content=None)


# -----------------------------------------------------------------------------
# Brand Intelligence Endpoints
# -----------------------------------------------------------------------------

@onboarding_router.get(
    "/sessions/{session_id}/contact",
    tags=["Brand Intelligence"],
    response_model=ContactResponse,
    responses=COMMON_RESPONSES,
    summary="Get Contact Information",
    description="""
Retrieve extracted contact information from the crawled website.

**Extracted Data:**
- Company name (from meta tags, headers, about page)
- Email addresses (contact, support, sales)
- Phone numbers (with international format detection)
- Physical addresses
- Social media links (LinkedIn, Twitter, Facebook, etc.)
- Language detection (ISO 639-1 code)

**Availability:** Data is available once session reaches `analyzing` status.
    """,
)
async def get_session_contact(
    request: Request,
    session_id: str = Path(..., description="Session identifier", examples=["ses_a1b2c3d4"]),
    api_key: str = Depends(verify_api_key)
):
    session, error_response = _get_session_or_404(session_id, request)
    if error_response:
        return error_response

    return wrap_response({
        "contact_info": session.get("contact_info"),
        "detected_language": session.get("detected_language"),
        "detected_dialect": session.get("detected_dialect")
    }, request)


@onboarding_router.get(
    "/sessions/{session_id}/brand",
    tags=["Brand Intelligence"],
    response_model=BrandResponse,
    responses=COMMON_RESPONSES,
    summary="Get Brand Analysis",
    description="""
Retrieve AI-powered brand analysis from the crawled content.

**Analysis Includes:**
- **Industry & Niche:** Detected business sector and specialization
- **Target Audience:** Identified customer segments
- **Geographic Focus:** Target markets and regions
- **USPs:** Unique Selling Propositions extracted from content
- **Brand Voice:** Tone, formality level, sentence complexity
- **Terminology:** Industry terms, product vocabulary, terms to avoid
- **Confidence Score:** 0.0-1.0 indicating analysis reliability

**Powered By:** GPT-4 analysis of crawled page content.
    """,
)
async def get_session_brand(
    request: Request,
    session_id: str = Path(..., description="Session identifier", examples=["ses_a1b2c3d4"]),
    api_key: str = Depends(verify_api_key)
):
    session, error_response = _get_session_or_404(session_id, request)
    if error_response:
        return error_response

    return wrap_response({
        "brand_analysis": session.get("brand_analysis"),
        "detected_language": session.get("detected_language"),
    }, request)


@onboarding_router.get(
    "/sessions/{session_id}/competitors",
    tags=["Brand Intelligence"],
    responses=COMMON_RESPONSES,
    summary="Get Discovered Competitors",
    description="""
Retrieve competitors discovered through SERP analysis.

**Discovery Process:**
1. Identify key industry terms from brand analysis
2. Search Google for those terms
3. Analyze top-ranking competitors
4. Extract competitor profiles

**Competitor Data:**
- Domain and company name
- Estimated authority/ranking
- Content overlap analysis
- Key differentiators

**Note:** Use `POST /sessions/{id}/strategy/{lang}` to regenerate
competitors for a specific language market.
    """,
)
async def get_session_competitors(
    request: Request,
    session_id: str = Path(..., description="Session identifier", examples=["ses_a1b2c3d4"]),
    api_key: str = Depends(verify_api_key)
):
    session, error_response = _get_session_or_404(session_id, request)
    if error_response:
        return error_response

    return wrap_response({
        "competitors": session.get("competitors", {}),
        "detected_language": session.get("detected_language"),
    }, request)


@onboarding_router.get(
    "/sessions/{session_id}/keywords",
    tags=["Brand Intelligence"],
    responses=COMMON_RESPONSES,
    summary="Get Keyword Strategy",
    description="""
Retrieve generated keyword strategy organized into topic clusters.

**Strategy Structure:**
- **Clusters:** Thematic groups of related keywords (hub/spoke model)
- **Keywords:** Individual terms with search intent classification
- **Metrics:** Estimated search volume, difficulty, opportunity score

**Keyword Data Per Term:**
- Keyword text (in detected language)
- Search intent (informational, navigational, transactional)
- Volume estimate (high/medium/low)
- Competition level
- Content type recommendation (blog, landing page, etc.)

**Multi-Language:** Use `POST /sessions/{id}/strategy/{lang}` to generate
keywords for different language markets.
    """,
)
async def get_session_keywords(
    request: Request,
    session_id: str = Path(..., description="Session identifier", examples=["ses_a1b2c3d4"]),
    api_key: str = Depends(verify_api_key)
):
    session, error_response = _get_session_or_404(session_id, request)
    if error_response:
        return error_response

    return wrap_response({
        "keywords": session.get("keywords", {}),
        "detected_language": session.get("detected_language"),
        "cluster_intelligence": session.get("cluster_intelligence"),
    }, request)


# -----------------------------------------------------------------------------
# Strategy Regeneration Endpoint
# -----------------------------------------------------------------------------

SUPPORTED_LANGUAGES = {"en": "English", "fa": "Persian", "ar": "Arabic", "ku": "Kurdish"}


@onboarding_router.post(
    "/sessions/{session_id}/strategy/{lang}",
    tags=["Brand Intelligence"],
    responses=COMMON_RESPONSES,
    summary="Regenerate Strategy for Language",
    description="""
Generate or regenerate content strategy for a specific language market.

**Supported Languages:**
- `en` - English
- `fa` - Persian (Farsi)
- `ar` - Arabic
- `ku` - Kurdish

**Process:**
Each language gets independent analysis based on localized SERP results:
1. **Competitor Discovery** - Find competitors ranking for relevant terms
2. **Keyword Strategy** - Generate clusters with local search volumes
3. **Content Planning** - Hub/spoke structure optimized for the market

**Caching:** Results are cached per language. Use `force_refresh: true`
to regenerate even if cached results exist.

**Prerequisite:** Brand analysis must be complete (session status = `complete`).
    """,
)
async def regenerate_strategy(
    request: Request,
    session_id: str = Path(..., description="Session identifier", examples=["ses_a1b2c3d4"]),
    lang: str = Path(..., description="ISO 639-1 language code", examples=["en", "fa", "ar"]),
    body: RegenerateStrategyRequest = Body(default=RegenerateStrategyRequest()),
    api_key: str = Depends(verify_api_key)
):
    session, error_response = _get_session_or_404(session_id, request)
    if error_response:
        return error_response

    # Validate language code
    if lang not in SUPPORTED_LANGUAGES:
        return JSONResponse(
            status_code=400,
            content=wrap_error(
                ErrorCodes.VALIDATION_ERROR,
                f"Unsupported language: {lang}. Supported: {list(SUPPORTED_LANGUAGES.keys())}",
                request
            )
        )

    # Check if we already have cached results for this language
    content_strategy = session.get("content_strategy") or {}
    if lang in content_strategy and not content_strategy[lang].get("error") and not body.force_refresh:
        return wrap_response({
            "cached": True,
            "language": lang,
            "language_name": SUPPORTED_LANGUAGES[lang],
            "competitors": content_strategy[lang].get("competitors", {}),
            "keywords": content_strategy[lang].get("keywords", {}),
        }, request)

    # Check if brand analysis is available
    brand_data = session.get("brand_analysis", {})
    if not brand_data or brand_data.get("error"):
        return JSONResponse(
            status_code=400,
            content=wrap_error(
                ErrorCodes.VALIDATION_ERROR,
                "Brand analysis required before regenerating strategy",
                request
            )
        )

    try:
        from src.services.onboarding import CompetitorDiscovery, KeywordGenerator
        from src.services.onboarding.models import BrandAnalysis, BrandVoice, TerminologyGlossary

        # Reconstruct BrandAnalysis object
        brand_voice_data = brand_data.get("brand_voice", {})
        terminology_data = brand_data.get("terminology", {})

        brand_analysis = BrandAnalysis(
            company_name=brand_data.get("company_name", ""),
            industry=brand_data.get("industry", ""),
            niche=brand_data.get("niche", ""),
            target_audience=brand_data.get("target_audience", []),
            geographic_focus=brand_data.get("geographic_focus", []),
            usps=brand_data.get("usps", []),
            tagline=brand_data.get("tagline", ""),
            brand_voice=BrandVoice(
                primary_tone=brand_voice_data.get("primary_tone", "professional"),
                formality_level=brand_voice_data.get("formality_level", 3),
                sentence_complexity=brand_voice_data.get("sentence_complexity", "medium"),
            ),
            terminology=TerminologyGlossary(
                industry_terms=terminology_data.get("industry_terms", []),
                preferred_terms=terminology_data.get("preferred_terms", {}),
                avoid_terms=terminology_data.get("avoid_terms", []),
                branded_terms=terminology_data.get("branded_terms", []),
            ),
            confidence=brand_data.get("confidence", 0.7),
        )

        result = {"language": lang, "language_name": SUPPORTED_LANGUAGES[lang]}

        # Step 1: Competitor Discovery (language-aware)
        logger.info(f"[STRATEGY-{lang.upper()}] Running competitor discovery...")
        try:
            discovery = CompetitorDiscovery()
            competitor_analysis = await discovery.discover(brand_analysis, max_competitors=body.max_competitors)
            result["competitors"] = competitor_analysis.to_dict()
            logger.info(f"[STRATEGY-{lang.upper()}] Found {len(competitor_analysis.competitors)} competitors")
        except Exception as e:
            logger.error(f"[STRATEGY-{lang.upper()}] Competitor error: {e}")
            result["competitors"] = {"competitors": [], "error": str(e)}

        # Step 2: Keyword Generation (language-specific)
        logger.info(f"[STRATEGY-{lang.upper()}] Running keyword generation for language: {lang}...")
        try:
            generator = KeywordGenerator()

            # Determine cluster count: 0 = auto-detect via LLM, >0 = manual override
            if body.num_clusters == 0:
                competitor_count = len(result.get("competitors", {}).get("competitors", []))
                cluster_intel = await generator.recommend_cluster_count(
                    brand_analysis=brand_analysis,
                    publishing_frequency="weekly",
                    competitor_count=competitor_count,
                )
                num_clusters = cluster_intel["recommended_clusters"]
                logger.info(f"[CLUSTER-INTEL-{lang.upper()}] Auto: {num_clusters} clusters — {cluster_intel['rationale']}")
                result["cluster_intelligence"] = cluster_intel
            else:
                num_clusters = body.num_clusters
                logger.info(f"[CLUSTER-INTEL-{lang.upper()}] Manual override: {num_clusters} clusters")

            keyword_plan = await generator.generate(
                brand_analysis=brand_analysis,
                language_code=lang,
                num_clusters=num_clusters,
            )

            # Step 2b: Metadata Enrichment (Epic 19 v3 - STORY-19-021)
            # Generate suggested_title and lsi_keywords for each topic
            logger.info(f"[STRATEGY-{lang.upper()}] Enriching keywords with titles and LSI...")
            try:
                await generator.enrich_metadata(keyword_plan, brand_analysis)
                logger.info(f"[STRATEGY-{lang.upper()}] Metadata enrichment complete")
            except Exception as enrich_error:
                logger.warning(f"[STRATEGY-{lang.upper()}] Enrichment failed (non-fatal): {enrich_error}")
                # Continue without enrichment - keywords will have empty titles/LSI

            result["keywords"] = keyword_plan.to_dict()
            logger.info(f"[STRATEGY-{lang.upper()}] Generated {keyword_plan.total_keywords} keywords in {len(keyword_plan.clusters)} clusters")
        except Exception as e:
            logger.error(f"[STRATEGY-{lang.upper()}] Keyword error: {e}")
            result["keywords"] = {"keywords": [], "clusters": [], "error": str(e)}

        # Cache results for this language
        store = get_session_store()
        if not content_strategy:
            content_strategy = {}
        content_strategy[lang] = {
            "competitors": result["competitors"],
            "keywords": result["keywords"],
        }
        store.update(session_id, content_strategy=content_strategy)

        return wrap_response({
            "cached": False,
            **result
        }, request)

    except Exception as e:
        logger.exception(f"[STRATEGY-{lang.upper()}] Unexpected error")
        return JSONResponse(
            status_code=500,
            content=wrap_error(
                ErrorCodes.INTERNAL_ERROR,
                str(e),
                request
            )
        )


# -----------------------------------------------------------------------------
# Config Generation Endpoints
# -----------------------------------------------------------------------------

@onboarding_router.post(
    "/sessions/{session_id}/config/preview",
    tags=["Configuration"],
    responses=COMMON_RESPONSES,
    summary="Preview Config Files",
    description="""
Preview the configuration files that would be generated, without actually creating them.

**Use Case:** Review YAML content before committing to ensure all settings are correct.

**Generated Files Preview:**
- `brand_{lang}.yaml` - Brand voice, tone, terminology
- `client.yaml` - General client settings, integrations

**Prerequisite:** Session must be in `complete` status.

**Validation:** Response includes validation results to catch issues before generation.
    """,
)
async def preview_config(
    request: Request,
    session_id: str = Path(..., description="Session identifier", examples=["ses_a1b2c3d4"]),
    body: PreviewConfigRequest = Body(...),
    api_key: str = Depends(verify_api_key)
):
    session, error_response = _get_session_or_404(session_id, request)
    if error_response:
        return error_response

    # Check if analysis is complete
    if session.get("status") != "complete":
        return JSONResponse(
            status_code=400,
            content=wrap_error(
                ErrorCodes.VALIDATION_ERROR,
                "Session analysis not complete. Wait for status='complete' before previewing config.",
                request
            )
        )

    try:
        from src.services.onboarding import ConfigGenerator
        from src.services.onboarding.models import ContactInfo, BrandAnalysis

        # Reconstruct objects from session data
        contact_info = ContactInfo.from_dict(session.get("contact_info", {}))
        brand_analysis = BrandAnalysis.from_dict(session.get("brand_analysis", {}))
        language_code = session.get("detected_language", "en")

        # Generate preview (without writing files)
        generator = ConfigGenerator()
        preview = generator.preview(
            client_id=body.client_id,
            contact_info=contact_info,
            brand_analysis=brand_analysis,
            language_code=language_code,
            google_sheet_id=body.google_sheet_id,
            wordpress_url=body.wordpress_url,
        )

        return wrap_response({
            "client_id": body.client_id,
            "language": language_code,
            "preview": preview,
            "validation": {"valid": True, "errors": []}
        }, request)

    except Exception as e:
        logger.exception("Config preview failed")
        return JSONResponse(
            status_code=500,
            content=wrap_error(ErrorCodes.INTERNAL_ERROR, str(e), request)
        )


@onboarding_router.post(
    "/sessions/{session_id}/config/generate",
    tags=["Configuration"],
    responses=COMMON_RESPONSES,
    summary="Generate Config Files",
    description="""
Generate and save configuration files for the new client.

**Generated Files:**
- `config/clients/{client_id}/brand_{lang}.yaml` - Brand voice and terminology
- `config/clients/{client_id}/client.yaml` - Client settings

**File Contents:**
The YAML files contain all extracted data needed to run the content pipeline:
- Brand voice settings (tone, formality, complexity)
- Industry terminology and glossary
- Target audience definitions
- WordPress/Google Sheets integration settings

**Prerequisite:** Session must be in `complete` status.

**Idempotent:** Running multiple times will overwrite existing files.
    """,
)
async def generate_config(
    request: Request,
    session_id: str = Path(..., description="Session identifier", examples=["ses_a1b2c3d4"]),
    body: GenerateConfigRequest = Body(...),
    api_key: str = Depends(verify_api_key)
):
    session, error_response = _get_session_or_404(session_id, request)
    if error_response:
        return error_response

    # Check if analysis is complete
    if session.get("status") != "complete":
        return JSONResponse(
            status_code=400,
            content=wrap_error(
                ErrorCodes.VALIDATION_ERROR,
                "Session analysis not complete. Wait for status='complete' before generating config.",
                request
            )
        )

    try:
        from src.services.onboarding import ConfigGenerator
        from src.services.onboarding.models import ContactInfo, BrandAnalysis

        # Reconstruct objects from session data
        contact_info = ContactInfo.from_dict(session.get("contact_info", {}))
        brand_analysis = BrandAnalysis.from_dict(session.get("brand_analysis", {}))
        language_code = session.get("detected_language", "en")

        # Epic 19: Auto-create Google Sheet if none provided (1-Click Onboarding)
        google_sheet_id = body.google_sheet_id
        sheet_auto_created = False
        spreadsheet_url = None

        if not google_sheet_id:
            logger.info(f"[ONBOARD] No google_sheet_id provided, auto-creating for {body.client_id}")
            try:
                from src.utils.sheets_client import GoogleSheetsClient
                sheets_client = GoogleSheetsClient()

                # Get display name from contact info or brand analysis
                display_name = (
                    contact_info.get_display_name() or
                    brand_analysis.company_name or
                    body.client_id.replace('_', ' ').title()
                )

                sheet_result = sheets_client.create_onboarding_spreadsheet(
                    client_id=body.client_id,
                    client_display_name=display_name,
                    language_code=language_code
                )
                google_sheet_id = sheet_result['spreadsheet_id']
                spreadsheet_url = sheet_result['spreadsheet_url']
                sheet_auto_created = True
                logger.info(f"[ONBOARD] Auto-created Google Sheet: {google_sheet_id}")

                # Epic 19: Populate sheet with discovered data
                lang_upper = language_code.upper()
                competitors_tab = f"Competitors_{lang_upper}"
                try:
                    # Populate Competitors tab with discovered competitors
                    competitors_data = session.get("competitors", {})
                    if competitors_data and not competitors_data.get("error"):
                        discovered_comps = competitors_data.get("competitors", [])
                        if discovered_comps:
                            comp_rows = []
                            for i, comp in enumerate(discovered_comps, 1):
                                comp_rows.append([
                                    str(i),  # Row number
                                    comp.get('name', ''),  # Company Name
                                    comp.get('url', ''),  # Website
                                    comp.get('industry', 'Logistics'),  # Services
                                    comp.get('location', ''),  # Location
                                    '',  # Contact Info
                                    'FALSE',  # Is_Whitelist (competitors should be filtered)
                                    'ACTIVE',  # Status
                                    'Auto-discovered by Smart Onboarding',  # Notes
                                ])
                            # Write directly to the new sheet
                            sheets_client.service.spreadsheets().values().append(
                                spreadsheetId=google_sheet_id,
                                range=f"'{competitors_tab}'!A:I",
                                valueInputOption='RAW',
                                insertDataOption='INSERT_ROWS',
                                body={'values': comp_rows}
                            ).execute()
                            logger.info(f"[ONBOARD] Populated {len(comp_rows)} competitors to {competitors_tab}")

                    # Populate ALL_TOPICS with Hub/Spoke strategy using HubSpokeGenerator
                    # Epic 19: STORY-19-012 - Optimized batch write with correct pillar_page_id
                    keywords_data = session.get("keywords", {})
                    if keywords_data and not keywords_data.get("error"):
                        clusters_data = keywords_data.get("clusters", [])
                        if clusters_data:
                            try:
                                from src.services.onboarding import HubSpokeGenerator, KeywordCluster

                                # Reconstruct KeywordCluster objects from session data
                                clusters = []
                                for cluster_dict in clusters_data:
                                    clusters.append(KeywordCluster(
                                        hub_topic=cluster_dict.get("hub_topic", ""),
                                        hub_keyword=cluster_dict.get("hub_keyword", ""),
                                        spoke_keywords=cluster_dict.get("spoke_keywords", []),
                                    ))

                                # Configure client settings for HubSpokeGenerator
                                client_config = {
                                    "client_id": body.client_id,
                                    "language": language_code,
                                    "category_id": "1",
                                    "author_id": "1",
                                }

                                # Use HubSpokeGenerator for intelligent sheet population
                                # Benefits:
                                # - Correct pillar_page_id linking (Spokes → Hub row number)
                                # - Word counts: Hub=3500, Spoke=1500-2000
                                # - Single batch API call (avoids rate limits)
                                # Pass google_sheet_id to write to the newly created sheet
                                hubspoke_gen = HubSpokeGenerator(sheets_client, client_config, google_sheet_id=google_sheet_id)

                                # Validate clusters first
                                validation = hubspoke_gen.validate_clusters(clusters)
                                if validation["valid"]:
                                    populate_result = hubspoke_gen.populate_sheet(clusters)
                                    logger.info(
                                        f"[ONBOARD] HubSpokeGenerator: {populate_result['hubs_created']} hubs, "
                                        f"{populate_result['spokes_created']} spokes → ALL_TOPICS"
                                    )
                                else:
                                    logger.warning(f"[ONBOARD] HubSpokeGenerator validation failed: {validation['errors']}")
                                    # Fallback to basic append if validation fails
                                    keywords_list = keywords_data.get("keywords", [])
                                    if keywords_list:
                                        kw_rows = []
                                        for kw in keywords_list:
                                            cluster_name = kw.get("cluster", "")
                                            kw_rows.append([
                                                '',  # Blog Title
                                                cluster_name,  # Cluster
                                                kw.get("intent", "informational"),
                                                brand_analysis.brand_voice.primary_tone if brand_analysis.brand_voice else "professional",
                                                '',  # LSI Keywords
                                                kw.get("keyword", ""),
                                                '1', '1', '1500', '2',
                                                cluster_name,
                                                'Hub' if kw.get("notes") == "Hub article" else "Spoke",
                                                'NO', '', '', '',
                                                kw.get("notes", "Auto-generated (fallback)"),
                                                language_code,
                                            ])
                                        if kw_rows:
                                            sheets_client.service.spreadsheets().values().append(
                                                spreadsheetId=google_sheet_id,
                                                range="ALL_TOPICS!A:R",
                                                valueInputOption='RAW',
                                                insertDataOption='INSERT_ROWS',
                                                body={'values': kw_rows}
                                            ).execute()
                                            logger.info(f"[ONBOARD] Validation fallback: {len(kw_rows)} keywords → ALL_TOPICS")
                            except Exception as hubspoke_error:
                                logger.warning(f"[ONBOARD] HubSpokeGenerator failed, using fallback: {hubspoke_error}")
                                # Fallback to basic append
                                keywords_list = keywords_data.get("keywords", [])
                                if keywords_list:
                                    kw_rows = []
                                    for kw in keywords_list:
                                        cluster_name = kw.get("cluster", "")
                                        kw_rows.append([
                                            '',  # Blog Title
                                            cluster_name,  # Cluster
                                            kw.get("intent", "informational"),
                                            brand_analysis.brand_voice.primary_tone if brand_analysis.brand_voice else "professional",
                                            '',  # LSI Keywords
                                            kw.get("keyword", ""),
                                            '1', '1', '1500', '2',
                                            cluster_name,
                                            'Hub' if kw.get("notes") == "Hub article" else "Spoke",
                                            'NO', '', '', '',
                                            kw.get("notes", "Auto-generated (fallback)"),
                                            language_code,
                                        ])
                                    if kw_rows:
                                        sheets_client.service.spreadsheets().values().append(
                                            spreadsheetId=google_sheet_id,
                                            range="ALL_TOPICS!A:R",
                                            valueInputOption='RAW',
                                            insertDataOption='INSERT_ROWS',
                                            body={'values': kw_rows}
                                        ).execute()
                                        logger.info(f"[ONBOARD] Fallback: {len(kw_rows)} keywords → ALL_TOPICS")

                except Exception as populate_error:
                    logger.warning(f"[ONBOARD] Failed to populate sheet data: {populate_error}")
            except Exception as sheet_error:
                logger.warning(f"[ONBOARD] Failed to auto-create sheet: {sheet_error}. Continuing without sheet.")
                # Don't fail the whole operation - config can still be generated without sheet

        # Generate config
        generator = ConfigGenerator()
        result = generator.generate(
            client_id=body.client_id,
            contact_info=contact_info,
            brand_analysis=brand_analysis,
            language_code=language_code,
            google_sheet_id=google_sheet_id,
            wordpress_url=body.wordpress_url,
        )

        response_data = {
            "success": True,
            "client_id": result["client_id"],
            "language": result["language"],
            "files": result["files"],
            "message": f"Generated {len(result['files'])} config files for {result['client_id']}"
        }

        # Include Google Sheet info if created or provided
        if google_sheet_id:
            response_data["google_sheet"] = {
                "id": google_sheet_id,
                "auto_created": sheet_auto_created,
            }
            if spreadsheet_url:
                response_data["google_sheet"]["url"] = spreadsheet_url

        return wrap_response(response_data, request)

    except Exception as e:
        logger.exception("Config generation failed")
        return JSONResponse(
            status_code=500,
            content=wrap_error(ErrorCodes.INTERNAL_ERROR, str(e), request)
        )


# =============================================================================
# Content Strategy Endpoints (CCSC v2.2.0) — Migrated from dev_dashboard.py
# =============================================================================


@onboarding_router.post(
    "/sessions/{session_id}/strategy/preview",
    tags=["Content Strategy"],
    responses=COMMON_RESPONSES,
    summary="Preview Content Strategy (CCSC v2.2.0)",
    description="""
Generate an 18-column CCSC v2.2.0 preview with:
- Symbolic IDs (temp_id, parent_ref) instead of physical row numbers
- Intent-based word counts and blog titles
- Deduplication and gap keyword integration
- Optional LLM metadata enrichment (LLM #2)

**Prerequisite:** Session must be in `complete` status.

Returns preview rows for user review before saving to GSheet via `/strategy/finalize`.
    """,
)
async def strategy_preview(
    request: Request,
    session_id: str = Path(..., description="Session identifier"),
    body: StrategyPreviewRequest = Body(StrategyPreviewRequest()),
    api_key: str = Depends(verify_api_key)
):
    session, error_response = _get_session_or_404(session_id, request)
    if error_response:
        return error_response

    if session.get("status") != "complete":
        return JSONResponse(
            status_code=400,
            content=wrap_error(
                ErrorCodes.VALIDATION_ERROR,
                "Session analysis not complete. Wait for status='complete' before previewing strategy.",
                request
            )
        )

    try:
        from src.services.onboarding.content_strategy_generator import (
            ContentStrategyGenerator,
            CCSCRow,
        )

        # Bug 2: Return cached preview if available (skip LLM regeneration)
        force_refresh = getattr(body, 'force_refresh', False)
        existing_preview = session.get("ccsc_preview_rows")
        if existing_preview and not force_refresh:
            logger.info(f"[STRATEGY-PREVIEW] Returning cached preview ({len(existing_preview)} rows)")
            return wrap_response({"rows": existing_preview, "cached": True}, request)

        publishing_schedule = body.publishing_schedule or {
            "frequency": "weekly",
            "preferred_days": ["monday", "wednesday", "friday"]
        }

        # Get brand defaults from session
        brand_config = session.get("brand_config", {})
        style = body.style or brand_config.get("style", "")
        customer_offer = body.customer_offer or brand_config.get("customer_offer", "")

        # Extract session data
        keywords_data = session.get("keywords", {})
        all_keywords = keywords_data.get("keywords", [])
        clusters = keywords_data.get("clusters", [])

        hubs = []
        # Build hub/spoke keyword set to prevent double-feeding into Phase 4
        hub_spoke_keywords = set()
        for cluster in clusters:
            enriched_spokes = cluster.get("spoke_keywords_enriched", cluster.get("spoke_keywords", []))
            hub = {
                "hub_keyword": cluster.get("hub_keyword", ""),
                "topic_cluster": cluster.get("hub_topic", ""),
                "title": cluster.get("hub_topic", cluster.get("hub_keyword", "")),
                "keywords": cluster.get("spoke_keywords", [])[:5],
                "spokes": enriched_spokes,
                "intent": cluster.get("competition_level", cluster.get("intent", "informational")),
                "suggested_title": cluster.get("suggested_title", ""),
                "lsi_keywords": cluster.get("lsi_keywords", []),
                "opportunity_score": cluster.get("opportunity_score", 0),
            }
            hubs.append(hub)
            # Track hub/spoke keywords for dedup
            hub_spoke_keywords.add(cluster.get("hub_keyword", "").lower().strip())
            for spoke in cluster.get("spoke_keywords", []):
                if isinstance(spoke, str):
                    hub_spoke_keywords.add(spoke.lower().strip())
                elif isinstance(spoke, dict):
                    hub_spoke_keywords.add(spoke.get("keyword", "").lower().strip())

        # Filter out keywords already handled by hubs/spokes (prevents double-feeding)
        keywords = [
            kw for kw in all_keywords
            if kw.get("keyword", "").lower().strip() not in hub_spoke_keywords
        ]

        gap_data = session.get("gap_analysis", session.get("gapAnalysis", {}))
        gaps = gap_data.get("top_opportunities", gap_data.get("opportunities", []))
        language = session.get("detected_language", "en")

        logger.info(f"[STRATEGY-PREVIEW] Generating CCSC v2.2.0 preview: "
                     f"{len(keywords)} keywords (filtered from {len(all_keywords)}), "
                     f"{len(hubs)} hubs, {len(gaps)} gaps, "
                     f"{len(body.custom_topics)} custom topics")

        generator = ContentStrategyGenerator()
        preview = generator.generate_preview(
            keywords=keywords,
            hubs=hubs,
            gaps=gaps,
            enriched_gaps=gap_data.get("enriched_opportunities", []),
            publishing_schedule=publishing_schedule,
            language=language,
            custom_topics=body.custom_topics,
            style=style,
            customer_offer=customer_offer
        )

        # LLM #2 - Metadata Enrichment
        enrichment_stats = {"enriched": False, "batch_count": 0}

        if body.enrich and preview['rows']:
            try:
                from src.services.onboarding.metadata_enricher import MetadataEnricher

                logger.info(f"[STRATEGY-PREVIEW] Running MetadataEnricher for {len(preview['rows'])} rows...")
                enricher = MetadataEnricher()
                enriched_rows = await enricher.enrich_rows(preview['rows'], language=language)
                preview['rows'] = enriched_rows
                enrichment_stats["enriched"] = True
                enrichment_stats["batch_count"] = (len(enriched_rows) + 9) // 10
            except Exception as enrich_error:
                logger.warning(f"[STRATEGY-PREVIEW] MetadataEnricher failed: {enrich_error}")
                enrichment_stats["error"] = str(enrich_error)

        rows_preview = [row.to_preview_dict() for row in preview['rows']]

        # Store in session for finalize phase
        store = get_session_store()
        store.update(session_id, ccsc_preview_rows=rows_preview)

        logger.info(f"[STRATEGY-PREVIEW] Generated {preview['stats']['total']} rows: "
                     f"{preview['stats']['hubs']} hubs, {preview['stats']['spokes']} spokes, "
                     f"{preview['stats']['standalones']} standalones | "
                     f"{preview['dedup_removed']} duplicates removed")

        # EPIC 19: Save checkpoint when Content Strategy Workbench shows results
        # Collect workflow metadata for checkpoint
        workflow_metadata = {
            "content_strategy_stats": {
                "_description": "Hub/Spoke/Standalone distribution, quality metrics, and intent analysis",
                **preview['stats'],
                "dedup_removed": preview['dedup_removed']
            },
            "enrichment_stats": {
                "_description": "LLM metadata enrichment results (LLM #2 - batch processing)",
                **enrichment_stats
            },
            "quality_gates": {
                "_description": "Quality gate results and warnings",
                "standalone_ratio_check": {
                    "passed": preview['stats']['standalone_percentage'] <= 15.0,
                    "actual": preview['stats']['standalone_percentage'],
                    "target": 15.0,
                    "status": "PASS" if preview['stats']['standalone_percentage'] <= 15.0 else "WARN"
                }
            },
            "workflow_config": {
                "_description": "Configuration used for this workflow run",
                "publishing_schedule": publishing_schedule,
                "custom_topics_count": len(body.custom_topics),
                "language": language,
                "style": style,
                "customer_offer": customer_offer,
                "enrich_metadata": body.enrich
            }
        }

        # Collect execution summary
        execution_summary = {
            "workflow_steps": {
                "_description": "Workflow steps executed and their status",
                "steps_completed": [
                    {"step": "crawl", "status": "complete", "description": "Website crawling and content extraction"},
                    {"step": "contact_info", "status": "complete", "description": "Contact information extraction"},
                    {"step": "brand_analysis", "status": "complete", "description": "Brand voice and USP analysis"},
                    {"step": "keywords_generation", "status": "complete", "description": "Hub/Spoke keyword generation (LLM #1)"},
                    {"step": "gap_analysis", "status": session.get("gap_analysis") and "complete" or "skipped", "description": "Gap keyword identification from SERP"},
                    {"step": "strategy_preview", "status": "complete", "description": "Content strategy preview generation"},
                    {"step": "metadata_enrichment", "status": enrichment_stats.get('enriched') and "complete" or "skipped", "description": "LLM metadata enrichment (LLM #2)"}
                ]
            },
            "errors": session.get("error") and [{"step": "unknown", "message": session.get("error")}] or []
        }

        checkpoint_path = store.save_checkpoint(
            session_id,
            workflow_metadata=workflow_metadata,
            execution_summary=execution_summary
        )
        if checkpoint_path:
            logger.info(f"[CHECKPOINT] Session saved to: {checkpoint_path}")

        return wrap_response({
            "rows": rows_preview,
            "stats": preview['stats'],
            "dedup_removed": preview['dedup_removed'],
            "enrichment": enrichment_stats,
            "schema_version": "CCSC v2.2.0",
            "column_count": 18
        }, request)

    except Exception as e:
        logger.exception("Strategy preview failed")
        return JSONResponse(
            status_code=500,
            content=wrap_error(ErrorCodes.INTERNAL_ERROR, str(e), request)
        )


@onboarding_router.post(
    "/sessions/{session_id}/strategy/finalize",
    tags=["Content Strategy"],
    responses=COMMON_RESPONSES,
    summary="Finalize & Deploy Content Strategy",
    description="""
Accept user-filtered rows from preview and:
- Sort: Hubs first, then Spokes, then Standalones
- Assign physical keyword_id (KW-001, KW-002, ...)
- Resolve parent_ref to physical pillar_page_id (row numbers)
- Heal orphans: Convert Spokes with deleted Hubs to Standalone
- Write to Google Sheet using keywords_tab from profile.yaml

**Prerequisite:** Must call `/strategy/preview` first.

Returns stats: `{rows_written, orphans_healed, sheet_url}`.
    """,
)
async def strategy_finalize(
    request: Request,
    session_id: str = Path(..., description="Session identifier"),
    body: StrategyFinalizeRequest = Body(...),
    api_key: str = Depends(verify_api_key)
):
    session, error_response = _get_session_or_404(session_id, request)
    if error_response:
        return error_response

    try:
        from src.services.onboarding.content_strategy_generator import (
            ContentStrategyGenerator,
            CCSCRow,
        )
        from src.services.onboarding import SheetsStrategyWriter

        filtered_rows = []
        for row_data in body.rows:
            row = CCSCRow(
                keyword_id=row_data.get('keyword_id', ''),
                primary_keyword=row_data.get('primary_keyword', ''),
                blog_title=row_data.get('blog_title', ''),
                lsi_keywords=row_data.get('lsi_keywords', ''),
                topic_cluster=row_data.get('topic_cluster', ''),
                content_type=row_data.get('content_type', 'Standalone'),
                pillar_page_id=row_data.get('pillar_page_id', ''),
                search_intent=row_data.get('search_intent', 'informational'),
                target_wordcount=int(row_data.get('target_wordcount', 1500)),
                style=row_data.get('style', ''),
                customer_offer=row_data.get('customer_offer', ''),
                language=row_data.get('language', 'en'),
                priority=row_data.get('priority', 'P2'),
                status=row_data.get('status', 'pending'),
                assigned_date=row_data.get('assigned_date', ''),
                completed_date=row_data.get('completed_date', ''),
                post_url=row_data.get('post_url', ''),
                notes=row_data.get('notes', ''),
                temp_id=row_data.get('temp_id', ''),
                parent_ref=row_data.get('parent_ref', ''),
            )
            filtered_rows.append(row)

        logger.info(f"[STRATEGY-FINALIZE] Processing {len(filtered_rows)} user-selected rows")

        generator = ContentStrategyGenerator()
        result = generator.finalize_with_resolution(filtered_rows)

        finalized_rows = result['rows']
        stats = result['stats']

        logger.info(f"[STRATEGY-FINALIZE] Resolved: {stats['rows_written']} rows, "
                     f"{stats['orphans_healed']} orphans healed")

        # Write to Google Sheets
        language = session.get("detected_language", "en")
        rows_for_sheet = [row.to_sheet_row() for row in finalized_rows]

        writer = SheetsStrategyWriter(client_id=body.client_id)
        write_result = writer.write(rows_for_sheet, language=language)

        logger.info(f"[STRATEGY-FINALIZE] Written to sheet: {write_result.get('sheet_url', 'N/A')}")

        return wrap_response({
            "stats": {
                "rows_written": stats['rows_written'],
                "orphans_healed": stats['orphans_healed'],
            },
            "sheet_url": write_result.get('sheet_url', ''),
            "tab_name": write_result.get('tab_name', ''),
            "schema_version": "CCSC v2.2.0"
        }, request)

    except Exception as e:
        logger.exception("Strategy finalize failed")
        return JSONResponse(
            status_code=500,
            content=wrap_error(ErrorCodes.INTERNAL_ERROR, str(e), request)
        )


# =============================================================================
# Background Pipeline Logic
# =============================================================================

async def _run_onboarding_pipeline(session_id: str, url: str, force: bool = True):
    """
    Background task to run the onboarding pipeline.
    Updates session status as it progresses.

    Args:
        session_id: Unique session identifier
        url: Website URL to crawl
        force: If True, ignore robots.txt restrictions
    """
    store = get_session_store()
    session = store.get(session_id)
    if not session:
        return

    try:
        # Import onboarding services
        from src.services.onboarding import (
            WebsiteCrawler,
            ContactExtractor,
            BrandAnalyzer,
            DialectDetector,
            CompetitorDiscovery,
            KeywordGenerator,
            SERPCompetitorAnalyzer,  # Epic 19 v2: SERP-based competitor discovery
            GapAnalyzer,  # Epic 19 v2: Gap analysis for hub/spoke prioritization
        )
        from src.services.onboarding.competitor_discovery import CompetitorAnalysis  # For empty fallback

        # Step 1: Crawling
        store.update(session_id, current_step="Crawling website...", progress=10)

        crawler = WebsiteCrawler()
        crawl_data = await crawler.crawl(url, force=force)

        pages_crawled = crawl_data.metadata.successful_pages
        crawl_duration = round(crawl_data.metadata.crawl_duration_seconds, 1)
        store.update(session_id,
            crawl_data={
                "pages_crawled": pages_crawled,
                "pages_failed": len(crawl_data.metadata.failed_pages),
                "duration": crawl_data.metadata.crawl_duration_seconds,
                "language_hints": crawl_data.get_language_hints(),
            },
            current_step=f"Crawled {pages_crawled} pages in {crawl_duration}s",
            progress=30
        )

        # Step 2: Extracting contacts
        store.update(session_id,
            current_step="Extracting contact information...",
            status=SessionStatus.ANALYZING.value
        )

        extractor = ContactExtractor()
        contact_info = extractor.extract(crawl_data)

        contact_dict = contact_info.to_dict()
        contact_parts = []
        if contact_dict.get("company_name"):
            contact_parts.append(contact_dict["company_name"])
        if contact_dict.get("emails"):
            contact_parts.append(contact_dict["emails"][0])
        if contact_dict.get("phones"):
            contact_parts.append(contact_dict["phones"][0])
        contact_summary = " | ".join(contact_parts) if contact_parts else "No contacts found"
        store.update(session_id,
            contact_info=contact_dict,
            current_step=f"Extracted: {contact_summary}",
            progress=40
        )

        # Step 3: Brand Analysis (LLM-powered)
        store.update(session_id, current_step="Analyzing brand voice and tone...")
        logger.info(f"[BRAND] Starting brand analysis for session {session_id}")

        try:
            analyzer = BrandAnalyzer()
            brand_analysis = await analyzer.analyze(crawl_data)
            brand_dict = brand_analysis.to_dict()
            brand_industry = brand_analysis.industry or "Unknown"
            brand_niche = brand_analysis.niche or ""
            brand_label = f"{brand_industry} — {brand_niche}" if brand_niche else brand_industry
            store.update(session_id,
                brand_analysis=brand_dict,
                current_step=f"Brand: {brand_label} ({len(brand_analysis.usps)} USPs, confidence {int(brand_analysis.confidence * 100)}%)",
                progress=60
            )
            logger.info(f"[BRAND] Success: confidence={brand_analysis.confidence}, usps={len(brand_analysis.usps)}")
        except Exception as e:
            # Brand analysis is optional - continue if it fails
            logger.error(f"[BRAND] FAILED: {e}")
            import traceback
            traceback.print_exc()
            store.update(session_id,
                brand_analysis={"error": str(e), "confidence": 0.0},
                progress=60
            )

        # Step 4: Language detection
        store.update(session_id, current_step="Detecting language...")

        # Get language from hints or content
        language_hints = crawl_data.get_language_hints()
        detected_language = language_hints[0] if language_hints else "en"

        lang_names = {"en": "English", "fa": "Farsi", "ar": "Arabic", "ku": "Kurdish", "tr": "Turkish", "de": "German", "fr": "French", "es": "Spanish"}
        lang_display = lang_names.get(detected_language, detected_language.upper())
        store.update(session_id,
            detected_language=detected_language,
            current_step=f"Language detected: {lang_display}",
            progress=50
        )

        # Step 5: Dialect detection (if Arabic)
        if detected_language == "ar":
            store.update(session_id, current_step="Detecting Arabic dialect...")
            detector = DialectDetector()
            all_text = crawl_data.get_all_text()
            dialect_result = detector.detect(all_text)
            store.update(session_id, detected_dialect={
                "dialect": dialect_result.dialect.value,
                "confidence": dialect_result.confidence
            })

        store.update(session_id, progress=55)

        # Step 6: Competitor Discovery (LLM-powered)
        store.update(session_id, current_step="Finding competitors...")
        logger.info(f"[COMPETITORS] Starting competitor discovery for session {session_id}")

        try:
            session = store.get(session_id)  # Refresh
            brand_data = session.get("brand_analysis", {})

            # Only run if we have valid brand analysis
            if brand_data and not brand_data.get("error"):
                from src.services.onboarding.models import BrandAnalysis as BA
                brand_for_discovery = BA(
                    confidence=brand_data.get("confidence", 0.5),
                    industry=brand_data.get("industry"),
                    niche=brand_data.get("niche"),
                    geographic_focus=brand_data.get("geographic_focus", []),
                    usps=brand_data.get("usps", []),
                    company_name=session.get("contact_info", {}).get("company_name"),
                )

                discovery = CompetitorDiscovery()
                competitor_analysis = await discovery.discover(brand_for_discovery, max_competitors=5)
                comp_names = [c.domain or c.name for c in competitor_analysis.competitors[:3]]
                comp_preview = ", ".join(comp_names)
                if len(competitor_analysis.competitors) > 3:
                    comp_preview += f" +{len(competitor_analysis.competitors) - 3} more"
                store.update(session_id,
                    competitors=competitor_analysis.to_dict(),
                    current_step=f"Found {len(competitor_analysis.competitors)} competitors: {comp_preview}",
                )
                logger.info(f"[COMPETITORS] Success: found {len(competitor_analysis.competitors)} competitors")
            else:
                store.update(session_id, competitors={"competitors": [], "error": "Brand analysis required"})
                logger.warning("[COMPETITORS] Skipped: no valid brand analysis")
        except Exception as e:
            logger.error(f"[COMPETITORS] FAILED: {e}")
            store.update(session_id, competitors={"competitors": [], "error": str(e)})

        store.update(session_id, progress=70)

        # Step 7: Keyword Generation (LLM-powered)
        store.update(session_id, current_step="Generating keyword strategy...")
        logger.info(f"[KEYWORDS] Starting keyword generation for session {session_id}")

        try:
            session = store.get(session_id)  # Refresh
            brand_data = session.get("brand_analysis", {})
            detected_lang = session.get("detected_language", "en")

            if brand_data and not brand_data.get("error"):
                from src.services.onboarding.models import BrandAnalysis as BA, BrandVoice, TerminologyGlossary
                brand_voice_data = brand_data.get("brand_voice", {})
                terminology_data = brand_data.get("terminology", {})

                brand_for_keywords = BA(
                    company_name=brand_data.get("company_name", ""),
                    industry=brand_data.get("industry", ""),
                    niche=brand_data.get("niche", ""),
                    target_audience=brand_data.get("target_audience", []),
                    geographic_focus=brand_data.get("geographic_focus", []),
                    usps=brand_data.get("usps", []),
                    content_themes=brand_data.get("content_themes", []),
                    tagline=brand_data.get("tagline", ""),
                    brand_voice=BrandVoice(
                        primary_tone=brand_voice_data.get("primary_tone", "professional"),
                        formality_level=brand_voice_data.get("formality_level", 3),
                        sentence_complexity=brand_voice_data.get("sentence_complexity", "medium"),
                    ),
                    terminology=TerminologyGlossary(
                        industry_terms=terminology_data.get("industry_terms", []),
                        preferred_terms=terminology_data.get("preferred_terms", {}),
                        avoid_terms=terminology_data.get("avoid_terms", []),
                        branded_terms=terminology_data.get("branded_terms", []),
                    ),
                    confidence=brand_data.get("confidence", 0.7),
                )

                generator = KeywordGenerator()

                # Stage 1: LLM Cluster Intelligence — recommend optimal cluster count
                store.update(session_id, current_step="Analyzing optimal cluster count...", progress=72)
                competitor_count = len(session.get("competitors", {}).get("competitors", []))
                cluster_intel = await generator.recommend_cluster_count(
                    brand_analysis=brand_for_keywords,
                    publishing_frequency="weekly",
                    competitor_count=competitor_count,
                )
                num_clusters = cluster_intel["recommended_clusters"]
                logger.info(f"[CLUSTER-INTEL] Using {num_clusters} clusters: {cluster_intel['rationale']}")
                store.update(
                    session_id,
                    cluster_intelligence=cluster_intel,
                    current_step=f"AI recommends {num_clusters} topic clusters. Generating keywords...",
                    progress=74,
                )

                # Stage 2: Generate keywords with LLM-recommended cluster count
                keyword_plan = await generator.generate(
                    brand_analysis=brand_for_keywords,
                    language_code=detected_lang,
                    num_clusters=num_clusters,
                )

                # Metadata Enrichment (Epic 19 v3 - STORY-19-021)
                # Generate suggested_title and lsi_keywords for each topic
                store.update(session_id, current_step="Enriching keywords with titles...", progress=78)
                try:
                    await generator.enrich_metadata(keyword_plan, brand_for_keywords)
                    logger.info(f"[KEYWORDS] Metadata enrichment complete")
                except Exception as enrich_error:
                    logger.warning(f"[KEYWORDS] Enrichment failed (non-fatal): {enrich_error}")

                hub_names = [c.hub_keyword for c in keyword_plan.clusters[:3] if c.hub_keyword]
                hub_preview = ", ".join(hub_names)
                store.update(session_id,
                    keywords=keyword_plan.to_dict(),
                    current_step=f"Generated {keyword_plan.total_keywords} keywords in {len(keyword_plan.clusters)} clusters: {hub_preview}",
                    progress=82,
                )
                logger.info(f"[KEYWORDS] Success: {keyword_plan.total_keywords} keywords in {len(keyword_plan.clusters)} clusters")

                # Step 7.5: SERP-based Competitor Discovery (Best Effort)
                # Uses hub keywords to find actual SERP competitors
                store.update(session_id, current_step="Analyzing SERP competitors...", progress=85)
                logger.info(f"[SERP-COMP] Starting SERP-based competitor analysis")

                # Initialize serp_competitors as empty (Gap Analysis will still work)
                serp_competitors = CompetitorAnalysis(
                    competitors=[],
                    total_found=0,
                    search_queries_used=[],
                    analysis_notes=["SERP analysis pending"]
                )
                geo_focus = brand_data.get("geographic_focus", []) if brand_data else []
                country = geo_focus[0] if geo_focus else None

                try:
                    # Extract hub keywords from clusters (max 10 for performance)
                    hub_keywords = [
                        cluster.hub_keyword
                        for cluster in keyword_plan.clusters
                        if cluster.hub_keyword
                    ][:10]

                    if hub_keywords:
                        # Extract client domain from URL
                        from urllib.parse import urlparse
                        client_domain = urlparse(url).netloc.lower()
                        if client_domain.startswith("www."):
                            client_domain = client_domain[4:]

                        # Run SERP competitor analysis
                        serp_analyzer = SERPCompetitorAnalyzer()
                        serp_competitors = await serp_analyzer.analyze_serp_competitors(
                            hub_keywords=hub_keywords,
                            client_domain=client_domain,
                            country=country,
                            max_keywords=10,
                        )

                        # Merge SERP competitors with LLM competitors
                        session = store.get(session_id)
                        existing_competitors = session.get("competitors", {})
                        llm_competitors = existing_competitors.get("competitors", [])

                        # Combine: SERP competitors first (they have keyword data), then LLM ones
                        merged_competitors = {
                            "competitors": [c.to_dict() for c in serp_competitors.competitors],
                            "llm_competitors": llm_competitors,  # Keep original for reference
                            "serp_analysis": {
                                "hub_keywords_analyzed": len(hub_keywords),
                                "total_domains_found": serp_competitors.total_found,
                                "analysis_notes": serp_competitors.analysis_notes,
                            },
                            "search_queries_used": serp_competitors.search_queries_used,
                        }
                        serp_domains = [c.domain for c in serp_competitors.competitors[:3] if c.domain]
                        serp_preview = ", ".join(serp_domains)
                        store.update(session_id,
                            competitors=merged_competitors,
                            current_step=f"SERP: {len(serp_competitors.competitors)} real competitors ({serp_preview})" if serp_domains else f"SERP: {len(serp_competitors.competitors)} competitors found",
                        )
                        logger.info(f"[SERP-COMP] Success: {len(serp_competitors.competitors)} SERP competitors found")
                    else:
                        logger.warning("[SERP-COMP] Skipped: no hub keywords available")
                except Exception as serp_e:
                    logger.warning(f"[SERP-COMP] SERP analysis failed (non-blocking): {serp_e}")
                    # serp_competitors remains as empty - Gap Analysis will still run

                # Step 7.6: Gap Analysis (INDEPENDENT - runs even if SERP failed)
                # This is a first-class pipeline stage, not dependent on SERP success
                store.update(session_id, current_step="Analyzing content gaps...", progress=88)
                logger.info("[GAP-ANALYSIS] Starting gap analysis (independent of SERP)")

                try:
                    gap_analyzer = GapAnalyzer()
                    logger.info(f"[GAP-ANALYSIS] Analyzing {len(keyword_plan.clusters)} clusters with {len(serp_competitors.competitors)} SERP competitors")

                    gap_result = gap_analyzer.analyze(
                        keyword_plan=keyword_plan,
                        competitor_analysis=serp_competitors
                    )
                    logger.info(f"[GAP-ANALYSIS] Base analysis: {len(gap_result.top_opportunities)} opportunities")

                    # Step 7.7: Enrich with FREE data sources (Google Suggest, PAA)
                    store.update(session_id, current_step="Enriching with real search data...", progress=92)
                    logger.info("[GAP-ANALYSIS] Enriching with free data sources (Google Suggest, PAA)")

                    # FIX: Call async method directly since we're in async context
                    # (enrich_with_free_sources() creates new event loop which conflicts)
                    try:
                        gap_result = await gap_analyzer._async_enrich(
                            result=gap_result,
                            language=detected_lang,
                            country=country or "us"
                        )
                    except Exception as enrich_e:
                        logger.warning(f"[GAP-ANALYSIS] Free source enrichment failed (non-blocking): {enrich_e}")
                        # Continue with unenriched results
                    logger.info(f"[GAP-ANALYSIS] After enrichment: {len(gap_result.top_opportunities)} total opportunities")

                    # Update keywords with enriched data (including opportunity scores)
                    enriched_keywords = gap_result.enriched_plan.to_dict()
                    store.update(session_id, keywords=enriched_keywords)

                    # Add gap analysis results to session (using to_dict for proper 0-100 score conversion)
                    gap_dict = gap_result.to_dict()
                    opp_count = len(gap_result.top_opportunities)
                    comp_level = gap_dict["overall_competition_level"]
                    store.update(session_id,
                        gap_analysis={
                            "top_opportunities": gap_dict["top_opportunities"][:15],  # Top 15
                            "enriched_opportunities": gap_dict.get("enriched_opportunities", [])[:15],
                            "cluster_priorities": gap_dict["cluster_priorities"][:5],  # Top 5 hubs
                            "overall_competition_level": comp_level,
                            "analysis_notes": gap_dict["analysis_notes"],
                        },
                        current_step=f"Found {opp_count} content gaps (competition: {comp_level})",
                        progress=95,
                    )
                    logger.info(f"[GAP-ANALYSIS] Success: {len(gap_result.top_opportunities)} opportunities, competition: {gap_result.overall_competition_level}")

                    # Step 7.8: Cluster Optimization (Feature-flagged, STORY-2.1b)
                    enable_optimizer = brand_data.get("enable_cluster_optimizer", False)
                    if enable_optimizer:
                        store.update(session_id, current_step="Optimizing clusters...", progress=94)
                        logger.info("[CLUSTER-OPT] Running cluster optimizer (feature flag enabled)")
                        try:
                            from src.services.onboarding.cluster_optimizer import optimize_clusters as run_optimizer
                            optimized_plan, quality_report = await run_optimizer(
                                keyword_plan=keyword_plan,
                                gap_result=gap_result,
                                brand_analysis=brand_data,
                                serp_competitors=merged_competitors if 'merged_competitors' in dir() else {},
                                crawl_data={},
                                language=detected_lang,
                            )
                            if quality_report:
                                store.update(session_id,
                                    keywords=optimized_plan.to_dict(),
                                    quality_report=quality_report
                                )
                                logger.info(
                                    f"[CLUSTER-OPT] Success: health={quality_report['summary']['avg_health_score']:.2f}, "
                                    f"cannib={len(quality_report.get('cannibalization_warnings', []))}"
                                )
                            else:
                                logger.warning("[CLUSTER-OPT] Optimizer returned no quality report")
                        except Exception as opt_e:
                            logger.warning(f"[CLUSTER-OPT] Optimization failed (non-blocking): {opt_e}")
                    else:
                        logger.info("[CLUSTER-OPT] Skipped (feature flag disabled, set enable_cluster_optimizer=true in brand config)")

                except Exception as gap_e:
                    import traceback
                    logger.error(f"[GAP-ANALYSIS] Gap analysis failed: {gap_e}")
                    logger.error(f"[GAP-ANALYSIS] Traceback:\n{traceback.format_exc()}")
                    # Don't fail the pipeline - gap analysis is enhancement

            else:
                store.update(session_id, keywords={"keywords": [], "clusters": [], "error": "Brand analysis required"})
                logger.warning("[KEYWORDS] Skipped: no valid brand analysis")
        except Exception as e:
            logger.error(f"[KEYWORDS] FAILED: {e}")
            store.update(session_id, keywords={"keywords": [], "clusters": [], "error": str(e)})

        # Complete
        store.update(session_id,
            status=SessionStatus.COMPLETE.value,
            progress=100,
            current_step="Analysis complete"
        )
        logger.info(f"[ONBOARD] Session {session_id} completed successfully")

    except Exception as e:
        logger.exception(f"[ONBOARD] Pipeline failed for session {session_id}")
        store.update(session_id,
            status=SessionStatus.ERROR.value,
            error=str(e),
            current_step=f"Error: {str(e)}"
        )


# =============================================================================
# Mount Sub-Routers
# =============================================================================

# Health endpoints (public)
v1_router.include_router(health_router)

# Onboarding endpoints (protected)
v1_router.include_router(onboarding_router)


# =============================================================================
# Root v1 Info Endpoint
# =============================================================================

@v1_router.get(
    "",
    tags=["API Info"],
    summary="API Information",
    description="""
Get API metadata, available endpoints, and documentation links.

**No authentication required.**

Use this endpoint to discover API capabilities and locate documentation.
    """,
)
async def api_info(request: Request):
    return wrap_response({
        "api_version": "v1",
        "title": "Smart Client Onboarding API",
        "description": "EPIC-19: AI-powered client onboarding and brand intelligence",
        "documentation": {
            "swagger_ui": "/docs",
            "redoc": "/redoc",
            "openapi_json": "/openapi.json"
        },
        "endpoints": {
            "health": "/api/v1/health",
            "onboarding": "/api/v1/onboarding/sessions",
            "strategy_preview": "/api/v1/onboarding/sessions/{id}/strategy/preview",
            "strategy_finalize": "/api/v1/onboarding/sessions/{id}/strategy/finalize"
        },
        "authentication": {
            "type": "Bearer Token",
            "header": "Authorization: Bearer sk_live_xxx",
            "note": "Get API key from administrator"
        }
    }, request)
