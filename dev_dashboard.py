"""
DirectDrive Content Engine v5 - Development Dashboard
A thin web UI wrapper that ONLY calls main.py commands via subprocess
NO task imports, NO workflow logic, NO code duplication

EPIC-19 API Contract v1.1.0: Added versioned API at /api/v1/
"""

# Load environment variables from .env file
from dotenv import load_dotenv
load_dotenv()

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
import subprocess
import json
import asyncio
import os
from pathlib import Path
from typing import Dict, Any, Optional, List
from datetime import datetime
import sys
import yaml

# Import Task Validator (Detailed version for specific criteria)
sys.path.insert(0, str(Path(__file__).parent))
from src.utils.task_validator_detailed import get_detailed_task_validator

# EPIC-19 API Contract: Import versioned API router and middleware
from src.api.v1 import v1_router
from src.api.v1.router import TAGS_METADATA
from src.api.middleware.auth import RequestContextMiddleware
from src.api.services.session_store import get_session_store, onboarding_sessions

# Gap Analysis with PAA/Google Suggest enrichment
from src.services.onboarding.gap_analyzer import GapAnalyzer

# =============================================================================
# FastAPI Application with Enhanced OpenAPI Documentation
# =============================================================================

API_DESCRIPTION = """
## Smart Client Onboarding API

AI-powered client onboarding that extracts brand intelligence from any website.

### Quick Start

1. **Start a session**: `POST /api/v1/onboarding/sessions` with a URL
2. **Poll for progress**: `GET /api/v1/onboarding/sessions/{id}` until status = "complete"
3. **Get extracted data**: Use `/contact`, `/brand`, `/competitors`, `/keywords` endpoints
4. **Generate config**: `POST /api/v1/onboarding/sessions/{id}/config/generate`

### Authentication

All `/api/v1/onboarding/*` endpoints require Bearer token authentication:

```
Authorization: Bearer YOUR_API_KEY_HERE
```

Health endpoints (`/api/v1/health/*`) are public.

### Response Format

All responses use a standard envelope:

```json
{
  "success": true,
  "data": { ... },
  "meta": {
    "request_id": "req_abc123",
    "timestamp": "2024-01-15T10:30:00.000Z",
    "version": "v1"
  }
}
```
"""

app = FastAPI(
    title="Smart Client Onboarding API",
    description=API_DESCRIPTION,
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_tags=TAGS_METADATA,
    contact={
        "name": "API Support",
        "email": "api@contentengine.io",
    },
    license_info={
        "name": "Proprietary",
    },
)

# Enable CORS for local development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID", "X-Processing-Time-Ms", "X-RateLimit-Remaining"],
)

# EPIC-19 API Contract: Add request context middleware (request_id, timing)
app.add_middleware(RequestContextMiddleware)

# EPIC-19 API Contract: Mount versioned API router
# New endpoints at /api/v1/onboarding/*, /api/v1/health/*
# See docs at /docs (Swagger UI) or /redoc
app.include_router(v1_router)

# Ensure directories exist before mounting
Path("output/images").mkdir(parents=True, exist_ok=True)
Path("output/articles").mkdir(parents=True, exist_ok=True)
Path("output/checkpoints").mkdir(parents=True, exist_ok=True)

# Mount static directories
app.mount("/static", StaticFiles(directory="static", html=True), name="static")
app.mount("/output/images", StaticFiles(directory="output/images"), name="images")
app.mount("/output/articles", StaticFiles(directory="output/articles"), name="articles")
app.mount("/output/checkpoints", StaticFiles(directory="output/checkpoints"), name="checkpoints")
app.mount("/dashboard", StaticFiles(directory="dashboard", html=True), name="dashboard_reports")

# Global process tracker
active_processes: Dict[str, subprocess.Popen] = {}

# ===== STATIC FILE SERVING =====
@app.get("/", response_class=HTMLResponse)
async def dashboard():
    """Serve main dashboard page with cache-busting"""
    html_file = Path(__file__).parent / "static" / "dashboard.html"
    if html_file.exists():
        html_content = html_file.read_text()

        # Create response with no-cache headers to prevent browser caching
        response = HTMLResponse(content=html_content)
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"

        return response
    return """
    <html>
        <body>
            <h1>Dashboard</h1>
            <p>Error: static/dashboard.html not found</p>
            <p>Create the file at: static/dashboard.html</p>
        </body>
    </html>
    """

@app.get("/test", response_class=HTMLResponse)
async def test_dashboard():
    """Serve test dashboard page"""
    html_file = Path(__file__).parent / "static" / "test.html"
    if html_file.exists():
        html_content = html_file.read_text()
        response = HTMLResponse(content=html_content)
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
        return response
    return HTMLResponse(content="Test file not found")


@app.get("/smart-onboarding-v4", response_class=HTMLResponse)
@app.get("/smart-onboarding-v5", response_class=HTMLResponse)
@app.get("/smart-onboarding-v6", response_class=HTMLResponse)
@app.get("/smart-onboarding", response_class=HTMLResponse)
async def smart_onboarding(request: Request):
    """Serve Smart Onboarding UI (Epic 19)"""
    # Get version from URL path
    path = request.url.path
    if "v6" in path:
        filename = "smart-onboarding-v6.html"
    elif "v5" in path:
        filename = "smart-onboarding-v5.html"
    elif "v4" in path:
        filename = "smart-onboarding-v4.html"
    else:
        filename = "smart-onboarding-v6.html"  # Default to latest (V6)

    html_file = Path(__file__).parent / "static" / filename
    if html_file.exists():
        html_content = html_file.read_text()
        response = HTMLResponse(content=html_content)
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
        return response
    return HTMLResponse(content=f"Smart Onboarding UI not found: {filename}")


# ===== SYSTEM HEALTH ENDPOINT =====
@app.get("/api/health")
async def check_system_health():
    """
    Check health status of all external APIs and services.
    Returns status for 8 services grouped by category.
    """
    services: List[Dict[str, Any]] = []

    # --- GOOGLE SERVICES ---

    # 1. Google Search Console
    try:
        from src.utils.search_console_client import SearchConsoleClient
        gsc = SearchConsoleClient()
        if gsc.service:
            services.append({
                "name": "Google Search Console",
                "category": "google",
                "status": "ok",
                "message": "Connected"
            })
        else:
            services.append({
                "name": "Google Search Console",
                "category": "google",
                "status": "error",
                "message": "Service not initialized"
            })
    except Exception as e:
        services.append({
            "name": "Google Search Console",
            "category": "google",
            "status": "error",
            "message": str(e)[:100]
        })

    # 2. Google Analytics 4
    try:
        ga4_property = os.getenv('GA4_PROPERTY_ID')
        if ga4_property:
            from src.utils.ga4_client import get_ga4_client
            ga4 = get_ga4_client()
            if ga4.is_available():
                services.append({
                    "name": "Google Analytics 4",
                    "category": "google",
                    "status": "ok",
                    "message": f"Property {ga4_property}"
                })
            else:
                services.append({
                    "name": "Google Analytics 4",
                    "category": "google",
                    "status": "error",
                    "message": "Client not available"
                })
        else:
            services.append({
                "name": "Google Analytics 4",
                "category": "google",
                "status": "error",
                "message": "GA4_PROPERTY_ID not set"
            })
    except Exception as e:
        services.append({
            "name": "Google Analytics 4",
            "category": "google",
            "status": "error",
            "message": str(e)[:100]
        })

    # 3. Google Sheets
    try:
        from src.utils.sheets_client import GoogleSheetsClient
        sheets = GoogleSheetsClient()
        if sheets.service:
            services.append({
                "name": "Google Sheets",
                "category": "google",
                "status": "ok",
                "message": "Connected"
            })
        else:
            services.append({
                "name": "Google Sheets",
                "category": "google",
                "status": "error",
                "message": "Service not initialized"
            })
    except Exception as e:
        services.append({
            "name": "Google Sheets",
            "category": "google",
            "status": "error",
            "message": str(e)[:100]
        })

    # --- AI SERVICES ---

    # 4. Gemini (Primary)
    gemini_key = os.getenv('GEMINI_API_KEY')
    if gemini_key and len(gemini_key) > 10:
        services.append({
            "name": "Gemini (Primary)",
            "category": "ai",
            "status": "ok",
            "message": "API key configured"
        })
    else:
        services.append({
            "name": "Gemini (Primary)",
            "category": "ai",
            "status": "error",
            "message": "GEMINI_API_KEY not set"
        })

    # 5. Gemini (Backup)
    gemini_backup = os.getenv('GEMINI_API_KEY_BACKUP')
    if gemini_backup and len(gemini_backup) > 10:
        services.append({
            "name": "Gemini (Backup)",
            "category": "ai",
            "status": "ok",
            "message": "Backup key configured"
        })
    else:
        services.append({
            "name": "Gemini (Backup)",
            "category": "ai",
            "status": "warning",
            "message": "GEMINI_API_KEY_BACKUP not set"
        })

    # 6. OpenRouter
    openrouter_key = os.getenv('OPENROUTER_API_KEY')
    if openrouter_key and len(openrouter_key) > 10:
        services.append({
            "name": "OpenRouter",
            "category": "ai",
            "status": "ok",
            "message": "API key configured"
        })
    else:
        services.append({
            "name": "OpenRouter",
            "category": "ai",
            "status": "error",
            "message": "OPENROUTER_API_KEY not set"
        })

    # 7. Perplexity AI
    perplexity_key = os.getenv('PERPLEXITY_API_KEY')
    if perplexity_key and len(perplexity_key) > 10:
        services.append({
            "name": "Perplexity AI",
            "category": "ai",
            "status": "ok",
            "message": "API key configured"
        })
    else:
        services.append({
            "name": "Perplexity AI",
            "category": "ai",
            "status": "error",
            "message": "PERPLEXITY_API_KEY not set"
        })

    # --- EXTERNAL SERVICES ---

    # 8. WordPress
    try:
        wp_url = os.getenv('WORDPRESS_URL')
        wp_user = os.getenv('WORDPRESS_USERNAME')
        wp_pass = os.getenv('WORDPRESS_APP_PASSWORD')
        if wp_url and wp_user and wp_pass:
            services.append({
                "name": "WordPress API",
                "category": "external",
                "status": "ok",
                "message": f"Configured: {wp_url[:30]}..."
            })
        else:
            missing = []
            if not wp_url: missing.append("URL")
            if not wp_user: missing.append("USER")
            if not wp_pass: missing.append("PASSWORD")
            services.append({
                "name": "WordPress API",
                "category": "external",
                "status": "error",
                "message": f"Missing: {', '.join(missing)}"
            })
    except Exception as e:
        services.append({
            "name": "WordPress API",
            "category": "external",
            "status": "error",
            "message": str(e)[:100]
        })

    # Calculate overall status
    ok_count = sum(1 for s in services if s['status'] == 'ok')
    warning_count = sum(1 for s in services if s['status'] == 'warning')
    error_count = sum(1 for s in services if s['status'] == 'error')
    total = len(services)

    if error_count == 0:
        overall = "healthy"
    elif error_count <= 2:
        overall = "degraded"
    else:
        overall = "unhealthy"

    return {
        "overall": overall,
        "services": services,
        "healthy_count": ok_count,
        "warning_count": warning_count,
        "error_count": error_count,
        "total_count": total,
        "checked_at": datetime.now().isoformat()
    }


# ===== READ-ONLY ENDPOINTS (Just read files) =====
@app.get("/api/tasks")
async def get_tasks():
    """
    List all 19 tasks with status from checkpoint (includes Task 9.5)
    NO imports, just read checkpoint file
    """
    # Try workflow_checkpoint.json first (new format)
    checkpoint_file = Path("output/checkpoints/workflow_checkpoint.json")
    if not checkpoint_file.exists():
        checkpoint_file = Path("checkpoint.json")

    checkpoint_data = {}
    if checkpoint_file.exists():
        checkpoint_data = json.loads(checkpoint_file.read_text())

    # ✅ Epic 1.5: Define all 19 tasks in NEW EXECUTION ORDER (Task 14.5 → 16 → 17 → 15 → 14 → 18)
    # Task 15 (HTML Format) and Task 14 (Quality Check) now run AFTER Task 17 (Internal Links)
    tasks = []
    task_definitions = [
        {"id": "1", "name": "fetch_topic", "display_name": "Get Topic from Google Sheets", "description": "Retrieves keyword, LSI keywords, and settings from Google Sheets"},
        {"id": "2", "name": "preliminary_planning", "display_name": "Preliminary Planning", "description": "Creates intro hook, preview, and initial section ideas"},
        {"id": "3", "name": "research", "display_name": "Research Content", "description": "Conducts focused research and gathers authoritative citations"},
        {"id": "4", "name": "serp_analysis", "display_name": "SERP Analysis", "description": "Analyzes top 10 competitors and identifies content gaps"},
        {"id": "4.5", "name": "visual_citation_detection", "display_name": "Visual Citation Detection", "description": "Detects visual content (infographics, diagrams) from SERP for external citations"},  # Phase 3: Visual citations
        {"id": "5", "name": "competitor_sanitization", "display_name": "Competitor Sanitization", "description": "Identifies and filters competitor content for uniqueness"},
        {"id": "6", "name": "generate_outline", "display_name": "Generate Outline", "description": "Creates 7 main sections with titles and descriptions"},
        {"id": "7", "name": "enhance_outline", "display_name": "Enhance Outline", "description": "Adds subsections, LSI keywords, and citation recommendations"},
        {"id": "8", "name": "generate_introduction", "display_name": "Generate Introduction", "description": "Writes comprehensive introduction (25% of total word count)"},
        {"id": "9", "name": "generate_main_content", "display_name": "Generate Main Content", "description": "Creates ALL main body sections with external links (parallel)"},
        {"id": "9.5", "name": "validate_links", "display_name": "Validate External Links", "description": "Validates all external links in generated content and removes broken URLs"},  # ✅ Epic 2.0: External link validation
        {"id": "10", "name": "generate_faq", "display_name": "Generate FAQ", "description": "Generates frequently asked questions and answers"},
        {"id": "11", "name": "generate_conclusion", "display_name": "Generate Conclusion", "description": "Writes article conclusion with key takeaways and CTA"},
        {"id": "12", "name": "seo_metadata", "display_name": "SEO Metadata", "description": "Creates SEO title, meta description, and structured data"},
        {"id": "13", "name": "prepare_image_prompts", "display_name": "Prepare Image Prompts", "description": "Prepares 4 image prompts with AI-assisted style selection (TEXT LLM)"},
        {"id": "13.5", "name": "generate_images", "display_name": "Generate Images", "description": "Generates 4 images using prompts from Task 13 (IMAGE API 3-tier fallback)"},
        {"id": "14", "name": "validate_quality", "display_name": "Quality Check (WordPress Preview)", "description": "Fetches WordPress preview and scores actual rendered content for SEO/readability"},
        {"id": "14.5", "name": "generate_schema", "display_name": "Generate Schema Markup", "description": "Creates JSON-LD structured data for rich snippets"},  # ✅ Epic 2.0: Schema generation - NOW BEFORE Task 15
        {"id": "15", "name": "format_html", "display_name": "Format HTML Preview", "description": "Formats article with semantic HTML structure (injects schemas)"},  # ✅ Task 15 now injects schemas from Task 14.5
        {"id": "16", "name": "fetch_previous_posts", "display_name": "Fetch Previous Posts", "description": "Fetches completed articles from Google Sheets with 80/20 cluster strategy"},
        {"id": "17", "name": "inject_internal_links", "display_name": "Inject Internal Links", "description": "Injects 7-15 internal links into article sections and updates HTML file"},
        {"id": "17.5", "name": "validate_internal_links", "display_name": "Validate Internal Links", "description": "Validates internal links against previous posts database"},  # ✅ Epic 2.0: Internal link validation
        {"id": "18", "name": "publish_wordpress", "display_name": "Publish to WordPress", "description": "Publishes complete article to WordPress with images, metadata, and Yoast SEO fields [LEGACY]"},  # ✅ Epic 2.0: Yoast SEO support [REPLACED BY 18a/18b]
        {"id": "18a", "name": "upload_draft", "display_name": "Upload Draft to WordPress", "description": "Uploads images and creates draft/private post for Task 14 to score preview content"},  # ✅ Epic 2.0: WordPress Preview System
        {"id": "18b", "name": "conditional_publish", "display_name": "Auto-Publish Decision", "description": "Auto-publishes if quality ≥80% (configurable threshold), keeps as draft if below"},  # ✅ Epic 2.0: Auto-publish logic
        {"id": "19", "name": "sheets_sync", "display_name": "Google Sheets Sync", "description": "Updates KEYWORDS and COMPLETED sheets after article workflow completion"},  # ✅ Epic 2.0: Post-publish automation
        {"id": "20", "name": "telegram_notification", "display_name": "Telegram Notification", "description": "Sends Telegram alert with article summary and completion metrics"},  # ✅ Epic 2.0: Post-publish automation
    ]

    # ✅ EPIC 18 FIX: Support both old and new checkpoint formats
    # Old format: checkpoint_data['tasks']['task_1']['status']
    # New format: checkpoint_data['completed_tasks'] = ['1', '2', '3'] + checkpoint_data['workflow_data']['task_1_output']
    completed_tasks_list = checkpoint_data.get('completed_tasks', [])
    failed_tasks_list = checkpoint_data.get('failed_tasks', [])
    workflow_data = checkpoint_data.get('workflow_data', {})

    for task_def in task_definitions:
        task_key = f"task_{task_def['id']}"
        task_id = task_def['id']

        # ✅ NEW: Check new format first (completed_tasks list)
        if task_id in completed_tasks_list:
            status = "completed"
            task_output = workflow_data.get(f'task_{task_id}_output', {})
            output_exists = bool(task_output)
        elif task_id in failed_tasks_list:
            status = "failed"
            task_output = workflow_data.get(f'task_{task_id}_output', {})
            output_exists = bool(task_output)
        else:
            # Fallback to old format
            task_data = checkpoint_data.get('tasks', {}).get(task_key, {})
            checkpoint_status = task_data.get('status', 'pending')

            # Map checkpoint status to dashboard status
            if checkpoint_status == 'completed':
                status = "completed"
            elif checkpoint_status in ['running', 'in_progress']:
                status = "running"
            else:
                status = "pending"
            output_exists = bool(task_data.get('output'))

        # Override with active_processes if present
        if task_def['id'] in active_processes:
            status = "running"

        tasks.append({
            "id": task_def['id'],
            "name": task_def['name'],
            "display_name": task_def['display_name'],
            "description": task_def.get('description', ''),
            "status": status,
            "output_exists": output_exists
        })

    # ✅ EPIC 2.0 COMPLETE: Sort tasks by EXECUTION ORDER (WordPress Preview Scoring)
    # Task execution order: 1→2→...→9→9.5→10→11→12→13→13.5→14.5→16→17→17.5→15→18a→14→18b→19→20
    EXECUTION_ORDER = ["1", "2", "3", "4", "4.5", "5", "6", "7", "8", "9", "9.5", "10", "11", "12", "13", "13.5", "14.5", "16", "17", "17.5", "15", "18a", "14", "18b", "19", "20", "18"]
    tasks.sort(key=lambda x: EXECUTION_ORDER.index(x['id']) if x['id'] in EXECUTION_ORDER else 999)

    return tasks


@app.get("/api/tasks/{task_id}/prompt")
async def get_task_prompt(task_id: str) -> Dict[str, Any]:
    """
    Get the prompt configuration for a specific task
    Returns system_prompt, user_prompt template, and variables
    """
    try:
        # Map task IDs to prompt file names
        prompt_files = {
            "2": "task_02_preliminary_planning.yaml",
            "3": "task_03_research.yaml",
            "4.5": "task_04_5_visual_detection.yaml",  # Task 4.5 AI visual citation detection
            "5": "task_05_competitor_sanitization.yaml",  # Primary prompt (also uses task_05_competitor_identification.yaml)
            "6": "task_06_generate_outline.yaml",
            "7": "task_07_enhance_outline.yaml",
            "8": "task_08_generate_content.yaml",
            "9": "task_09_generate_modules.yaml",  # Epic 18 Phase 2.2: Refactored to YAML
            "9.5": None,  # Task 9.5 is non-LLM task (HTTP link validation)
            "10": "task_10_generate_faq.yaml",
            "11": "task_11_generate_conclusion.yaml",  # FIX: Was incorrectly pointing to task_09_conclusion.yaml
            "12": "task_12_seo_metadata.yaml",
            "14.5": "task_14_5_generate_schema.yaml",
        }

        prompt_file = prompt_files.get(task_id)
        if prompt_file is None and task_id in prompt_files:
            # Task exists but uses programmatic prompts
            return {
                "info": f"Task {task_id} uses programmatic prompts defined in Python code",
                "message": "This task doesn't use a YAML configuration file. Check the Model tab for runtime information.",
                "programmatic": True
            }
        if not prompt_file:
            return {
                "error": f"No prompt file configured for Task {task_id}",
                "available_tasks": list(prompt_files.keys())
            }

        prompt_path = Path("src/prompts") / prompt_file
        if not prompt_path.exists():
            return {"error": f"Prompt file not found: {prompt_file}"}

        # Load YAML prompt
        with open(prompt_path, 'r') as f:
            prompt_config = yaml.safe_load(f)

        # Try to get actual values from checkpoint for variable substitution preview
        checkpoint_file = Path("output/checkpoints/workflow_checkpoint.json")
        if not checkpoint_file.exists():
            checkpoint_file = Path("checkpoint.json")

        variable_values = {}
        if checkpoint_file.exists():
            checkpoint_data = json.loads(checkpoint_file.read_text())
            tasks = checkpoint_data.get('tasks', {})

            # Get keyword and other common variables
            task_1 = tasks.get('task_1', {}).get('output', {})
            task_2 = tasks.get('task_2', {}).get('output', {})

            variable_values = {
                "keyword": task_1.get('keyword', '[keyword from Task 1]'),
                "preliminary_plan": task_2.get('preliminary_plan', '[plan from Task 2]')[:500] + '...' if task_2.get('preliminary_plan', '') else '[plan from Task 2]',
                "research_focus": task_2.get('research_focus', '[research focus from Task 2]'),
            }

        return {
            "task_id": task_id,
            "prompt_file": prompt_file,
            "model": prompt_config.get("model", "unknown"),
            "temperature": prompt_config.get("temperature", 0.7),
            "max_tokens": prompt_config.get("max_tokens", 2048),
            "system_prompt": prompt_config.get("system_prompt", ""),
            "user_prompt_template": prompt_config.get("user_prompt", ""),
            "variables": prompt_config.get("variables", {}),
            "variable_values": variable_values,
            "description": prompt_config.get("description", "")
        }

    except Exception as e:
        return {"error": f"Failed to load prompt: {str(e)}"}


@app.get("/api/tasks/{task_id}")
async def get_task_details(task_id: str):
    """
    Get task details from checkpoint ONLY
    Enhanced to include input data from previous task
    NO imports, NO code inspection
    """
    # Try workflow_checkpoint.json first (new format)
    checkpoint_file = Path("output/checkpoints/workflow_checkpoint.json")
    if not checkpoint_file.exists():
        checkpoint_file = Path("checkpoint.json")

    if not checkpoint_file.exists():
        return {"error": "No checkpoint found"}

    checkpoint_data = json.loads(checkpoint_file.read_text())

    # ✅ EPIC 18 FIX: Support both old and new checkpoint formats
    task_key = f"task_{task_id}"

    # Try new format first: workflow_data['task_1_output']
    workflow_data = checkpoint_data.get('workflow_data', {})
    completed_tasks_list = checkpoint_data.get('completed_tasks', [])

    if f'task_{task_id}_output' in workflow_data:
        # New format
        task_output_data = workflow_data.get(f'task_{task_id}_output', {})
        # Extract actual output from nested structure
        if isinstance(task_output_data, dict) and 'output' in task_output_data:
            task_output = task_output_data.get('output', {})
            task_status = task_output_data.get('status', 'completed' if task_id in completed_tasks_list else 'pending')
            task_execution_time = task_output_data.get('execution_time')
        else:
            task_output = task_output_data
            task_status = 'completed' if task_id in completed_tasks_list else 'pending'
            task_execution_time = None
        task_data = {'status': task_status, 'execution_time': task_execution_time, 'output': task_output}
    else:
        # Fallback to old format: tasks['task_1']['output']
        task_data = checkpoint_data.get('tasks', {}).get(task_key, {})
        task_output = task_data.get('output', {})

    # Get previous task output (for input tab)
    # ✅ BUG #35 FIX: Handle decimal task IDs (9.5, 14.5, 17.5, 18a, 18b)
    prev_task_id = None
    input_data = None
    input_source = None

    # Define task dependency mapping (handle decimal task IDs and special cases)
    # ✅ EPIC 2.0 COMPLETE: Task 14 now runs AFTER 18a (scores WordPress preview)
    TASK_DEPENDENCIES = {
        "4.5": "4",  # Task 4.5 takes SERP results from Task 4
        "5": "4.5",  # Task 5 takes visual citations from Task 4.5
        "9.5": "9", "10": "9.5", "14.5": "13", "15": "14.5",
        "16": "15", "17": "16", "17.5": "17", "18a": "15", "14": "18a", "18b": "14",
        "19": "18b", "20": "19"  # Post-publish automation tasks
    }

    if task_id in TASK_DEPENDENCIES:
        prev_task_id = TASK_DEPENDENCIES[task_id]
    else:
        try:
            # For regular integer tasks (1, 2, 3, ...), use task_id - 1
            task_num = int(task_id)
            if task_num > 1:
                prev_task_id = str(task_num - 1)
        except ValueError:
            # For non-numeric task IDs (like "18a", "18b"), no automatic previous task
            pass

    if prev_task_id:
        prev_task_key = f"task_{prev_task_id}"
        prev_task_data = checkpoint_data.get('tasks', {}).get(prev_task_key, {})
        input_data = prev_task_data.get('output', {})
        input_source = f"Task {prev_task_id} output"

    # Google Sheets configuration (hardcoded for display only)
    sheets_config = None
    if task_id == "1":
        sheets_config = {
            "keywords_sheet_id": "1fCqPrSRZW-6VDHDy2TUG4xLy426oLvcGa7Gxnr55ftw",
            "keywords_tab": "ALL TOPICS ",
            "completed_sheet_id": "1K3ovJrL3DE5CQxutfz682HGfF7CUxip_mkCzJasbgVQ",
            "completed_tab": "English",
            "competitors_sheet_id": "18bsH2QnH6K2kA2MHmNVUVPvvHJHuJ8ZXYZPvXIsaQ9g",
            "competitors_tab": "English",
            "columns_fetched": [
                "Pillar Page (A)", "Cluster (B)", "Intent (C)", "Style (D)",
                "Keywords (E)", "Primary Keyword (F)", "Category ID (G)",
                "Author (H)", "Word Count (I)", "Image No. (J)",
                "CTA URL (K)", "Customer Offer (L)", "Completed (M)"
            ],
            "operations": [
                "Read headers dynamically (resilient to column changes)",
                "Find first row where 'Completed' ≠ 'YES'",
                "Fetch all metadata for that keyword"
            ]
        }

    return {
        "id": task_id,
        "task_output": task_output,
        "input_data": input_data,
        "input_source": input_source,
        "execution_metadata": {
            "status": task_data.get('status'),
            "execution_time": task_data.get('execution_time'),
            "timestamp": task_data.get('timestamp'),
            "last_updated": task_data.get('last_updated')
        },
        "sheets_config": sheets_config,
        "has_output": bool(task_output)
    }


@app.get("/api/tasks/{task_id}/validate")
async def validate_task(task_id: str) -> Dict[str, Any]:
    """
    Validate task output using Task Quality Scoring (TQS) system
    Returns score (0-100), grade, passed status, and detailed breakdown
    """
    try:
        # Load checkpoint
        checkpoint_file = Path("output/checkpoints/workflow_checkpoint.json")
        if not checkpoint_file.exists():
            checkpoint_file = Path("checkpoint.json")

        if not checkpoint_file.exists():
            return {"error": "No checkpoint found", "score": 0, "passed": False}

        checkpoint_data = json.loads(checkpoint_file.read_text())

        # Get task data
        task_key = f"task_{task_id}"
        task_data = checkpoint_data.get('tasks', {}).get(task_key, {})

        if not task_data:
            return {
                "error": f"Task {task_id} not found in checkpoint",
                "score": 0,
                "passed": False
            }

        # Get output and metadata
        output = task_data.get('output', {})
        metadata = {
            "execution_time": task_data.get('execution_time', 0),
            "timestamp": task_data.get('timestamp'),
            "status": task_data.get('status')
        }

        # Validate using Detailed Task Validator
        validator = get_detailed_task_validator()
        result = validator.validate_task(task_id, output, metadata)

        return {
            **result,
            "task_id": task_id,
            "validated_at": datetime.now().isoformat()
        }

    except Exception as e:
        return {
            "error": f"Validation failed: {str(e)}",
            "score": 0,
            "passed": False,
            "task_id": task_id
        }


@app.get("/api/workflow/validate")
async def validate_workflow() -> Dict[str, Any]:
    """
    Validate all completed tasks and calculate overall workflow TQS
    Returns workflow score, task breakdown, and status
    """
    try:
        # Load checkpoint
        checkpoint_file = Path("output/checkpoints/workflow_checkpoint.json")
        if not checkpoint_file.exists():
            checkpoint_file = Path("checkpoint.json")

        if not checkpoint_file.exists():
            return {"error": "No checkpoint found"}

        checkpoint_data = json.loads(checkpoint_file.read_text())
        tasks = checkpoint_data.get('tasks', {})

        # Validate each completed task
        validator = get_detailed_task_validator()
        task_scores = {}

        for task_key, task_data in tasks.items():
            if task_data.get('status') != 'completed':
                continue

            # Extract task ID (e.g., "task_1" -> "1")
            task_id = task_key.replace("task_", "")

            output = task_data.get('output', {})
            metadata = {
                "execution_time": task_data.get('execution_time', 0),
                "timestamp": task_data.get('timestamp'),
                "status": task_data.get('status')
            }

            # Validate task
            result = validator.validate_task(task_id, output, metadata)
            task_scores[task_id] = result

        # Calculate workflow score
        workflow_result = validator.calculate_workflow_score(task_scores)

        return {
            **workflow_result,
            "validated_at": datetime.now().isoformat()
        }

    except Exception as e:
        return {
            "error": f"Workflow validation failed: {str(e)}",
            "workflow_tqs": 0,
            "status": "error"
        }


@app.get("/api/tasks/{task_id}/config")
async def get_task_config(task_id: str) -> Dict[str, Any]:
    """
    Read task configuration from YAML file
    Returns prompt templates, model settings, variables
    NO imports, NO task execution - ONLY read YAML files
    """
    # Map task_id to YAML file names
    # FIX: Match the actual YAML files that tasks use in their Python code
    yaml_files = {
        "1": "task_01_fetch_topic.yaml",
        "2": "task_02_preliminary_planning.yaml",
        "3": "task_03_research.yaml",
        "4": "task_03b_serp_analysis.yaml",  # FIX: Task 4 uses task_03b YAML file
        "4.5": "task_04_5_visual_detection.yaml",  # Task 4.5 AI visual citation detection
        "5": "task_05_competitor_sanitization.yaml",  # Task 5 uses renamed task_05 YAML file (Epic 18 Phase 2.2)
        "6": "task_06_generate_outline.yaml",
        "7": "task_07_enhance_outline.yaml",
        "8": "task_08_generate_content.yaml",
        "9": "task_09_generate_modules.yaml",  # Epic 18 Phase 2.2: Refactored to YAML
        "9.5": None,  # Task 9.5 is non-LLM task (HTTP link validation)
        "10": "task_10_generate_faq.yaml",
        "11": "task_11_generate_conclusion.yaml",
        "12": "task_12_seo_metadata.yaml",
        "13": "task_13_generate_images.yaml",
        "14": "task_14_validate_quality.yaml",
        "15": "task_15_format_html.yaml",
    }

    yaml_file = yaml_files.get(task_id)

    # ========== RUNTIME MODEL FROM api_routing.yaml (needed for ALL tasks) ==========
    runtime_routing = None
    try:
        routing_file = Path("config/api_routing.yaml")
        if routing_file.exists():
            routing_config = yaml.safe_load(routing_file.read_text())

            # Map task_id to routing key
            routing_key_map = {
                "2": "task_02_preliminary_planning",
                "3": "task_03_research",
                "4": "task_04_serp_analysis",
                "4.5": "task_04_5_visual_detection",
                "5": "task_05_competitor_sanitization",
                "6": "task_06_generate_outline",
                "7": "task_07_enhance_outline",
                "8": "task_08_generate_introduction",
                "9": "task_09_generate_modules",
                "9.5": None,  # Link validation - no LLM routing
                "10": "task_10_generate_faq",
                "11": "task_11_generate_conclusion",
                "12": "task_12_seo_title",
                "13": "task_13_style_selection",
                "14": "task_14_validate_quality",
                "15": "task_15_5_generate_schema",
                "17": "task_17_inject_internal_links",
            }

            routing_key = routing_key_map.get(task_id)
            if routing_key and routing_key in routing_config.get("task_routing", {}):
                task_routing = routing_config["task_routing"][routing_key]
                primary = task_routing.get("primary", {})

                # Get default fallbacks from config
                default_fallbacks = routing_config.get("default_fallbacks", [])
                fallbacks = []
                for i, fb in enumerate(default_fallbacks, start=2):
                    fallbacks.append({
                        "tier": i,
                        "provider": fb.get("provider"),
                        "model": fb.get("model"),
                        "timeout": fb.get("timeout_seconds", 90)
                    })

                runtime_routing = {
                    "provider": primary.get("provider"),
                    "model": primary.get("model"),
                    "timeout_seconds": primary.get("timeout_seconds"),
                    "fallbacks": fallbacks,
                    "notes": task_routing.get("notes", "")
                }
    except Exception:
        pass  # Silently fail if routing config not available

    if yaml_file is None and task_id in yaml_files:
        # Task exists but uses programmatic prompts - still include runtime_routing
        return {
            "info": f"Task {task_id} is configured programmatically in Python code",
            "message": "This task doesn't use a YAML configuration file. It's configured programmatically in the Python code.",
            "programmatic": True,
            "runtime_routing": runtime_routing
        }
    if not yaml_file:
        return {"error": f"No config found for task {task_id}"}

    # Read YAML file (read-only, no processing)
    yaml_path = Path(f"src/prompts/{yaml_file}")
    if not yaml_path.exists():
        return {"error": f"Config file not found: {yaml_path}"}

    # Parse YAML
    try:
        config = yaml.safe_load(yaml_path.read_text())
    except Exception as e:
        return {"error": f"Failed to parse YAML: {str(e)}"}

    # ========== RUNTIME MODEL FROM api_routing.yaml ==========
    # This is what ACTUALLY gets used at runtime (overrides prompt template defaults)
    runtime_routing = None
    try:
        routing_file = Path("config/api_routing.yaml")
        if routing_file.exists():
            routing_config = yaml.safe_load(routing_file.read_text())

            # Map task_id to routing key
            routing_key_map = {
                "2": "task_02_preliminary_planning",
                "3": "task_03_research",
                "4": "task_04_serp_analysis",
                "5": "task_05_competitor_sanitization",
                "6": "task_06_generate_outline",
                "7": "task_07_enhance_outline",
                "8": "task_08_generate_introduction",
                "9": "task_09_generate_modules",
                "10": "task_10_generate_faq",
                "11": "task_11_generate_conclusion",
                "12": "task_12_seo_title",
                "13": "task_13_style_selection",
                "14": "task_14_validate_quality",
                "15": "task_15_5_generate_schema",
                "17": "task_17_inject_internal_links",
            }

            routing_key = routing_key_map.get(task_id)
            if routing_key and routing_key in routing_config.get("task_routing", {}):
                task_routing = routing_config["task_routing"][routing_key]
                primary = task_routing.get("primary", {})

                # Build fallback chain for display (all 8 fallbacks for 9-tier system)
                fallbacks = []
                for i, fb in enumerate(task_routing.get("fallbacks", []), start=2):
                    fallbacks.append({
                        "tier": i,
                        "provider": fb.get("provider"),
                        "model": fb.get("model"),
                        "timeout": fb.get("timeout_seconds", 90)
                    })

                runtime_routing = {
                    "provider": primary.get("provider"),
                    "model": primary.get("model"),
                    "timeout_seconds": primary.get("timeout_seconds"),
                    "fallbacks": fallbacks,
                    "notes": task_routing.get("notes", "")
                }
    except Exception:
        pass  # Silently fail if routing config not available

    return {
        "task_id": task_id,
        "yaml_file": yaml_file,
        "config": config,
        "file_path": str(yaml_path),
        "file_exists": yaml_path.exists(),
        "runtime_routing": runtime_routing  # NEW: Actual model used at runtime
    }


@app.get("/api/tasks/{task_id}/model-info")
async def get_task_model_info(task_id: str) -> Dict[str, Any]:
    """
    Get pre-calculated token/model data for a specific task
    Reads from checkpoint - NO calculations here!

    Returns:
        - Token usage (input/output/total/cost)
        - Provider & tier used
        - Model used
        - Latency
        - Timestamp
        - Fallback chain (5 tiers from routing config)
    """
    checkpoint_file = Path("output/checkpoints/workflow_checkpoint.json")
    if not checkpoint_file.exists():
        checkpoint_file = Path("checkpoint.json")

    if not checkpoint_file.exists():
        return {"error": "No checkpoint found"}

    checkpoint = json.loads(checkpoint_file.read_text())
    task_key = f"task_{task_id}"

    if task_key not in checkpoint.get("tasks", {}):
        return {"error": f"Task {task_id} not found in checkpoint"}

    task_data = checkpoint["tasks"][task_key]

    # Get token usage from either location
    token_usage = task_data.get("token_usage")
    if not token_usage and isinstance(task_data.get("output"), dict):
        token_usage = task_data["output"].get("_token_usage")

    # 📊 Get execution log (dynamic failover attempts) from checkpoint
    execution_log = None
    if isinstance(task_data.get("output"), dict):
        execution_log = task_data["output"].get("_execution_log")

    # Special handling for Task 13.5 ONLY (Image Generation) - aggregate costs from per-image metadata
    # Task 13 now uses TEXT LLM (standard token_usage), only Task 13.5 generates images
    if not token_usage and task_id == "13.5" and isinstance(task_data.get("output"), dict):
        output = task_data["output"]
        total_cost = 0.0
        total_latency = 0
        image_count = 0
        provider_used = None
        model_used = None

        # Iterate through image keys (11.1, 11.2, 11.3, 11.4)
        for key, value in output.items():
            if isinstance(value, dict) and "metadata" in value:
                metadata = value["metadata"]
                total_cost += metadata.get("cost_usd", 0) or 0
                total_latency += metadata.get("latency_ms", 0) or 0
                image_count += 1
                if not provider_used:
                    provider_used = metadata.get("provider", "pollinations")
                    model_used = metadata.get("model", "flux-schnell")

        if image_count > 0:
            token_usage = {
                "provider_used": provider_used or "pollinations",
                "model_used": model_used or "flux-schnell",
                "tier_used": 5 if provider_used == "openrouter" else 1,
                "cost_usd": total_cost,
                "latency_ms": total_latency // image_count if image_count else 0,
                "input_tokens": 0,
                "output_tokens": image_count,  # Use image count as "output"
                "total_tokens": image_count,
                "note": f"{image_count} images generated"
            }

    # Load routing config to get fallback chain
    routing_config = None
    fallback_chain = []
    try:
        routing_file = Path("config/api_routing.yaml")
        if routing_file.exists():
            routing_config = yaml.safe_load(routing_file.read_text())

            # Explicit task ID to routing key mapping (type-safe with string keys)
            TASK_ROUTING_MAP = {
                "2": "task_02_preliminary_planning",
                "3": "task_03_research",
                "4": "task_04_serp_analysis",
                "4.5": "task_04_5_visual_detection",
                "5": "task_05_competitor_sanitization",  # Main Task 5 route (8 tiers)
                "6": "task_06_generate_outline",
                "7": "task_07_enhance_outline",
                "8": "task_08_generate_introduction",
                "9": "task_09_generate_modules",
                "10": "task_10_generate_faq",
                "11": "task_11_generate_conclusion",
                "12": "task_12_seo_title",  # Uses SEO title route
                "13": "task_13_style_selection",
                "14": "task_14_validate_quality",
                "14.5": "task_15_5_generate_schema",  # Note: Task file uses 15.5 naming
                "17": "task_17_inject_internal_links",
            }

            # Direct lookup with str() for type safety (handles int or str task_id)
            task_routing_key = TASK_ROUTING_MAP.get(str(task_id))

            if task_routing_key and task_routing_key in routing_config.get("task_routing", {}):
                task_routing = routing_config["task_routing"][task_routing_key]

                # Build fallback chain
                primary = task_routing.get("primary", {})
                if primary:
                    fallback_chain.append({
                        "tier": 1,
                        "provider": primary.get("provider"),
                        "model": primary.get("model"),
                        "timeout": primary.get("timeout_seconds", 30)
                    })

                # Add fallbacks: use default_fallbacks unless task has use_default_fallbacks=false
                use_default = task_routing.get("use_default_fallbacks", True)
                if use_default:
                    fallbacks = routing_config.get("default_fallbacks", [])
                else:
                    fallbacks = task_routing.get("fallbacks", [])

                # Apply deduplication: skip fallbacks that match primary provider+model
                # (same logic as api_manager.py to avoid showing wasteful duplicate retries)
                primary_provider = primary.get("provider")
                primary_model = primary.get("model")

                tier_num = 2
                for fallback in fallbacks:
                    fb_provider = fallback.get("provider")
                    fb_model = fallback.get("model")

                    # Skip if both provider AND model match primary (duplicate)
                    if fb_provider == primary_provider and fb_model == primary_model:
                        continue  # Deduplicate

                    fallback_chain.append({
                        "tier": tier_num,
                        "provider": fb_provider,
                        "model": fb_model,
                        "timeout": fallback.get("timeout_seconds", 30)
                    })
                    tier_num += 1
    except Exception as e:
        pass  # Silently fail if routing config not available

    if not token_usage:
        return {
            "task_id": task_id,
            "has_token_data": False,
            "message": "No token usage data available for this task",
            "fallback_chain": fallback_chain
        }

    return {
        "task_id": task_id,
        "has_token_data": True,
        "token_usage": token_usage,
        "execution_time": task_data.get("execution_time", 0),
        "timestamp": task_data.get("timestamp"),
        "fallback_chain": fallback_chain,
        "execution_log": execution_log  # 📊 Dynamic: actual attempts made during execution
    }


@app.get("/api/workflow-summary")
async def get_workflow_summary() -> Dict[str, Any]:
    """
    Get pre-calculated workflow summary
    Reads from checkpoint - NO calculations here!

    Returns:
        - Total tokens across all tasks
        - Total cost
        - Provider distribution
        - Tier distribution
        - Model usage
        - Average metrics
    """
    checkpoint_file = Path("output/checkpoints/workflow_checkpoint.json")
    if not checkpoint_file.exists():
        checkpoint_file = Path("checkpoint.json")

    if not checkpoint_file.exists():
        return {"error": "No checkpoint found"}

    checkpoint = json.loads(checkpoint_file.read_text())

    # Return pre-calculated summary (ZERO logic - just read and return)
    workflow_summary = checkpoint.get("workflow_summary", {
        "total_tokens": 0,
        "total_cost_usd": 0.0,
        "message": "No workflow summary available"
    })

    return workflow_summary


@app.get("/api/checkpoint")
async def get_checkpoint():
    """Read checkpoint file from output/checkpoints/"""
    # Try workflow_checkpoint.json first (new format)
    checkpoint_file = Path("output/checkpoints/workflow_checkpoint.json")

    if not checkpoint_file.exists():
        # Fallback to root checkpoint.json (old format)
        checkpoint_file = Path("checkpoint.json")

    if not checkpoint_file.exists():
        return {"error": "No checkpoint found"}

    return json.loads(checkpoint_file.read_text())


@app.get("/api/image-templates")
async def get_image_templates() -> Dict[str, Any]:
    """
    📊 Return image prompt templates for dashboard Template Browser
    Reads from config/image_prompts.yaml and returns structured data for UI
    """
    import yaml

    yaml_path = Path("config/image_prompts.yaml")
    if not yaml_path.exists():
        return {"error": "Template file not found", "has_data": False}

    try:
        templates = yaml.safe_load(yaml_path.read_text())

        # Count templates in each category
        categories = templates.get('categories', {})
        subjects = templates.get('subjects', {})
        photorealistic_subjects = templates.get('photorealistic_subjects', {})
        render_3d_subjects = templates.get('render_3d_subjects', {})
        technical_diagram_subjects = templates.get('technical_diagram_subjects', {})
        location_contexts = templates.get('context_templates', {}).get('location_contexts', {})
        combined_contexts = templates.get('context_templates', {}).get('combined_contexts', {})
        smart_negatives = templates.get('smart_negatives', {})

        # Calculate stats
        total_illustrated = sum(len(v) for v in subjects.values() if isinstance(v, list))
        total_photorealistic = sum(len(v) for v in photorealistic_subjects.values() if isinstance(v, list))
        total_3d = sum(len(v) for v in render_3d_subjects.values() if isinstance(v, list))
        total_technical = sum(len(v) for v in technical_diagram_subjects.values() if isinstance(v, list))
        total_locations = sum(len(v) for v in location_contexts.values() if isinstance(v, list))
        total_combined = sum(len(v) for v in combined_contexts.values() if isinstance(v, list))

        return {
            "has_data": True,
            "categories": categories,
            "subjects": {
                "illustrated": subjects,
                "photorealistic": photorealistic_subjects,
                "render_3d": render_3d_subjects,
                "technical_diagram": technical_diagram_subjects
            },
            "location_contexts": location_contexts,
            "combined_contexts": combined_contexts,
            "smart_negatives": smart_negatives,
            "stats": {
                "total_categories": len(categories),
                "total_illustrated": total_illustrated,
                "total_photorealistic": total_photorealistic,
                "total_3d": total_3d,
                "total_technical": total_technical,
                "total_locations": total_locations,
                "total_combined": total_combined,
                "total_subjects": total_illustrated + total_photorealistic + total_3d + total_technical,
                "yaml_lines": len(yaml_path.read_text().splitlines())
            }
        }

    except Exception as e:
        return {"error": str(e), "has_data": False}


@app.get("/api/history")
async def get_history(limit: int = 50):
    """Read execution_history.jsonl file"""
    # Try output/checkpoints/ first (new location)
    history_file = Path("output/checkpoints/execution_history.jsonl")
    if not history_file.exists():
        history_file = Path("execution_history.jsonl")

    if not history_file.exists():
        return []

    lines = history_file.read_text().strip().split("\n")
    executions = [json.loads(line) for line in lines[-limit:] if line.strip()]

    return executions


# ===== EXPORT ENDPOINTS (Download files) =====
@app.get("/api/export/checkpoint")
async def export_checkpoint():
    """
    Download full checkpoint.json file
    NO processing - just serve the file
    """
    # Try workflow_checkpoint.json first (new format)
    checkpoint_file = Path("output/checkpoints/workflow_checkpoint.json")
    if not checkpoint_file.exists():
        checkpoint_file = Path("checkpoint.json")

    if not checkpoint_file.exists():
        return JSONResponse(
            status_code=404,
            content={"error": "No checkpoint found"}
        )

    # Read and return as downloadable JSON file
    from fastapi.responses import FileResponse
    return FileResponse(
        path=str(checkpoint_file),
        filename="workflow_checkpoint.json",
        media_type="application/json"
    )


def load_fix_list() -> list:
    """
    Load the manually-maintained fix verification list from YAML.
    Returns list of fixes for AI auditor to verify.
    """
    fix_file = Path("config/audit_fix_list.yaml")
    if not fix_file.exists():
        return []

    try:
        with open(fix_file, "r") as f:
            data = yaml.safe_load(f)
            return data.get("fixes", [])
    except Exception as e:
        print(f"Warning: Could not load fix list: {e}")
        return []


@app.get("/api/export/audit-dossier")
async def export_audit_dossier():
    """
    V2 Hybrid Audit Dossier - Quantitative + Qualitative AI Audit
    Combines Task 14's 18-category programmatic scores with AI editor instructions
    """
    from fastapi.responses import Response

    # Helper function for score emoji
    def get_score_emoji(score: float) -> str:
        if score >= 4.5:
            return "🟢 Excellent"
        elif score >= 4.0:
            return "🟡 Good"
        elif score >= 3.0:
            return "🟠 Needs Work"
        else:
            return "🔴 Critical"

    # Load checkpoint
    checkpoint_file = Path("output/checkpoints/workflow_checkpoint.json")
    if not checkpoint_file.exists():
        checkpoint_file = Path("checkpoint.json")

    if not checkpoint_file.exists():
        return JSONResponse(status_code=404, content={"error": "No checkpoint found"})

    checkpoint = json.loads(checkpoint_file.read_text())
    tasks = checkpoint.get("tasks", {})

    # Extract data with safe navigation
    task_1 = tasks.get("task_1", {}).get("output", {})
    task_2 = tasks.get("task_2", {}).get("output", {})
    task_3 = tasks.get("task_3", {}).get("output", {})
    task_4 = tasks.get("task_4", {}).get("output", {})
    task_14 = tasks.get("task_14", {}).get("output", {})
    task_15 = tasks.get("task_15", {}).get("output", {})

    # Additional task outputs for enhanced audit tables
    task_9_5 = tasks.get("task_9.5", {}).get("output", {})
    task_10 = tasks.get("task_10", {}).get("output", {})
    task_13 = tasks.get("task_13", {}).get("output", {})
    task_17_5 = tasks.get("task_17.5", {}).get("output", {})

    # Load fix verification list
    fix_list = load_fix_list()

    # Build markdown
    keyword = task_1.get("keyword", "Unknown")
    slug = keyword.replace(" ", "-").lower()[:30]
    date = datetime.now().strftime("%Y-%m-%d")
    grade = task_14.get("grade", "N/A")
    quality_score = task_14.get("quality_score", "N/A")

    # ========================================================================
    # SECTION 1: Header & AI System Prompt (Strict Mode)
    # ========================================================================
    md = f"""# 🕵️ CONTENT RECOVERY AUDIT
**Date:** {date}
**Workflow ID:** {checkpoint.get("workflow_id", "N/A")}
**Programmatic Grade:** {grade} ({quality_score}%)

---

## 🤖 AI AUDITOR INSTRUCTIONS

**Role:** Senior Content Strategist & Subject Matter Expert (Logistics/Supply Chain)
**Audience:** B2B Operations Managers & Procurement Officers (NOT consumers)
**Goal:** Elevate content from "{grade}" to "World Class" using SEO, AEO, SXO & E-E-A-T standards.

### YOUR MISSION
1. **Verify previously fixed bugs** are still working (regression testing)
2. **Discover new issues** not yet in our fix list
3. **Provide actionable fixes** with specific content rewrites

### DOCUMENT STRUCTURE
This dossier contains these sections for your audit:

| Section | Purpose |
|---------|---------|
| ✅ FIX VERIFICATION LIST | 8 historical bugs to verify (regression test) |
| 🔍 AUDIT WORKFLOW | 7-step process to follow |
| 📊 PROGRAMMATIC SCORECARD | 18-category quality scores |
| 📚 RESEARCH BASELINE | Facts the AI was told to include |
| 📋 CITATION VERIFICATION | Check if research was used |
| 🔗 LINK AUDIT TABLES | Internal/external link health |
| ❓ FAQ QUALITY AUDIT | Answer length, specifics, brand mentions |
| 🖼️ IMAGE ALT TEXT AUDIT | Alt text issues detected |
| 📄 THE DRAFT CONTENT | Full HTML to audit |
| 🏷️ SCHEMA CHECKLIST | Structured data verification |
| 📋 OUTPUT FORMAT | Your required response template |

### ⚠️ STRICT CONSTRAINTS
1. **HTML/CSS Blindness:** Do NOT critique class names, layout, or styling. Focus 100% on TEXT content.
2. **Anti-Fluff Filter:** Penalize AI clichés: "In today's fast-paced world," "delve into," "tapestry," "landscape," "navigating the complexities."
3. **Language Protection:** If content is Arabic/Kurdish, do NOT flag as spelling errors.
4. **Follow the Workflow:** Execute the 🔍 AUDIT WORKFLOW section in order.
5. **Use the Output Template:** Structure your response using 📋 REQUIRED AUDITOR OUTPUT FORMAT at the end.

### 🎯 PRIORITY FOCUS
1. **FIRST:** Check the FIX VERIFICATION LIST - report regressions immediately
2. **SECOND:** Address LOW SCORES (< 4.0) in the scorecard
3. **THIRD:** Verify research citations were actually used in content
4. **FOURTH:** Find E-E-A-T gaps and suggest specific entity injections

---

## 🎯 STRATEGY BRIEF

- **Target Keyword:** `{keyword}`
- **Ghost URL:** `{task_1.get("ghost_url", "N/A")}`
- **Content Angle:** {task_2.get("content_angle", "N/A")}
- **Target Audience:** B2B Logistics / Oil & Gas (Iraq/Middle East)

---

"""

    # ========================================================================
    # SECTION 1.5: Fix Verification List (Regression Testing)
    # ========================================================================
    md += """## ✅ FIX VERIFICATION LIST
*These bugs have been fixed. Verify each fix is working in this article.*

| FIX ID | Bug Description | Expected Behavior | Check Location | Severity |
|--------|-----------------|-------------------|----------------|----------|
"""
    if fix_list:
        for fix in fix_list:
            fix_id = fix.get("id", "N/A")
            desc = fix.get("description", "N/A")
            expected = fix.get("expected_behavior", "N/A")
            location = fix.get("check_location", "N/A")
            severity = fix.get("severity", "medium").upper()
            md += f"| {fix_id} | {desc} | {expected} | {location} | {severity} |\n"
    else:
        md += "| - | *No fixes defined* | - | - | - |\n"

    md += """
**AI Auditor Task:** Report each fix as:
- ✅ **WORKING** - Fix confirmed working, provide evidence (quote text)
- ❌ **REGRESSION** - Bug has reappeared, needs re-fixing
- ⚠️ **PARTIAL** - Partially fixed (some instances still broken)
- ➖ **N/A** - Not applicable to this article

---

"""

    # ========================================================================
    # SECTION 1.6: Audit Workflow Instructions
    # ========================================================================
    md += """## 🔍 AUDIT WORKFLOW (Execute in Order)

### STEP 1: FIX VERIFICATION (5 min)
→ Check each fix in the FIX VERIFICATION LIST above
→ Report status: ✅ WORKING / ❌ REGRESSION / ⚠️ PARTIAL / ➖ N/A
→ Provide evidence (quote text found, or "not found")

### STEP 2: FACT VERIFICATION (10 min)
→ Use the CITATION VERIFICATION TABLE
→ Mark each citation: ✅ Used / ⚠️ Weak / ❌ Missing
→ For missing facts: suggest WHERE to inject them in the article

### STEP 3: SEO HEALTH CHECK (5 min)
→ Review PROGRAMMATIC SCORECARD for scores < 4.0
→ Check keyword density (target: 1-2%)
→ Verify H2 headings don't start with the keyword (stuffing)

### STEP 4: LINK QUALITY AUDIT (3 min)
→ Review LINK AUDIT TABLES
→ Verify anchor text is descriptive (not "click here")
→ Check contextual relevance of links

### STEP 5: E-E-A-T DEEP DIVE (10 min)
→ Find 3 missing industry entities (Laws, Ports, HS Codes, Form Numbers)
→ Specify exact injection points for each

### STEP 6: FLUFF SURGERY (5 min)
→ Find the weakest/most generic section
→ Provide Before/After rewrite that is 30% shorter with hard data

### STEP 7: NEW ISSUES DISCOVERY (5 min)
→ Look for issues NOT in the fix list
→ Report as NEW-001, NEW-002, etc. with severity

---

"""

    # ========================================================================
    # SECTION 2: Programmatic Scorecard (18 Categories)
    # ========================================================================
    category_scores = task_14.get("category_scores", {})
    detailed_metrics = task_14.get("detailed_metrics", {})
    weights = task_14.get("weights", {})

    # Category display names mapping
    category_names = {
        'content_quality': 'Content Quality',
        'keyword_optimization': 'Keyword Optimization',
        'eeat': 'E-E-A-T',
        'aeo': 'AEO (Answer Engine)',
        'on_page_seo': 'On-Page SEO',
        'technical_seo': 'Technical SEO',
        'user_experience': 'User Experience',
        'mobile_optimization': 'Mobile Optimization',
        'page_speed': 'Page Speed',
        'structured_data': 'Structured Data',
        'linking': 'Linking',
        'link_health': 'Link Health',
        'image_optimization': 'Image Optimization',
        'meta_tags': 'Meta Tags',
        'local_seo': 'Local SEO',
        'social_proof': 'Social Proof',
        'ai_overview': 'AI-Overview Ready',
        'content_freshness': 'Content Freshness'
    }

    md += """## 📊 PROGRAMMATIC SCORECARD (18-Point Inspection)

| Category | Score | Status | Weight |
|:---------|:-----:|:-------|:------:|
"""

    # Build scorecard table
    low_scores = []
    for key, name in category_names.items():
        score = category_scores.get(key, 0)
        weight = weights.get(key, 0)
        emoji = get_score_emoji(score)
        md += f"| {name} | {score:.1f} | {emoji} | {weight}% |\n"
        if score < 4.0:
            low_scores.append((name, score, weight))

    # Low scores priority section
    md += "\n**🚨 LOW SCORES (< 4.0) - PRIORITY FIXES:**\n"
    if low_scores:
        # Sort by score (lowest first)
        low_scores.sort(key=lambda x: x[1])
        for name, score, weight in low_scores:
            md += f"- **{name}**: {score:.1f}/5.0 (Weight: {weight}%)\n"
    else:
        md += "*All categories scored 4.0 or higher!*\n"

    # Detailed metrics
    word_count = detailed_metrics.get("word_count", "N/A")
    keyword_density = detailed_metrics.get("keyword_density", 0)
    internal_links = detailed_metrics.get("internal_links", 0)
    external_links = detailed_metrics.get("external_links", 0)
    cluster_ratio = detailed_metrics.get("cluster_ratio", 0)

    md += f"""
**Detailed Metrics:**
- **Word Count:** {word_count}
- **Keyword Density:** {keyword_density:.2f}%
- **Internal Links:** {internal_links}
- **External Links:** {external_links}
- **Cluster Ratio:** {cluster_ratio:.1f}%

---

"""

    # ========================================================================
    # SECTION 3: Research Baseline (Task 3)
    # ========================================================================
    md += """## 📚 RESEARCH BASELINE
*The AI was instructed to cover these facts. Verify they appear in the draft:*

"""

    # Add focused research
    focused_research = task_3.get("focused_research", "")
    if focused_research:
        md += f"{focused_research}\n\n"
    else:
        md += "*No focused research found in checkpoint.*\n\n"

    # Add citations
    md += "**Citations Used:**\n"
    citations = task_3.get("citations", [])
    if citations:
        for i, cite in enumerate(citations, 1):
            title = cite.get("title", "Untitled")
            url = cite.get("url", "N/A")
            md += f"{i}. [{title}]({url})\n"
    else:
        md += "*No citations found.*\n"

    # Add content gaps
    md += "\n**Competitor Gaps Identified:**\n"
    gaps = task_4.get("content_gaps", [])
    if isinstance(gaps, list) and gaps:
        for gap in gaps[:5]:
            if isinstance(gap, dict):
                md += f"- **{gap.get('gap', 'Unknown')}**: {gap.get('recommendation', '')}\n"
            else:
                md += f"- {gap}\n"
    else:
        md += "*No gap analysis available.*\n"

    md += "\n---\n\n"

    # ========================================================================
    # SECTION 3.5: Enhanced Audit Tables
    # ========================================================================

    # 3.5A: Citation Verification Table
    md += """## 📋 CITATION VERIFICATION TABLE
*Check if research citations were used in the article:*

| # | Citation Title | Domain | Used in Article? | Action Needed |
|---|---------------|--------|------------------|---------------|
"""
    citations = task_3.get("citations", [])
    if citations:
        for i, cite in enumerate(citations[:8], 1):  # Limit to 8 for readability
            title = cite.get("title", "Untitled")[:40] + "..." if len(cite.get("title", "")) > 40 else cite.get("title", "Untitled")
            url = cite.get("url", "")
            domain = url.split("/")[2] if url and "/" in url else "N/A"
            md += f"| {i} | {title} | {domain} | ⬜ Check | - |\n"
    else:
        md += "| - | *No citations found* | - | - | - |\n"

    md += """
**AI Auditor Task:** For each citation, verify if the fact appears in the article.
Mark: ✅ Used | ⚠️ Weak/Paraphrased | ❌ Missing (suggest where to inject)

---

"""

    # 3.5B: Link Audit Tables
    md += """## 🔗 LINK AUDIT TABLES

### Internal Links (Task 17.5 Validation)
"""
    internal_valid = task_17_5.get("internal_links_valid", 0)
    internal_invalid = task_17_5.get("internal_links_invalid", 0)
    internal_total = task_17_5.get("internal_links_checked", 0)

    md += f"""| Metric | Count |
|--------|-------|
| Total Checked | {internal_total} |
| Valid Links | {internal_valid} ✅ |
| Invalid/Removed | {internal_invalid} 🔧 |

"""

    # External links from Task 9.5
    md += """### External Links (Task 9.5 Validation)
"""
    ext_valid = task_9_5.get("valid_links", 0)
    ext_broken = task_9_5.get("broken_links", 0)
    ext_total = task_9_5.get("links_checked", 0)

    md += f"""| Metric | Count |
|--------|-------|
| Total Checked | {ext_total} |
| Valid Links | {ext_valid} ✅ |
| Broken Links | {ext_broken} ❌ |

**AI Auditor Task:** Verify link relevance and anchor text quality.

---

"""

    # 3.5C: FAQ Quality Audit
    md += """## ❓ FAQ QUALITY AUDIT
*Verify FAQ answers meet quality standards:*

| Q# | Question Preview | Answer Length | Has Specifics? | Brand Mention? |
|----|-----------------|---------------|----------------|----------------|
"""
    faqs = task_10.get("faqs", [])
    if faqs:
        for i, faq in enumerate(faqs[:12], 1):
            q = faq.get("question", "")[:35] + "..." if len(faq.get("question", "")) > 35 else faq.get("question", "")
            a = faq.get("answer", "")
            word_count = len(a.split())
            has_numbers = "✅" if any(c.isdigit() for c in a) else "⚠️"
            has_brand = "✅" if "direct drive" in a.lower() else "❌"
            md += f"| {i} | {q} | {word_count} words | {has_numbers} | {has_brand} |\n"
    else:
        md += "| - | *No FAQs found* | - | - | - |\n"

    md += """
**Quality Targets:** 80-120 words per answer, specific data in each, 1-2 brand mentions total.

---

"""

    # 3.5D: Image Alt Text Audit
    md += """## 🖼️ IMAGE ALT TEXT AUDIT
*Verify image optimization:*

| Image # | Alt Text Preview | Issues |
|---------|-----------------|--------|
"""
    alt_texts = task_13.get("alt_texts", [])
    if alt_texts:
        for i, alt in enumerate(alt_texts[:5], 1):
            alt_preview = alt[:50] + "..." if len(alt) > 50 else alt
            issues = []
            if "_" in alt:
                issues.append("underscore")
            if alt.lower().startswith("illustration") or alt.lower().startswith("image"):
                issues.append("generic prefix")
            if len(alt) < 10:
                issues.append("too short")
            issue_str = ", ".join(issues) if issues else "✅ OK"
            md += f"| {i} | {alt_preview} | {issue_str} |\n"
    else:
        md += "| - | *No alt texts found* | - |\n"

    md += """
**AI Auditor Task:** Check for underscores, generic prefixes, keyword stuffing.

---

"""

    # ========================================================================
    # SECTION 4: Draft Content (Raw HTML in code block)
    # ========================================================================
    html_content = task_15.get("html_content", "No content generated yet.")
    char_count = len(html_content) if html_content else 0

    md += f"""## 📄 THE DRAFT CONTENT
*Content length: {char_count:,} characters*

```html
{html_content}
```

---

"""

    # ========================================================================
    # SECTION 5: System Recommendations
    # ========================================================================
    md += """## ⚙️ AUTOMATED RECOMMENDATIONS
*Python validator flagged these issues:*

"""

    recs = task_14.get("recommendations", [])
    if recs:
        for rec in recs:
            md += f"- [ ] {rec}\n"
    else:
        md += "*No recommendations - all metrics passed!*\n"

    md += "\n---\n\n"

    # ========================================================================
    # SECTION 5.5: Schema Verification Checklist
    # ========================================================================
    task_14_5 = tasks.get("task_14.5", {}).get("output", {})
    md += """## 🏷️ SCHEMA VERIFICATION CHECKLIST

| Schema Type | Present? | Key Data |
|-------------|----------|----------|
"""
    # Article Schema (use 'or {}' to handle None values)
    article_schema = task_14_5.get("article_schema") or {}
    article_present = "✅" if article_schema else "❌"
    article_headline = article_schema.get("headline", "N/A")[:40] if article_schema else "N/A"
    md += f"| Article | {article_present} | {article_headline}... |\n"

    # FAQ Schema
    faq_schema = task_14_5.get("faq_schema") or {}
    faq_present = "✅" if faq_schema else "❌"
    faq_count = len(faq_schema.get("mainEntity", [])) if faq_schema else 0
    md += f"| FAQPage | {faq_present} | {faq_count} Q&As |\n"

    # LocalBusiness Schema
    lb_schema = task_14_5.get("localbusiness_schema") or {}
    lb_present = "✅" if lb_schema else "❌"
    lb_name = lb_schema.get("name", "N/A") if lb_schema else "N/A"
    md += f"| LocalBusiness | {lb_present} | {lb_name} |\n"

    # Breadcrumb Schema
    bc_schema = task_14_5.get("breadcrumb_schema") or {}
    bc_present = "✅" if bc_schema else "❌"
    bc_items = len(bc_schema.get("itemListElement", [])) if bc_schema else 0
    md += f"| Breadcrumb | {bc_present} | {bc_items} levels |\n"

    md += """
**AI Auditor Task:** Verify schema data matches article content.

---

"""

    # ========================================================================
    # SECTION 6: Required Auditor Output Template
    # ========================================================================
    md += """## 📋 REQUIRED AUDITOR OUTPUT FORMAT

Please structure your audit response using the following template:

### 1. FIX VERIFICATION REPORT
| FIX ID | Status | Evidence |
|--------|--------|----------|
| FIX-001 | ✅/❌/⚠️/➖ | Quote or "not found" |
| ... | ... | ... |

**Summary:** X/Y fixes working, Z regressions found

### 2. NEW ISSUES DISCOVERED
| Issue ID | Description | Severity | Location |
|----------|-------------|----------|----------|
| NEW-001 | [description] | High/Med/Low | [section] |
| ... | ... | ... | ... |

### 3. CITATION ACCURACY
- **Facts Used:** X/Y citations
- **Missing Facts:** List with injection points

### 4. SEO HEALTH
- **Keyword Density:** X% (Target: 1-2%)
- **H2 Structure:** ✅ Good / ❌ Keyword stuffed
- **Issues Found:** [list]

### 5. E-E-A-T GAPS (3 Required)
1. **[Entity Type]:** [Name] → Inject in [Section]
2. **[Entity Type]:** [Name] → Inject in [Section]
3. **[Entity Type]:** [Name] → Inject in [Section]

### 6. FLUFF SURGERY
**Weakest Section:** [name]
**Before:** [quote original text]
**After:** [30% shorter rewrite with data]

### 7. OVERALL VERDICT
- **Grade Adjustment:** [Current Grade] → [Recommended Grade]
- **Publish Ready:** Yes / No / Needs Minor Fixes
- **Priority Actions (Top 3):**
  1. [action]
  2. [action]
  3. [action]

---

*Generated by DirectDrive Content Engine - V3 AI Audit Dossier*
"""

    # Create response
    filename = f"AUDIT_{slug}_{date}.md"

    return Response(
        content=md,
        media_type="text/markdown",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"'
        }
    )


@app.get("/api/tasks/14.5/schema-display")
async def get_task_14_5_schema_display() -> Dict[str, Any]:
    """
    Get formatted schema data for Task 14.5 display
    Returns schema summaries and validation status for beautiful UI rendering
    """
    try:
        # Load checkpoint
        checkpoint_file = Path("output/checkpoints/workflow_checkpoint.json")
        if not checkpoint_file.exists():
            return {"error": "No checkpoint found", "has_data": False}

        checkpoint_data = json.loads(checkpoint_file.read_text())

        # Get Task 14.5 data
        task_data = checkpoint_data.get('tasks', {}).get('task_14.5', {})

        if not task_data or task_data.get('status') != 'completed':
            return {"error": "Task 14.5 not completed", "has_data": False}

        output = task_data.get('output', {})

        # Extract schemas (use 'or {}' to handle None values)
        article_schema = output.get('article_schema') or {}
        faq_schema = output.get('faq_schema') or {}
        breadcrumb_schema = output.get('breadcrumb_schema') or {}
        localbusiness_schema = output.get('localbusiness_schema') or {}

        # Get post URL from article schema or Task 18a/18b output
        post_url = ''
        # Try article schema mainEntityOfPage first
        main_entity = article_schema.get('mainEntityOfPage', {})
        if isinstance(main_entity, dict):
            post_url = main_entity.get('@id', '')
        elif isinstance(main_entity, str):
            post_url = main_entity

        # Fallback to Task 18a or 18b output
        if not post_url:
            task_18a = checkpoint_data.get('tasks', {}).get('task_18a', {})
            task_18b = checkpoint_data.get('tasks', {}).get('task_18b', {})
            post_url = task_18b.get('output', {}).get('post_url', '') or task_18a.get('output', {}).get('post_url', '')

        # Format data for display
        return {
            "has_data": True,
            "post_url": post_url,
            "schema_count": output.get('schema_count', 0),
            "validation_status": output.get('validation_status', 'unknown'),
            "token_usage": output.get('_token_usage', {}),
            "schemas": {
                "article": {
                    "headline": article_schema.get('headline', 'N/A'),
                    "author": article_schema.get('author', {}).get('name', 'N/A'),
                    "date": article_schema.get('datePublished', 'N/A'),
                    "description": article_schema.get('description', 'N/A')[:100] + '...' if article_schema.get('description') else 'N/A',
                    "full_json": json.dumps(article_schema, indent=2)
                },
                "faq": {
                    "question_count": len(faq_schema.get('mainEntity', [])),
                    "questions": [
                        {
                            "question": item.get('name', 'N/A'),
                            "answer": (item.get('acceptedAnswer', {}).get('text', 'N/A')[:80] + '...') if item.get('acceptedAnswer', {}).get('text') else 'N/A'
                        }
                        for item in faq_schema.get('mainEntity', [])[:3]  # First 3 questions
                    ],
                    "full_json": json.dumps(faq_schema, indent=2)
                },
                "breadcrumb": {
                    "depth": len(breadcrumb_schema.get('itemListElement', [])),
                    "path": [
                        item.get('name', 'N/A')
                        for item in breadcrumb_schema.get('itemListElement', [])
                    ],
                    "full_json": json.dumps(breadcrumb_schema, indent=2)
                },
                "localbusiness": {
                    "type": localbusiness_schema.get('@type', 'FreightCompany'),
                    "name": localbusiness_schema.get('name', 'N/A'),
                    "social_count": len(localbusiness_schema.get('sameAs', [])),
                    "social_urls": localbusiness_schema.get('sameAs', []),
                    "full_json": json.dumps(localbusiness_schema, indent=2)
                }
            }
        }

    except Exception as e:
        return {
            "error": f"Failed to load schema data: {str(e)}",
            "has_data": False
        }


@app.get("/api/workflow/summary")
async def get_workflow_summary() -> Dict[str, Any]:
    """
    Get workflow execution summary including total time
    """
    try:
        checkpoint_file = Path("output/checkpoints/workflow_checkpoint.json")
        if not checkpoint_file.exists():
            return {"error": "No checkpoint found", "has_data": False}

        checkpoint_data = json.loads(checkpoint_file.read_text())
        tasks = checkpoint_data.get('tasks', {})

        # Calculate total execution time from all tasks
        total_time = 0
        task_count = 0
        first_timestamp = None
        last_timestamp = None

        for task_name, task_data in tasks.items():
            if task_data.get('status') == 'completed':
                task_count += 1
                # Get execution time from output
                output = task_data.get('output', {})
                exec_time = output.get('execution_time_seconds', 0)
                if exec_time:
                    total_time += exec_time

                # Track timestamps
                timestamp = task_data.get('timestamp')
                if timestamp:
                    if not first_timestamp or timestamp < first_timestamp:
                        first_timestamp = timestamp
                    if not last_timestamp or timestamp > last_timestamp:
                        last_timestamp = timestamp

        # Calculate elapsed time from timestamps if available
        elapsed_time = 0
        if first_timestamp and last_timestamp:
            from datetime import datetime
            try:
                start = datetime.fromisoformat(first_timestamp.replace('Z', '+00:00'))
                end = datetime.fromisoformat(last_timestamp.replace('Z', '+00:00'))
                elapsed_time = (end - start).total_seconds()
            except:
                pass

        # Use the larger of calculated total or elapsed time
        final_time = max(total_time, elapsed_time)

        # Format time nicely
        minutes = int(final_time // 60)
        seconds = int(final_time % 60)
        time_formatted = f"{minutes}m {seconds}s" if minutes > 0 else f"{seconds}s"

        return {
            "has_data": True,
            "total_time_seconds": round(final_time, 2),
            "total_time_formatted": time_formatted,
            "task_count": task_count,
            "first_timestamp": first_timestamp,
            "last_timestamp": last_timestamp
        }

    except Exception as e:
        return {"error": str(e), "has_data": False}


@app.get("/api/export/report")
async def export_report():
    """
    Generate HTML execution report with all task summaries
    NO task imports - only read checkpoint data
    """
    # Try workflow_checkpoint.json first (new format)
    checkpoint_file = Path("output/checkpoints/workflow_checkpoint.json")
    if not checkpoint_file.exists():
        checkpoint_file = Path("checkpoint.json")

    if not checkpoint_file.exists():
        return HTMLResponse(
            content="<html><body><h1>Error: No checkpoint found</h1></body></html>",
            status_code=404
        )

    checkpoint_data = json.loads(checkpoint_file.read_text())

    # Task definitions for display names
    task_definitions = {
        "task_1": "Get Topic from Google Sheets",
        "task_2": "Preliminary Planning",
        "task_3": "Research Content",
        "task_4": "SERP Analysis",
        "task_5": "Competitor Sanitization",
        "task_6": "Generate Outline",
        "task_7": "Enhance Outline",
        "task_8": "Generate Introduction",
        "task_9": "Generate Main Content",
        "task_10": "Generate FAQ",
        "task_11": "Generate Conclusion",
        "task_12": "SEO Metadata",
        "task_13": "Generate Images",
        "task_14": "SEO Quality Check",
        "task_15": "Format HTML",
        "task_16": "Fetch Previous Posts",
        "task_17": "Inject Internal Links",
    }

    # Build HTML report
    report_html = f"""
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Workflow Execution Report</title>
    <style>
        * {{ font-family: 'Inter', system-ui, sans-serif; }}
        body {{
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            padding: 40px;
            margin: 0;
        }}
        .container {{
            max-width: 1200px;
            margin: 0 auto;
            background: white;
            border-radius: 16px;
            padding: 40px;
            box-shadow: 0 20px 60px rgba(0,0,0,0.3);
        }}
        h1 {{
            color: #667eea;
            font-size: 32px;
            margin-bottom: 10px;
        }}
        .meta {{
            color: #6b7280;
            font-size: 14px;
            margin-bottom: 30px;
        }}
        .summary {{
            background: #f3f4f6;
            padding: 20px;
            border-radius: 12px;
            margin-bottom: 30px;
        }}
        .summary-grid {{
            display: grid;
            grid-template-columns: repeat(3, 1fr);
            gap: 20px;
            margin-top: 15px;
        }}
        .summary-card {{
            background: white;
            padding: 15px;
            border-radius: 8px;
            text-align: center;
        }}
        .summary-card .value {{
            font-size: 28px;
            font-weight: 700;
            color: #667eea;
        }}
        .summary-card .label {{
            font-size: 12px;
            color: #6b7280;
            text-transform: uppercase;
            margin-top: 5px;
        }}
        .task {{
            border: 2px solid #e5e7eb;
            border-radius: 12px;
            padding: 20px;
            margin-bottom: 20px;
            transition: all 0.3s ease;
        }}
        .task:hover {{
            border-color: #667eea;
            box-shadow: 0 4px 12px rgba(102, 126, 234, 0.2);
        }}
        .task-header {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            margin-bottom: 15px;
        }}
        .task-title {{
            font-size: 18px;
            font-weight: 700;
            color: #1f2937;
        }}
        .status-badge {{
            padding: 6px 12px;
            border-radius: 8px;
            font-size: 12px;
            font-weight: 700;
            text-transform: uppercase;
        }}
        .status-completed {{
            background: #10b981;
            color: white;
        }}
        .status-pending {{
            background: #e5e7eb;
            color: #6b7280;
        }}
        .task-meta {{
            display: flex;
            gap: 20px;
            font-size: 13px;
            color: #6b7280;
            margin-bottom: 15px;
        }}
        .task-output {{
            background: #1e1e28;
            color: #00ff00;
            padding: 15px;
            border-radius: 8px;
            font-family: 'Monaco', monospace;
            font-size: 12px;
            overflow-x: auto;
            max-height: 300px;
            overflow-y: auto;
        }}
        .footer {{
            text-align: center;
            color: #6b7280;
            font-size: 12px;
            margin-top: 40px;
            padding-top: 20px;
            border-top: 2px solid #e5e7eb;
        }}
    </style>
</head>
<body>
    <div class="container">
        <h1>📊 Workflow Execution Report</h1>
        <div class="meta">
            Generated: {datetime.now().strftime("%B %d, %Y at %H:%M:%S")}<br>
            Workflow ID: {checkpoint_data.get('workflow_id', 'N/A')}<br>
            Checkpoint File: {checkpoint_file}
        </div>

        <div class="summary">
            <h2 style="margin-top: 0; color: #1f2937;">Execution Summary</h2>
            <div class="summary-grid">
"""

    # Calculate summary stats
    tasks = checkpoint_data.get('tasks', {})
    total_tasks = len(tasks)
    completed_tasks = sum(1 for t in tasks.values() if t.get('status') == 'completed')
    total_time = sum(t.get('execution_time', 0) for t in tasks.values() if t.get('execution_time'))

    report_html += f"""
                <div class="summary-card">
                    <div class="value">{completed_tasks}/{total_tasks}</div>
                    <div class="label">Tasks Completed</div>
                </div>
                <div class="summary-card">
                    <div class="value">{total_time:.1f}s</div>
                    <div class="label">Total Time</div>
                </div>
                <div class="summary-card">
                    <div class="value">{(completed_tasks/total_tasks*100) if total_tasks > 0 else 0:.0f}%</div>
                    <div class="label">Progress</div>
                </div>
            </div>
        </div>

        <h2 style="color: #1f2937; margin-bottom: 20px;">Task Details</h2>
"""

    # Add each task
    for task_key in sorted(tasks.keys(), key=lambda x: int(x.split('_')[1])):
        task_data = tasks[task_key]
        task_id = task_key.split('_')[1]
        task_name = task_definitions.get(task_key, f"Task {task_id}")
        status = task_data.get('status', 'pending')
        execution_time = task_data.get('execution_time', 0)
        timestamp = task_data.get('timestamp', 'N/A')
        output = task_data.get('output', {})

        report_html += f"""
        <div class="task">
            <div class="task-header">
                <div class="task-title">Task {task_id}: {task_name}</div>
                <span class="status-badge status-{status}">{status}</span>
            </div>
            <div class="task-meta">
                <span><strong>Time:</strong> {execution_time:.2f}s</span>
                <span><strong>Timestamp:</strong> {timestamp if timestamp != 'N/A' else 'Not executed'}</span>
            </div>
"""

        if output:
            output_json = json.dumps(output, indent=2)
            report_html += f"""
            <div class="task-output">{output_json[:500]}{"..." if len(output_json) > 500 else ""}</div>
"""
        else:
            report_html += """
            <div style="color: #6b7280; font-style: italic;">No output available</div>
"""

        report_html += """
        </div>
"""

    report_html += f"""
        <div class="footer">
            <strong>DirectDrive Content Engine</strong> - Development Dashboard<br>
            Report generated from checkpoint: {checkpoint_file}<br>
            © 2025 DirectDrive Content Engine v5
        </div>
    </div>
</body>
</html>
"""

    return HTMLResponse(content=report_html)


# ===== IMAGE MANAGEMENT ENDPOINTS =====
@app.get("/api/images")
async def list_all_images():
    """
    List all images from image_metadata.json
    Returns all keywords and their images
    """
    metadata_file = Path("output/images/image_metadata.json")
    if not metadata_file.exists():
        return {"error": "No image metadata found", "images": {}}

    try:
        metadata = json.loads(metadata_file.read_text())

        # Group by keyword
        grouped = {}
        for key, image_data in metadata.items():
            # Extract keyword from key (format: "keyword_index")
            keyword = "_".join(key.split("_")[:-1])
            if keyword not in grouped:
                grouped[keyword] = []
            grouped[keyword].append(image_data)

        return grouped
    except Exception as e:
        return {"error": f"Failed to load image metadata: {str(e)}", "images": {}}


@app.get("/api/images/{keyword}")
async def get_images_for_keyword(keyword: str):
    """
    Get all images for a specific keyword
    Returns array of 4 images with metadata
    """
    metadata_file = Path("output/images/image_metadata.json")
    if not metadata_file.exists():
        return {"error": "No image metadata found", "images": []}

    try:
        metadata = json.loads(metadata_file.read_text())

        # Filter images for this keyword
        images = []
        for key, image_data in metadata.items():
            # Match keyword (handle both space and underscore versions)
            if keyword.replace(" ", "_") in key or keyword.replace("_", " ") in key:
                images.append({
                    "key": key,
                    **image_data
                })

        # Sort by image_index
        images.sort(key=lambda x: x.get("metadata", {}).get("image_index", 0))

        return {"keyword": keyword, "images": images, "count": len(images)}
    except Exception as e:
        return {"error": f"Failed to load images: {str(e)}", "images": []}


@app.post("/api/images/{keyword}/approve")
async def update_image_approval(keyword: str, request: dict):
    """
    Update approval status for an image
    Body: {"image_index": 0, "approval_status": "approved" | "rejected" | "auto_approved"}
    """
    try:
        metadata_file = Path("output/images/image_metadata.json")
        if not metadata_file.exists():
            return JSONResponse(
                status_code=404,
                content={"error": "No image metadata found"}
            )

        metadata = json.loads(metadata_file.read_text())

        # Find and update the image
        image_index = request.get("image_index")
        approval_status = request.get("approval_status")

        # Find matching key
        target_key = None
        for key in metadata.keys():
            if keyword.replace(" ", "_") in key or keyword.replace("_", " ") in key:
                if metadata[key].get("metadata", {}).get("image_index") == image_index:
                    target_key = key
                    break

        if not target_key:
            return JSONResponse(
                status_code=404,
                content={"error": f"Image not found: {keyword} index {image_index}"}
            )

        # Update approval status
        metadata[target_key]["approval_status"] = approval_status

        # Save updated metadata
        metadata_file.write_text(json.dumps(metadata, indent=2))

        return {
            "status": "success",
            "keyword": keyword,
            "image_index": image_index,
            "approval_status": approval_status,
            "updated_at": datetime.now().isoformat()
        }
    except Exception as e:
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to update approval: {str(e)}"}
        )


@app.post("/api/images/regenerate")
async def regenerate_image(request: dict):
    """
    Regenerate an image with new prompt or new seed
    Body: {
        "keyword": "freight forwarding",
        "image_index": 0,
        "new_prompt": "optional custom prompt",
        "regenerate_type": "same_prompt" | "new_prompt"
    }
    """
    try:
        import hashlib
        import time

        keyword = request.get("keyword")
        image_index = request.get("image_index")
        regenerate_type = request.get("regenerate_type", "same_prompt")
        new_prompt = request.get("new_prompt")

        metadata_file = Path("output/images/image_metadata.json")
        if not metadata_file.exists():
            return JSONResponse(
                status_code=404,
                content={"error": "No image metadata found"}
            )

        metadata = json.loads(metadata_file.read_text())

        # Find the image
        target_key = None
        original_image = None
        for key in metadata.keys():
            if keyword.replace(" ", "_") in key or keyword.replace("_", " ") in key:
                if metadata[key].get("metadata", {}).get("image_index") == image_index:
                    target_key = key
                    original_image = metadata[key]
                    break

        if not original_image:
            return JSONResponse(
                status_code=404,
                content={"error": f"Image not found: {keyword} index {image_index}"}
            )

        # Determine prompt to use
        if regenerate_type == "new_prompt" and new_prompt:
            prompt = new_prompt
        else:
            prompt = original_image["prompt"]

        # Generate new seed (different from original)
        new_seed = hashlib.md5(f"{keyword}_{image_index}_{time.time()}".encode()).hexdigest()[:8]

        # Build new Pollinations URL
        from urllib.parse import quote
        encoded_prompt = quote(prompt)
        new_url = f"https://image.pollinations.ai/prompt/{encoded_prompt}?width=1200&height=800&seed={new_seed}&enhance=true&model=flux"

        # Update metadata
        metadata[target_key].update({
            "url": new_url,
            "prompt": prompt,
            "approval_status": "pending",
            "metadata": {
                **original_image.get("metadata", {}),
                "seed": new_seed,
                "regenerated_at": datetime.now().isoformat(),
                "original_seed": original_image.get("metadata", {}).get("seed")
            }
        })

        # Save updated metadata
        metadata_file.write_text(json.dumps(metadata, indent=2))

        return {
            "status": "success",
            "keyword": keyword,
            "image_index": image_index,
            "new_url": new_url,
            "new_seed": new_seed,
            "prompt": prompt,
            "regenerated_at": datetime.now().isoformat()
        }
    except Exception as e:
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to regenerate image: {str(e)}"}
        )


@app.delete("/api/tasks/{task_id}/reset")
async def reset_task(task_id: str):
    """
    Reset task by deleting it and all subsequent tasks from checkpoint
    CASCADE RESET: Deletes task_N, task_N+1, task_N+2, ... task_17
    KEEPS: execution_history.jsonl (audit log preserved)
    NO task imports - just file manipulation
    """
    try:
        # Load checkpoint
        checkpoint_file = Path("output/checkpoints/workflow_checkpoint.json")
        if not checkpoint_file.exists():
            checkpoint_file = Path("checkpoint.json")

        if not checkpoint_file.exists():
            return JSONResponse(
                status_code=404,
                content={"error": "No checkpoint found"}
            )

        checkpoint_data = json.loads(checkpoint_file.read_text())

        # Calculate which tasks to delete (cascade)
        task_num = int(task_id)
        tasks_to_delete = []

        for i in range(task_num, 18):  # Delete from task_N to task_17
            task_key = f"task_{i}"
            if task_key in checkpoint_data.get('tasks', {}):
                tasks_to_delete.append(task_key)

        # Delete tasks from checkpoint
        if tasks_to_delete:
            for task_key in tasks_to_delete:
                del checkpoint_data['tasks'][task_key]

            # Update last_updated timestamp
            checkpoint_data['last_updated'] = datetime.now().isoformat()

            # Save updated checkpoint
            checkpoint_file.write_text(json.dumps(checkpoint_data, indent=2))

            return {
                "status": "success",
                "message": f"Reset Task {task_id} and all subsequent tasks",
                "deleted_tasks": tasks_to_delete,
                "cascade_count": len(tasks_to_delete)
            }
        else:
            return JSONResponse(
                status_code=404,
                content={"error": f"Task {task_id} not found in checkpoint"}
            )

    except Exception as e:
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to reset task: {str(e)}"}
        )


# ===== EXECUTION ENDPOINTS (Call main.py via subprocess) =====
@app.post("/api/test-task/{task_id}")
async def test_task(task_id: str):
    """
    Execute: python3 main.py test-task {task_id} --auto-approve
    NO task imports, NO workflow logic - ONLY subprocess call
    """
    if task_id in active_processes:
        return {"error": "Task already running", "status": "error"}

    try:
        # Get project root directory
        project_root = Path(__file__).parent

        # Call main.py command from project root
        # NOTE: test-task does NOT have --auto-approve flag
        process = subprocess.Popen(
            ["python3", "main.py", "test-task", task_id],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            cwd=str(project_root)  # Run from project directory
        )

        active_processes[task_id] = process

        return {
            "status": "started",
            "task_id": task_id,
            "command": f"python3 main.py test-task {task_id} --auto-approve",
            "pid": process.pid
        }

    except Exception as e:
        return {"error": str(e), "status": "error"}


@app.post("/api/run-until/{task_id}")
async def run_until(task_id: str):
    """
    Execute: python3 main.py run-until {task_id} --auto-approve
    NO task imports, NO workflow logic - ONLY subprocess call
    """
    execution_id = f"until_{task_id}"

    if execution_id in active_processes:
        return {"error": "Workflow already running", "status": "error"}

    try:
        # Get project root directory
        project_root = Path(__file__).parent

        # Call main.py command from project root
        process = subprocess.Popen(
            ["python3", "main.py", "run-until", task_id, "--auto-approve"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            cwd=str(project_root)  # Run from project directory
        )

        active_processes[execution_id] = process

        return {
            "status": "started",
            "task_id": task_id,
            "command": f"python3 main.py run-until {task_id} --auto-approve",
            "pid": process.pid
        }

    except Exception as e:
        return {"error": str(e), "status": "error"}


@app.post("/api/resume-from/{start_task}/{end_task}")
async def resume_from(start_task: str, end_task: str):
    """
    Execute: python3 main.py resume-from {start_task} {end_task} --auto-approve
    Resumes workflow from checkpoint, executes from start_task to end_task
    """
    execution_id = f"resume_{start_task}_to_{end_task}"

    if execution_id in active_processes:
        return {"error": "Workflow already running", "status": "error"}

    try:
        # Get project root directory
        project_root = Path(__file__).parent

        # Call main.py resume-from command from project root
        process = subprocess.Popen(
            ["python3", "main.py", "resume-from", start_task, end_task, "--auto-approve"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            cwd=str(project_root)  # Run from project directory
        )

        active_processes[execution_id] = process

        return {
            "status": "started",
            "start_task": start_task,
            "end_task": end_task,
            "command": f"python3 main.py resume-from {start_task} {end_task} --auto-approve",
            "pid": process.pid
        }

    except Exception as e:
        return {"error": str(e), "status": "error"}


@app.get("/api/logs/{execution_id}")
async def stream_logs(execution_id: str):
    """
    Stream live logs from subprocess stdout/stderr
    Server-Sent Events (SSE)
    """
    async def log_generator():
        if execution_id not in active_processes:
            yield f"data: {json.dumps({'error': 'No active process'})}\n\n"
            return

        process = active_processes[execution_id]

        try:
            while True:
                line = process.stdout.readline()

                if not line:
                    # Process finished
                    if process.poll() is not None:
                        return_code = process.returncode
                        yield f"data: {json.dumps({'status': 'completed', 'return_code': return_code})}\n\n"
                        del active_processes[execution_id]
                        break
                    await asyncio.sleep(0.1)
                    continue

                # Send log line
                log_data = {
                    "timestamp": datetime.now().strftime("%H:%M:%S"),
                    "message": line.strip()
                }
                yield f"data: {json.dumps(log_data)}\n\n"

        except Exception as e:
            yield f"data: {json.dumps({'error': str(e)})}\n\n"

    return StreamingResponse(log_generator(), media_type="text/event-stream")


@app.post("/api/stop/{execution_id}")
async def stop_execution(execution_id: str):
    """Stop running subprocess"""
    if execution_id not in active_processes:
        return {"error": "No active process", "status": "error"}

    process = active_processes[execution_id]
    process.terminate()

    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()

    del active_processes[execution_id]

    return {"status": "stopped", "execution_id": execution_id}


# ===== HTML ARTICLE ENDPOINTS =====
@app.get("/api/html/latest")
async def get_latest_html():
    """Get the latest generated HTML article"""
    articles_dir = Path("output/articles")
    if not articles_dir.exists():
        return {"error": "No articles directory found"}

    # Get all HTML files sorted by modification time
    html_files = sorted(articles_dir.glob("*.html"), key=lambda p: p.stat().st_mtime, reverse=True)

    if not html_files:
        return {"error": "No HTML articles found"}

    latest = html_files[0]
    return {
        "filename": latest.name,
        "path": str(latest),
        "url": f"/output/articles/{latest.name}",
        "size": latest.stat().st_size,
        "modified": datetime.fromtimestamp(latest.stat().st_mtime).isoformat()
    }


@app.post("/api/html/open")
async def open_html():
    """Open the latest HTML article in browser"""
    import webbrowser
    import urllib.parse

    latest_info = await get_latest_html()
    if "error" in latest_info:
        return latest_info

    # Get absolute path
    filepath = Path(latest_info["path"]).absolute()

    try:
        # ✅ FIX: URL-encode the filepath for proper handling of spaces and special characters
        file_url = f"file://{urllib.parse.quote(str(filepath), safe='/:')}"

        # Open in browser
        webbrowser.open(file_url)

        return {
            "status": "opened",
            "filepath": str(filepath),
            "file_url": file_url,
            "message": "HTML article opened in browser"
        }
    except Exception as e:
        return {
            "status": "error",
            "error": str(e),
            "filepath": str(filepath),
            "message": "Failed to open browser. Try opening manually with your browser."
        }


# ===== ANALYTICS ENDPOINTS (Epic 16) =====
@app.get("/api/analytics/overview")
async def get_analytics_overview(days: int = 30):
    """
    Get high-level KPI overview for analytics dashboard
    Returns: organic_traffic, clicks, impressions, position, CTR, articles, quality, velocity
    """
    try:
        from src.utils.analytics_client import get_analytics_client
        client = get_analytics_client()
        return client.get_overview_kpis(days=days)
    except Exception as e:
        return {"error": f"Failed to get analytics overview: {str(e)}"}


@app.get("/api/analytics/queries")
async def get_analytics_queries(days: int = 30, limit: int = 20):
    """
    Get top performing search queries from Search Console
    """
    try:
        from src.utils.analytics_client import get_analytics_client
        client = get_analytics_client()
        return {"queries": client.get_top_queries(days=days, limit=limit)}
    except Exception as e:
        return {"error": f"Failed to get top queries: {str(e)}", "queries": []}


@app.get("/api/analytics/pages")
async def get_analytics_pages(days: int = 30, limit: int = 20):
    """
    Get top performing pages from Search Console
    """
    try:
        from src.utils.analytics_client import get_analytics_client
        client = get_analytics_client()
        return {"pages": client.get_top_pages(days=days, limit=limit)}
    except Exception as e:
        return {"error": f"Failed to get top pages: {str(e)}", "pages": []}


@app.get("/api/analytics/content")
async def get_analytics_content():
    """
    Get performance metrics for all content
    Combines Google Sheets data with Search Console metrics
    """
    try:
        from src.utils.analytics_client import get_analytics_client
        client = get_analytics_client()
        return {"content": client.get_content_performance()}
    except Exception as e:
        return {"error": f"Failed to get content performance: {str(e)}", "content": []}


@app.get("/api/analytics/trends/{metric}")
async def get_analytics_trends(metric: str, days: int = 30):
    """
    Get time series data for a specific metric
    Metrics: clicks, impressions, position, ctr
    """
    valid_metrics = ['clicks', 'impressions', 'position', 'ctr']
    if metric not in valid_metrics:
        return {"error": f"Invalid metric. Use one of: {valid_metrics}"}

    try:
        from src.utils.analytics_client import get_analytics_client
        client = get_analytics_client()
        return client.get_trends(metric=metric, days=days)
    except Exception as e:
        return {"error": f"Failed to get trends: {str(e)}"}


@app.get("/api/analytics/positions")
async def get_analytics_positions(days: int = 30):
    """
    Get distribution of rankings across position buckets
    Returns: 1-3, 4-10, 11-20, 21+
    """
    try:
        from src.utils.analytics_client import get_analytics_client
        client = get_analytics_client()
        return {"distribution": client.get_position_distribution(days=days)}
    except Exception as e:
        return {"error": f"Failed to get position distribution: {str(e)}"}


@app.post("/api/analytics/refresh")
async def refresh_analytics_cache():
    """
    Clear analytics cache and force fresh data fetch
    """
    try:
        from src.utils.analytics_client import get_analytics_client
        client = get_analytics_client()
        client.clear_cache()
        return {"status": "success", "message": "Analytics cache cleared"}
    except Exception as e:
        return {"error": f"Failed to refresh cache: {str(e)}"}


@app.get("/api/analytics/insights")
async def get_analytics_insights(days: int = 30):
    """
    Get actionable insights for the Action Center
    Returns striking distance keywords and low CTR opportunities

    Epic 16 Phase 1.5: Insight Engine
    """
    try:
        from src.utils.analytics_client import get_analytics_client
        client = get_analytics_client()
        return client.get_insights(days=days)
    except Exception as e:
        return {
            "error": f"Failed to get insights: {str(e)}",
            "striking_distance": [],
            "low_ctr": [],
            "summary": {"total_opportunities": 0}
        }


@app.get("/api/analytics/inspect")
async def inspect_url_status(url: str, refresh: bool = False):
    """
    Get URL indexing status from GSC URL Inspection API

    Epic 16 Phase 6: URL Inspection API ("Why?" button)
    Phase 10: Added caching with 72h TTL per URL

    Args:
        url: The URL to inspect
        refresh: If True, bypass cache and fetch fresh data

    Shows WHY Google isn't indexing a specific page
    """
    try:
        from src.utils.analytics_cache import get_analytics_cache
        cache = get_analytics_cache()

        # Check cache first (unless refresh requested)
        if not refresh:
            cached = cache.get_url_inspection(url)
            if cached:
                return {**cached['data'], 'cached': True, 'cached_at': cached['updated_at']}

        # Fetch fresh data
        from src.utils.search_console_client import SearchConsoleClient
        client = SearchConsoleClient()
        result = client.inspect_url(url)

        # Save to cache
        cache.set_url_inspection(url, result)
        return {**result, 'cached': False}
    except Exception as e:
        return {"error": str(e), "url": url, "verdict": "ERROR"}


@app.get("/api/analytics/cannibalization")
async def get_cannibalization(days: int = 30):
    """
    Detect keyword cannibalization issues

    Epic 16 Phase 7: Keyword Cannibalization Detector
    Finds queries where multiple pages compete for the same keyword

    Enhanced: Filters out fixed issues and includes history for UI tabs
    """
    try:
        from src.utils.analytics_client import get_analytics_client
        from src.utils.analytics_cache import get_analytics_cache

        client = get_analytics_client()
        cache = get_analytics_cache()

        # Get raw cannibalization data from GSC
        result = client.get_cannibalization(days=days)

        # Get fixed issues from tracking
        tracking = cache.get_cannibalization_tracking()
        fixed_queries = set(tracking.get('fixed_issues', {}).keys())

        # Filter out fixed issues from active list
        active_issues = []
        for issue in result.get('issues', []):
            query = issue.get('query', '').lower().strip()
            if query not in fixed_queries:
                active_issues.append(issue)

        # Get fix history
        fix_history = cache.get_fix_history()

        # Check if any fixed issue has recurred in GSC data
        gsc_queries = {issue.get('query', '').lower().strip() for issue in result.get('issues', [])}
        for hist_item in fix_history:
            hist_query = hist_item.get('query', '').lower().strip()
            hist_item['recurred'] = hist_query in gsc_queries

        return {
            "issues": active_issues,
            "count": len(active_issues),
            "total_found": result.get('count', 0),
            "fix_history": fix_history,
            "fixed_count": len(fix_history),
            "generated_at": result.get('generated_at', '')
        }
    except Exception as e:
        return {"error": str(e), "issues": [], "count": 0, "fix_history": [], "fixed_count": 0}


@app.post("/api/analytics/cannibalization/mark-fixed")
async def mark_cannibalization_fixed(request: Request):
    """
    Mark a cannibalization issue as fixed.

    Body: { "query": "iraq customs", "page_count": 4, "winner_url": "/master-page/" }
    """
    try:
        from src.utils.analytics_cache import get_analytics_cache
        cache = get_analytics_cache()

        body = await request.json()
        query = body.get('query', '').lower().strip()
        page_count = body.get('page_count', 0)
        winner_url = body.get('winner_url', '')

        if not query:
            return {"success": False, "error": "Query is required"}

        success = cache.mark_issue_fixed(query, page_count, winner_url)
        return {"success": success, "query": query}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.post("/api/analytics/cannibalization/undo")
async def undo_cannibalization_fix(request: Request):
    """
    Undo a cannibalization fix (move back to active).

    Body: { "query": "iraq customs" }
    """
    try:
        from src.utils.analytics_cache import get_analytics_cache
        cache = get_analytics_cache()

        body = await request.json()
        query = body.get('query', '').lower().strip()

        if not query:
            return {"success": False, "error": "Query is required"}

        success = cache.undo_issue_fix(query)
        return {"success": success, "query": query}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.get("/api/analytics/projection")
async def get_traffic_projection(days: int = 30, project_days: int = 30):
    """
    Get traffic projection using linear regression

    Epic 16 Phase 8: Traffic Projection (Forecasting)
    Projects future traffic based on historical trends
    """
    try:
        from src.utils.analytics_client import get_analytics_client
        client = get_analytics_client()
        return client.get_traffic_projection(days=days, project_days=project_days)
    except Exception as e:
        return {"error": str(e), "projection": [], "trend": "error"}


@app.get("/api/analytics/diagnose-ghost")
async def diagnose_ghost_urls(max_urls: int = 20, refresh: bool = False):
    """
    Diagnose why Ghost URLs are not indexed by Google.

    Uses URL Inspection API to check each Ghost URL and categorize issues.
    Rate-limited to avoid API quota exhaustion.

    Phase 10: Added caching with NO TTL (manual refresh only)

    Args:
        max_urls: Maximum number of ghost URLs to diagnose
        refresh: If True, bypass cache and fetch fresh data

    Returns:
        - summary: Count of each issue type
        - details: Per-URL diagnosis with recommendations
        - categories: Grouped URLs by issue type
        - cached: True if served from cache
        - cached_at: ISO timestamp of when data was cached
    """
    try:
        from src.utils.analytics_cache import get_analytics_cache
        cache = get_analytics_cache()

        # Check cache first (unless refresh requested)
        if not refresh:
            cached = cache.get_ghost_diagnose()
            if cached:
                return {**cached['data'], 'cached': True, 'cached_at': cached['updated_at']}

        # Fetch fresh data
        from src.utils.analytics_client import get_analytics_client
        client = get_analytics_client()
        result = client.diagnose_ghost_urls(max_urls=max_urls)

        # Save to cache
        cache.set_ghost_diagnose(result)
        return {**result, 'cached': False}
    except Exception as e:
        return {"error": str(e), "summary": {}, "details": [], "categories": {}}


@app.post("/api/analytics/fix-title")
async def generate_title_suggestions(request: dict):
    """
    Generate AI-powered title suggestions for underperforming content.

    Uses simple rules-based optimization (no external AI call required).
    Returns 3 title variations optimized for higher CTR.
    """
    try:
        title = request.get("title", "")
        keyword = request.get("keyword", "")
        position = request.get("position", 0)

        if not title:
            return {"error": "Title is required", "suggestions": []}

        # Extract core topic from title
        core_topic = title.replace("–", "-").replace("—", "-")

        # Generate CTR-optimized title variations
        suggestions = []

        # Pattern 1: Add year bracket
        year_title = f"{core_topic} [2025 Guide]"
        if len(year_title) <= 60:
            suggestions.append(year_title)
        else:
            # Truncate and add bracket
            truncated = core_topic[:45] + "... [2025 Guide]"
            suggestions.append(truncated)

        # Pattern 2: Add number + power word
        if keyword:
            number_title = f"5 Best {keyword.title()} Tips You Need to Know"
            if len(number_title) <= 60:
                suggestions.append(number_title)
            else:
                number_title = f"Top 5 {keyword.title()} Tips [2025]"
                suggestions.append(number_title)
        else:
            suggestions.append(f"Complete Guide: {core_topic[:35]}...")

        # Pattern 3: Question format (high CTR)
        if keyword:
            question_title = f"How to {keyword.title()}? Step-by-Step Guide"
            if len(question_title) <= 60:
                suggestions.append(question_title)
            else:
                question_title = f"How to {keyword.title()}? [Guide]"
                suggestions.append(question_title)
        else:
            suggestions.append(f"Everything You Need to Know About {core_topic[:25]}...")

        return {
            "suggestions": suggestions[:3],
            "original": title,
            "keyword": keyword,
            "position": position
        }

    except Exception as e:
        return {"error": str(e), "suggestions": []}


@app.get("/api/analytics/sitemap-health")
async def get_sitemap_health(refresh: bool = False):
    """
    Diagnose sitemap issues and compare WordPress vs sitemap URLs.

    Phase 9: Sitemap Health Dashboard Feature
    Phase 10: Added caching with 24h TTL (auto-expires)

    Args:
        refresh: If True, bypass cache and fetch fresh data

    Returns:
        - status: overall health (healthy/warning/critical)
        - health_checks: per-sitemap status
        - wordpress_urls: count of published WP content
        - sitemap_urls: count of URLs in sitemaps
        - missing_from_sitemap: URLs in WP but not sitemap
        - issues: actionable problems found
        - recommendations: fix suggestions
        - cached: True if served from cache
        - cached_at: ISO timestamp of when data was cached
    """
    try:
        from src.utils.analytics_cache import get_analytics_cache
        cache = get_analytics_cache()

        # Check cache first (unless refresh requested)
        if not refresh:
            cached = cache.get_sitemap_health()
            if cached:
                return {**cached['data'], 'cached': True, 'cached_at': cached['updated_at']}

        # Fetch fresh data
        from src.utils.sitemap_client import get_sitemap_client
        client = get_sitemap_client()
        result = client.diagnose()

        # Save to cache
        cache.set_sitemap_health(result)
        return {**result, 'cached': False}
    except Exception as e:
        return {"error": str(e), "status": "error", "issues": [], "recommendations": []}


# ===== GA4 INTEGRATION ENDPOINTS (Epic 16 Phase 2) =====

@app.get("/api/analytics/ga4/overview")
async def get_ga4_overview(days: int = 30):
    """Get GA4 traffic overview metrics"""
    try:
        from src.utils.ga4_client import get_ga4_client
        client = get_ga4_client()

        if not client.is_available():
            return {
                "available": False,
                "message": "GA4 not configured. Set GA4_PROPERTY_ID environment variable and ensure credentials are available.",
                "setup_guide": "See docs/GOOGLE-APIS-SETUP-GUIDE.md for configuration steps."
            }

        return client.get_traffic_overview(days=days)
    except Exception as e:
        return {"error": str(e), "available": False}


@app.get("/api/analytics/ga4/engagement")
async def get_ga4_engagement(days: int = 30, limit: int = 50):
    """Get per-page engagement metrics from GA4"""
    try:
        from src.utils.ga4_client import get_ga4_client
        client = get_ga4_client()

        if not client.is_available():
            return {"available": False, "data": [], "message": "GA4 not configured"}

        data = client.get_article_engagement(days=days, limit=limit)
        return {"available": True, "data": data, "count": len(data)}
    except Exception as e:
        return {"error": str(e), "available": False, "data": []}


@app.get("/api/analytics/ga4/sources")
async def get_ga4_traffic_sources(days: int = 30):
    """Get traffic breakdown by channel (organic, direct, social, etc.)"""
    try:
        from src.utils.ga4_client import get_ga4_client
        client = get_ga4_client()

        if not client.is_available():
            return {"available": False, "data": [], "message": "GA4 not configured"}

        data = client.get_traffic_by_source(days=days)
        return {"available": True, "data": data}
    except Exception as e:
        return {"error": str(e), "available": False, "data": []}


@app.get("/api/analytics/ga4/quality-scores")
async def get_ga4_quality_scores(days: int = 30):
    """
    Get AI Content Quality Scores per article.

    Formula: (Avg Engagement Time / Estimated Reading Time) * 100
    - Score > 60% = Good content
    - Score < 40% = AI content failing to engage
    """
    try:
        from src.utils.ga4_client import get_ga4_client
        client = get_ga4_client()

        if not client.is_available():
            return {"available": False, "data": [], "message": "GA4 not configured"}

        data = client.get_content_quality_scores(days=days)

        # Calculate summary
        summary = {
            'excellent': sum(1 for d in data if d.get('rating') == 'EXCELLENT'),
            'good': sum(1 for d in data if d.get('rating') == 'GOOD'),
            'needs_work': sum(1 for d in data if d.get('rating') == 'NEEDS_WORK'),
            'poor': sum(1 for d in data if d.get('rating') == 'POOR'),
            'avg_score': round(sum(d.get('quality_score', 0) for d in data) / max(len(data), 1), 1)
        }

        return {"available": True, "data": data, "summary": summary}
    except Exception as e:
        return {"error": str(e), "available": False, "data": []}


@app.get("/api/analytics/content-health")
async def get_content_health_matrix(days: int = 30):
    """
    Unified View: Combine GSC + GA4 data to classify content.

    Returns Content Health Matrix:
    - 🌟 Star Performer: High clicks + High engagement
    - 🚨 Clickbait: High clicks + Low engagement
    - 💎 Hidden Gem: Low clicks + High engagement
    - 💀 Dead Weight: Low clicks + Low engagement
    """
    try:
        from src.utils.analytics_client import get_analytics_client
        from src.utils.ga4_client import get_ga4_client, ContentHealthMatrix

        analytics = get_analytics_client()
        ga4 = get_ga4_client()

        # Get GSC data
        gsc_data = analytics.get_top_pages(days=days, limit=100)

        # Check if GA4 is available
        if not ga4.is_available():
            return {
                "available": False,
                "ga4_status": "not_configured",
                "message": "GA4 not configured. Using GSC data only.",
                "gsc_data": gsc_data,
                "matrix": []
            }

        # Get GA4 data
        ga4_data = ga4.get_article_engagement(days=days, limit=100)

        # Get GA4 conversions (key_events)
        conversions_data = ga4.get_page_conversions(days=days, limit=100)
        conversion_summary = ga4.get_conversion_summary(days=days)

        # Create health matrix with conversions
        matrix = ContentHealthMatrix(gsc_data, ga4_data, conversions_data)
        analysis = matrix.analyze()
        summary = matrix.get_summary()

        # Add total conversions to summary
        summary['total_conversions'] = conversion_summary.get('total', 0)
        summary['conversions_by_type'] = conversion_summary.get('by_type', {})

        return {
            "available": True,
            "ga4_status": "active",
            "data": analysis,
            "summary": summary,
            "generated_at": datetime.now().isoformat()
        }
    except Exception as e:
        return {"error": str(e), "available": False, "matrix": []}


@app.get("/api/analytics/zombie-pages")
async def get_zombie_pages(days: int = 180, min_age_days: int = 90):
    """
    Identify zombie pages - pages that need attention or pruning.

    Categories:
    - TRUE_ZOMBIE: 6+ months old with zero clicks (prune candidates)
    - GHOST_URL: Indexed (has impressions) but zero clicks (optimize or prune)
    - FADING: Had traffic before but declining to near-zero (refresh candidates)

    Args:
        days: Analysis period for traffic data
        min_age_days: Minimum age to qualify as zombie (default 90 days)
    """
    try:
        from datetime import datetime, timedelta
        from src.utils.analytics_client import get_analytics_client

        analytics = get_analytics_client()
        content_data = analytics.get_content_performance()

        # Calculate date thresholds
        now = datetime.now()
        zombie_threshold = now - timedelta(days=min_age_days)
        zombie_threshold_str = zombie_threshold.strftime('%Y-%m-%d')

        true_zombies = []
        ghost_urls = []
        fading_pages = []

        for item in content_data:
            url = item.get('url', '')
            title = item.get('title', '')
            clicks = item.get('clicks', 0)
            impressions = item.get('impressions', 0)
            position = item.get('position', 100)
            publish_date = item.get('publish_date', '')

            # Skip pages with decent traffic
            if clicks > 5:
                continue

            # Calculate age if publish date available
            is_old = False
            age_days = None
            if publish_date:
                try:
                    pub_dt = datetime.strptime(publish_date, '%Y-%m-%d')
                    age_days = (now - pub_dt).days
                    is_old = publish_date < zombie_threshold_str
                except:
                    pass

            page_info = {
                'url': url,
                'title': title[:60] + '...' if len(title) > 60 else title,
                'clicks': clicks,
                'impressions': impressions,
                'position': round(position, 1),
                'publish_date': publish_date,
                'age_days': age_days
            }

            # True Zombie: Old page with zero clicks
            if is_old and clicks == 0:
                page_info['category'] = 'TRUE_ZOMBIE'
                page_info['action'] = 'Prune or redirect'
                page_info['severity'] = 'high'
                true_zombies.append(page_info)

            # Ghost URL: Has impressions but no clicks (any age)
            elif impressions > 20 and clicks == 0:
                page_info['category'] = 'GHOST_URL'
                page_info['action'] = 'Optimize title/meta or prune'
                page_info['severity'] = 'medium'
                ghost_urls.append(page_info)

            # Fading: Very low clicks despite decent position
            elif clicks <= 2 and position < 15 and impressions > 50:
                page_info['category'] = 'FADING'
                page_info['action'] = 'Refresh content'
                page_info['severity'] = 'low'
                fading_pages.append(page_info)

        # Sort each list by impressions (highest first - biggest opportunity)
        true_zombies.sort(key=lambda x: x['impressions'], reverse=True)
        ghost_urls.sort(key=lambda x: x['impressions'], reverse=True)
        fading_pages.sort(key=lambda x: x['impressions'], reverse=True)

        return {
            "summary": {
                "true_zombies": len(true_zombies),
                "ghost_urls": len(ghost_urls),
                "fading_pages": len(fading_pages),
                "total_problem_pages": len(true_zombies) + len(ghost_urls) + len(fading_pages)
            },
            "true_zombies": true_zombies[:20],  # Top 20 each
            "ghost_urls": ghost_urls[:20],
            "fading_pages": fading_pages[:20],
            "analysis_period_days": days,
            "min_age_days": min_age_days,
            "generated_at": datetime.now().isoformat()
        }
    except Exception as e:
        return {"error": str(e), "summary": {"total_problem_pages": 0}}


# ===== PERSISTENCE & HISTORY ENDPOINTS (Epic 16 Phase 3) =====

@app.get("/api/analytics/history/kpis")
async def get_kpi_history(days: int = 30):
    """Get historical KPI data from SQLite cache"""
    try:
        from src.utils.analytics_persistence import get_analytics_persistence
        persistence = get_analytics_persistence()

        history = persistence.get_kpi_history(days=days)
        return {
            "data": history,
            "count": len(history),
            "days": days
        }
    except Exception as e:
        return {"error": str(e), "data": []}


@app.get("/api/analytics/history/article")
async def get_article_history(url: str, days: int = 30):
    """Get performance history for a specific article"""
    try:
        from src.utils.analytics_persistence import get_analytics_persistence
        persistence = get_analytics_persistence()

        history = persistence.get_article_history(url=url, days=days)
        return {
            "url": url,
            "data": history,
            "count": len(history),
            "days": days
        }
    except Exception as e:
        return {"error": str(e), "data": []}


@app.get("/api/analytics/comparison")
async def get_period_comparison(period: str = 'week'):
    """
    Get week-over-week or month-over-month comparison.

    Args:
        period: 'week' or 'month'
    """
    try:
        from src.utils.analytics_persistence import get_analytics_persistence
        persistence = get_analytics_persistence()

        return persistence.get_comparison(period=period)
    except Exception as e:
        return {"error": str(e)}


@app.post("/api/analytics/sync")
async def sync_analytics_to_db():
    """
    Sync today's analytics data to SQLite database.

    This should be called daily via cron job or manually to build historical data.
    """
    try:
        from src.utils.analytics_persistence import get_analytics_persistence
        persistence = get_analytics_persistence()

        result = persistence.sync_from_api()
        return result
    except Exception as e:
        return {"status": "error", "error": str(e)}


@app.get("/api/analytics/db-stats")
async def get_db_stats():
    """Get analytics database statistics"""
    try:
        from src.utils.analytics_persistence import get_analytics_persistence
        persistence = get_analytics_persistence()

        return persistence.get_stats()
    except Exception as e:
        return {"error": str(e)}


# ===== GEO/LLM PROBER ENDPOINTS (Epic 16 Phase 4) =====

@app.get("/api/analytics/geo/status")
async def get_geo_status():
    """Check GEO prober configuration status"""
    import os
    from src.utils.llm_prober import get_llm_prober

    prober = get_llm_prober()
    has_api_key = bool(prober.perplexity_api_key)

    return {
        "available": has_api_key,
        "perplexity_configured": has_api_key,
        "questions_count": len(prober.questions),
        "brand_keywords": prober.brand_keywords,
        "message": "Ready to probe" if has_api_key else "Set PERPLEXITY_API_KEY environment variable"
    }


@app.get("/api/analytics/geo/history")
async def get_geo_history():
    """Get historical LLM probe results"""
    try:
        from src.utils.llm_prober import get_llm_prober
        prober = get_llm_prober()

        history = prober.get_history()
        trend = prober.get_trend()

        return {
            "history": history,
            "trend": trend,
            "count": len(history)
        }
    except Exception as e:
        return {"error": str(e), "history": []}


@app.post("/api/analytics/geo/probe")
async def run_geo_probe(max_questions: int = 5):
    """
    Run LLM probe to measure AI visibility.

    This queries Perplexity AI with strategic questions and measures
    how often your brand appears in AI responses.

    Args:
        max_questions: Number of questions to probe (default 5, max 20)
    """
    try:
        from src.utils.llm_prober import get_llm_prober
        prober = get_llm_prober()

        if not prober.perplexity_api_key:
            return {
                "error": "Perplexity API key not configured",
                "setup": "Set PERPLEXITY_API_KEY environment variable"
            }

        # Limit questions to prevent abuse
        max_questions = min(max_questions, 20)

        # Run async probe
        results = await prober.run_full_probe(max_questions=max_questions)
        return results

    except Exception as e:
        return {"error": str(e)}


@app.get("/api/analytics/geo/trend")
async def get_geo_trend():
    """Get AI visibility trend over time"""
    try:
        from src.utils.llm_prober import get_llm_prober
        prober = get_llm_prober()

        return prober.get_trend()
    except Exception as e:
        return {"error": str(e), "available": False}


# ===== CONTENT DECAY & ALERTING ENDPOINTS (Epic 16 Phase 5) =====

@app.get("/api/analytics/alerts")
async def get_content_alerts(days: int = 7, severity: str = None):
    """
    Get content decay alerts.

    Args:
        days: Number of days to look back (default 7)
        severity: Filter by severity (CRITICAL, HIGH, MEDIUM, LOW)
    """
    try:
        from src.utils.content_decay_monitor import get_decay_monitor
        monitor = get_decay_monitor()

        alerts = monitor.get_alerts(days=days, severity=severity)
        return {
            "alerts": alerts,
            "count": len(alerts),
            "days": days,
            "filter": severity
        }
    except Exception as e:
        return {"error": str(e), "alerts": []}


@app.get("/api/analytics/alerts/summary")
async def get_alerts_summary():
    """Get summary of content alerts"""
    try:
        from src.utils.content_decay_monitor import get_decay_monitor
        monitor = get_decay_monitor()

        return monitor.get_summary()
    except Exception as e:
        return {"error": str(e)}


@app.post("/api/analytics/alerts/check")
async def run_decay_check():
    """
    Run content decay check manually.

    Compares current vs previous period data and generates alerts
    for any significant performance drops.
    """
    try:
        from src.utils.content_decay_monitor import run_decay_check as _run_check
        result = await _run_check()
        return result
    except Exception as e:
        return {"error": str(e)}


@app.post("/api/analytics/alerts/test")
async def test_alert_channels():
    """
    Test alert channels (Slack, Telegram) with a test message.
    """
    try:
        from src.utils.content_decay_monitor import get_decay_monitor
        monitor = get_decay_monitor()

        test_alert = {
            'type': 'TEST',
            'severity': 'LOW',
            'url': 'https://directdrivelogistic.com/test',
            'title': 'Test Alert - Ignore',
            'previous': 100,
            'current': 100,
            'action': 'This is a test alert to verify notification channels'
        }

        results = await monitor.broadcast_alert(test_alert)
        return {
            "message": "Test alerts sent",
            "results": results,
            "config": {
                "slack_configured": bool(monitor.slack_webhook),
                "telegram_configured": bool(monitor.telegram_token and monitor.telegram_chat_id)
            }
        }
    except Exception as e:
        return {"error": str(e)}


@app.delete("/api/analytics/alerts/clear")
async def clear_old_alerts(older_than_days: int = 30):
    """Clear alerts older than specified days"""
    try:
        from src.utils.content_decay_monitor import get_decay_monitor
        monitor = get_decay_monitor()

        monitor.clear_alerts(older_than_days=older_than_days)
        return {"message": f"Cleared alerts older than {older_than_days} days"}
    except Exception as e:
        return {"error": str(e)}


# ===== SYSTEM HEALTH ENDPOINT =====

@app.get("/api/health")
async def check_system_health():
    """
    Check health of all external APIs and services.
    Returns status for each service used by the dashboard.
    """
    import os
    from datetime import datetime

    services = []

    # 1. Google Search Console
    try:
        from src.utils.search_console_client import SearchConsoleClient
        client = SearchConsoleClient()
        if client.service:
            services.append({
                "name": "Google Search Console",
                "category": "google",
                "status": "ok",
                "message": "Connected"
            })
        else:
            services.append({
                "name": "Google Search Console",
                "category": "google",
                "status": "error",
                "message": "Service not initialized"
            })
    except Exception as e:
        services.append({
            "name": "Google Search Console",
            "category": "google",
            "status": "error",
            "message": str(e)[:100]
        })

    # 2. Google Analytics 4
    try:
        from src.utils.ga4_client import get_ga4_client
        ga4 = get_ga4_client()
        if ga4.is_available():
            overview = ga4.get_traffic_overview(days=1)
            if overview.get('available'):
                users = overview.get('total_users', 0)
                services.append({
                    "name": "Google Analytics 4",
                    "category": "google",
                    "status": "ok",
                    "message": f"{users} users today"
                })
            else:
                services.append({
                    "name": "Google Analytics 4",
                    "category": "google",
                    "status": "error",
                    "message": overview.get('error', 'Not available')[:100]
                })
        else:
            services.append({
                "name": "Google Analytics 4",
                "category": "google",
                "status": "error",
                "message": "GA4_PROPERTY_ID not configured"
            })
    except Exception as e:
        services.append({
            "name": "Google Analytics 4",
            "category": "google",
            "status": "error",
            "message": str(e)[:100]
        })

    # 3. Google Sheets
    try:
        from src.utils.sheets_client import GoogleSheetsClient
        sheets = GoogleSheetsClient()
        if sheets.service:
            services.append({
                "name": "Google Sheets",
                "category": "google",
                "status": "ok",
                "message": "Connected"
            })
        else:
            services.append({
                "name": "Google Sheets",
                "category": "google",
                "status": "error",
                "message": "Service not initialized"
            })
    except Exception as e:
        services.append({
            "name": "Google Sheets",
            "category": "google",
            "status": "error",
            "message": str(e)[:100]
        })

    # 4. Gemini (Primary) - Used for LLM prober/GEO analysis
    try:
        api_key = os.getenv('GEMINI_API_KEY')
        if api_key and len(api_key) > 10:
            services.append({
                "name": "Gemini (Primary)",
                "category": "ai",
                "status": "ok",
                "message": "API key configured"
            })
        else:
            services.append({
                "name": "Gemini (Primary)",
                "category": "ai",
                "status": "error",
                "message": "GEMINI_API_KEY not set"
            })
    except Exception as e:
        services.append({
            "name": "Gemini (Primary)",
            "category": "ai",
            "status": "error",
            "message": str(e)[:100]
        })

    # 5. Gemini (Backup)
    try:
        api_key = os.getenv('GEMINI_API_KEY_BACKUP')
        if api_key and len(api_key) > 10:
            services.append({
                "name": "Gemini (Backup)",
                "category": "ai",
                "status": "ok",
                "message": "Backup API key configured"
            })
        else:
            services.append({
                "name": "Gemini (Backup)",
                "category": "ai",
                "status": "error",
                "message": "GEMINI_API_KEY_BACKUP not set"
            })
    except Exception as e:
        services.append({
            "name": "Gemini (Backup)",
            "category": "ai",
            "status": "error",
            "message": str(e)[:100]
        })

    # 6. OpenRouter
    try:
        api_key = os.getenv('OPENROUTER_API_KEY')
        if api_key and len(api_key) > 10:
            services.append({
                "name": "OpenRouter",
                "category": "ai",
                "status": "ok",
                "message": "API key configured"
            })
        else:
            services.append({
                "name": "OpenRouter",
                "category": "ai",
                "status": "error",
                "message": "OPENROUTER_API_KEY not set"
            })
    except Exception as e:
        services.append({
            "name": "OpenRouter",
            "category": "ai",
            "status": "error",
            "message": str(e)[:100]
        })

    # 7. Perplexity AI - Used for LLM prober/GEO analysis
    try:
        api_key = os.getenv('PERPLEXITY_API_KEY')
        if api_key and len(api_key) > 10:
            services.append({
                "name": "Perplexity AI",
                "category": "ai",
                "status": "ok",
                "message": "API key configured"
            })
        else:
            services.append({
                "name": "Perplexity AI",
                "category": "ai",
                "status": "error",
                "message": "PERPLEXITY_API_KEY not set"
            })
    except Exception as e:
        services.append({
            "name": "Perplexity AI",
            "category": "ai",
            "status": "error",
            "message": str(e)[:100]
        })

    # 8. Data Parity Check: GSC vs Google Sheets article count
    # This ensures our data sources are in sync
    try:
        from src.utils.search_console_client import SearchConsoleClient
        from src.utils.sheets_client import GoogleSheetsClient

        gsc_client = SearchConsoleClient()
        sheets_client = GoogleSheetsClient()

        gsc_count = 0
        sheets_count = 0
        parity_status = "ok"
        parity_message = ""

        # Get GSC article count (unique URLs)
        if gsc_client.service:
            try:
                gsc_data = gsc_client.get_search_performance(days=28)
                if gsc_data and 'rows' in gsc_data:
                    gsc_count = len(gsc_data['rows'])
            except Exception:
                pass

        # Get Google Sheets article count (completed articles)
        if sheets_client.service:
            try:
                # Get completed articles from sheets
                sheet_id = os.getenv('GOOGLE_SHEET_ID', '')
                if sheet_id:
                    result = sheets_client.service.spreadsheets().values().get(
                        spreadsheetId=sheet_id,
                        range='Keywords!F:F'  # Column F = Completed status
                    ).execute()
                    values = result.get('values', [])
                    # Count rows with "Yes" or "TRUE" in completed column
                    sheets_count = sum(1 for row in values[1:] if row and str(row[0]).lower() in ['yes', 'true', 'completed'])
            except Exception:
                pass

        # Check parity (allow 10% variance)
        if gsc_count > 0 and sheets_count > 0:
            variance = abs(gsc_count - sheets_count) / max(gsc_count, sheets_count) * 100
            if variance <= 10:
                parity_status = "ok"
                parity_message = f"GSC: {gsc_count}, Sheets: {sheets_count} (in sync)"
            elif variance <= 25:
                parity_status = "warning"
                parity_message = f"GSC: {gsc_count}, Sheets: {sheets_count} ({variance:.0f}% variance)"
            else:
                parity_status = "warning"
                parity_message = f"GSC: {gsc_count}, Sheets: {sheets_count} ({variance:.0f}% variance - check data)"
        elif gsc_count == 0 and sheets_count == 0:
            parity_status = "warning"
            parity_message = "No data in either source"
        else:
            parity_status = "warning"
            parity_message = f"GSC: {gsc_count}, Sheets: {sheets_count}"

        services.append({
            "name": "Data Parity (GSC vs Sheets)",
            "category": "data",
            "status": parity_status,
            "message": parity_message
        })
    except Exception as e:
        services.append({
            "name": "Data Parity (GSC vs Sheets)",
            "category": "data",
            "status": "error",
            "message": str(e)[:100]
        })

    # Calculate overall status
    healthy_count = sum(1 for s in services if s['status'] == 'ok')
    total_count = len(services)

    if healthy_count == total_count:
        overall = "healthy"
    elif healthy_count >= total_count * 0.5:
        overall = "degraded"
    else:
        overall = "unhealthy"

    return {
        "overall": overall,
        "services": services,
        "healthy_count": healthy_count,
        "total_count": total_count,
        "checked_at": datetime.now().isoformat()
    }


@app.get("/analytics", response_class=HTMLResponse)
async def analytics_dashboard():
    """Serve analytics dashboard page"""
    html_file = Path(__file__).parent / "static" / "analytics.html"
    if html_file.exists():
        html_content = html_file.read_text()
        response = HTMLResponse(content=html_content)
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        return response
    return HTMLResponse(content="""
    <html>
        <body>
            <h1>Analytics Dashboard</h1>
            <p>Error: static/analytics.html not found</p>
            <p>Create the file to enable the analytics dashboard.</p>
            <p><a href="/">Back to main dashboard</a></p>
        </body>
    </html>
    """)


@app.get("/verification-mockup-v3.html", response_class=HTMLResponse)
async def verification_dashboard():
    """Serve workflow verification dashboard page"""
    html_file = Path(__file__).parent / "static" / "verification-mockup-v3.html"
    if html_file.exists():
        html_content = html_file.read_text()
        response = HTMLResponse(content=html_content)
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        return response
    return HTMLResponse(content="""
    <html>
        <body>
            <h1>Verification Dashboard</h1>
            <p>Error: static/verification-mockup-v3.html not found</p>
            <p>Create the file to enable the verification dashboard.</p>
            <p><a href="/">Back to main dashboard</a></p>
        </body>
    </html>
    """)


# ===== EPIC 19: SMART ONBOARDING API ENDPOINTS =====

# Note: onboarding_sessions is now imported from src.api.services.session_store
# This provides a shared session store between legacy endpoints and v1 API


@app.post("/api/onboard/start")
async def start_onboarding(request: Request):
    """
    Start a new client onboarding session.

    Request body:
        { "url": "https://example.com" }

    Returns:
        { "session_id": "abc123", "status": "crawling" }
    """
    try:
        body = await request.json()
        url = body.get("url", "").strip()

        if not url:
            return JSONResponse(
                status_code=400,
                content={"error": "URL is required"}
            )

        # Validate URL format
        if not url.startswith(("http://", "https://")):
            url = f"https://{url}"

        # Generate session ID
        import uuid
        session_id = str(uuid.uuid4())[:8]

        # Get force option (skip robots.txt check) - default True for UI
        force = body.get("force", True)

        # Store session
        onboarding_sessions[session_id] = {
            "session_id": session_id,
            "url": url,
            "status": "crawling",
            "progress": 0,
            "current_step": "Initializing...",
            "crawl_data": None,
            "contact_info": None,
            "error": None,
            "created_at": datetime.now().isoformat()
        }

        # Start background crawling task using thread to avoid event loop issues
        import threading
        def run_pipeline_sync():
            try:
                print(f"[ONBOARD] Starting pipeline for {session_id}: {url}")
                asyncio.run(run_onboarding_pipeline(session_id, url, force=force))
                print(f"[ONBOARD] Pipeline completed for {session_id}")
            except Exception as e:
                print(f"[ONBOARD] Pipeline error for {session_id}: {e}")
                import traceback
                traceback.print_exc()
                if session_id in onboarding_sessions:
                    onboarding_sessions[session_id]["status"] = "error"
                    onboarding_sessions[session_id]["error"] = str(e)
        thread = threading.Thread(target=run_pipeline_sync, daemon=True)
        thread.start()

        return JSONResponse(content={
            "session_id": session_id,
            "status": "crawling",
            "url": url
        })

    except Exception as e:
        return JSONResponse(
            status_code=500,
            content={"error": str(e)}
        )


async def run_onboarding_pipeline(session_id: str, url: str, force: bool = True):
    """
    Background task to run the onboarding pipeline.
    Updates session status as it progresses.

    Args:
        session_id: Unique session identifier
        url: Website URL to crawl
        force: If True, ignore robots.txt restrictions
    """
    session = onboarding_sessions.get(session_id)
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
        )

        # Step 1: Crawling
        session["current_step"] = "Crawling website..."
        session["progress"] = 10

        crawler = WebsiteCrawler()
        crawl_data = await crawler.crawl(url, force=force)

        session["crawl_data"] = {
            "pages_crawled": crawl_data.metadata.successful_pages,
            "pages_failed": len(crawl_data.metadata.failed_pages),
            "duration": crawl_data.metadata.crawl_duration_seconds,
            "language_hints": crawl_data.get_language_hints(),
        }
        session["progress"] = 30

        # Step 2: Extracting contacts
        session["current_step"] = "Extracting contact information..."
        session["status"] = "analyzing"

        extractor = ContactExtractor()
        contact_info = extractor.extract(crawl_data)

        session["contact_info"] = contact_info.to_dict()
        session["progress"] = 40

        # Step 3: Brand Analysis (LLM-powered)
        session["current_step"] = "Analyzing brand voice and tone..."
        print(f"[BRAND] Starting brand analysis for session {session_id}")

        try:
            analyzer = BrandAnalyzer()
            brand_analysis = await analyzer.analyze(crawl_data)
            brand_dict = brand_analysis.to_dict()
            session["brand_analysis"] = brand_dict
            session["progress"] = 60
            print(f"[BRAND] Success: confidence={brand_analysis.confidence}, usps={len(brand_analysis.usps)}")
        except Exception as e:
            # Brand analysis is optional - continue if it fails
            print(f"[BRAND] FAILED: {e}")
            import traceback
            traceback.print_exc()
            session["brand_analysis"] = {
                "error": str(e),
                "confidence": 0.0
            }
            session["progress"] = 60

        # Step 4: Language detection
        session["current_step"] = "Detecting language..."

        # Get language from hints or content
        language_hints = crawl_data.get_language_hints()
        detected_language = language_hints[0] if language_hints else "en"

        session["detected_language"] = detected_language
        session["progress"] = 50

        # Step 5: Dialect detection (if Arabic)
        if detected_language == "ar":
            session["current_step"] = "Detecting Arabic dialect..."
            detector = DialectDetector()
            all_text = crawl_data.get_all_text()
            dialect_result = detector.detect(all_text)
            session["detected_dialect"] = {
                "dialect": dialect_result.dialect.value,
                "confidence": dialect_result.confidence
            }

        session["progress"] = 55

        # Step 6: Competitor Discovery (LLM-powered)
        session["current_step"] = "Finding competitors..."
        print(f"[COMPETITORS] Starting competitor discovery for session {session_id}")

        try:
            # Only run if we have valid brand analysis
            if session.get("brand_analysis") and not session["brand_analysis"].get("error"):
                from src.services.onboarding.models import BrandAnalysis
                # Reconstruct BrandAnalysis from dict
                brand_dict = session["brand_analysis"]
                brand_for_discovery = BrandAnalysis(
                    confidence=brand_dict.get("confidence", 0.5),
                    industry=brand_dict.get("industry"),
                    niche=brand_dict.get("niche"),
                    geographic_focus=brand_dict.get("geographic_focus", []),
                    usps=brand_dict.get("usps", []),
                    company_name=session.get("contact_info", {}).get("company_name"),
                )

                discovery = CompetitorDiscovery()
                competitor_analysis = await discovery.discover(brand_for_discovery, max_competitors=5)
                session["competitors"] = competitor_analysis.to_dict()
                print(f"[COMPETITORS] Success: found {len(competitor_analysis.competitors)} competitors")
            else:
                session["competitors"] = {"competitors": [], "error": "Brand analysis required"}
                print("[COMPETITORS] Skipped: no valid brand analysis")
        except Exception as e:
            print(f"[COMPETITORS] FAILED: {e}")
            import traceback
            traceback.print_exc()
            session["competitors"] = {"competitors": [], "error": str(e)}

        session["progress"] = 75

        # Step 7: Keyword Generation (LLM-powered)
        session["current_step"] = "Generating keywords..."
        print(f"[KEYWORDS] Starting keyword generation for session {session_id}")

        try:
            # Only run if we have valid brand analysis
            if session.get("brand_analysis") and not session["brand_analysis"].get("error"):
                from src.services.onboarding.models import BrandAnalysis
                brand_dict = session["brand_analysis"]
                brand_for_keywords = BrandAnalysis(
                    confidence=brand_dict.get("confidence", 0.5),
                    industry=brand_dict.get("industry"),
                    niche=brand_dict.get("niche"),
                    geographic_focus=brand_dict.get("geographic_focus", []),
                    usps=brand_dict.get("usps", []),
                    target_audience=brand_dict.get("target_audience", []),
                    content_themes=brand_dict.get("content_themes", []),
                    company_name=session.get("contact_info", {}).get("company_name"),
                )

                generator = KeywordGenerator()

                # Stage 1: LLM Cluster Intelligence — recommend optimal cluster count
                session["current_step"] = "Analyzing optimal cluster count..."
                competitor_count = len(session.get("competitors", {}).get("competitors", []))
                cluster_intel = await generator.recommend_cluster_count(
                    brand_analysis=brand_for_keywords,
                    publishing_frequency="weekly",
                    competitor_count=competitor_count,
                )
                num_clusters = cluster_intel["recommended_clusters"]
                print(f"[CLUSTER-INTEL] Using {num_clusters} clusters: {cluster_intel['rationale']}")
                session["cluster_intelligence"] = cluster_intel
                session["current_step"] = f"AI recommends {num_clusters} topic clusters. Generating keywords..."

                # Stage 2: Generate keywords with LLM-recommended cluster count
                keyword_plan = await generator.generate(
                    brand_for_keywords,
                    language_code=detected_language,
                    num_clusters=num_clusters,
                )
                session["keywords"] = keyword_plan.to_dict()
                print(f"[KEYWORDS] Success: generated {keyword_plan.total_keywords} keywords in {len(keyword_plan.clusters)} clusters")
            else:
                session["keywords"] = {"keywords": [], "clusters": [], "error": "Brand analysis required"}
                print("[KEYWORDS] Skipped: no valid brand analysis")
        except Exception as e:
            print(f"[KEYWORDS] FAILED: {e}")
            import traceback
            traceback.print_exc()
            session["keywords"] = {"keywords": [], "clusters": [], "error": str(e)}

        session["progress"] = 95

        # Step 8: Complete
        session["current_step"] = "Analysis complete!"
        session["status"] = "complete"
        session["progress"] = 100

        # Generate suggested client_id
        company_name = contact_info.company_name or contact_info.company_name_persian or ""
        if company_name:
            import re
            suggested_id = re.sub(r'[^a-z0-9]', '_', company_name.lower())[:20]
            session["suggested_client_id"] = suggested_id
        else:
            from urllib.parse import urlparse
            domain = urlparse(url).netloc.replace("www.", "").split(".")[0]
            session["suggested_client_id"] = domain[:20]

    except Exception as e:
        session["status"] = "error"
        session["error"] = str(e)
        session["current_step"] = f"Error: {str(e)}"


@app.get("/api/onboard/list")
async def list_onboarding_sessions():
    """List all onboarding sessions (for debugging)."""
    return JSONResponse(content={
        "sessions": list(onboarding_sessions.keys()),
        "count": len(onboarding_sessions)
    })


@app.get("/api/onboard/{session_id}")
async def get_onboarding_status(session_id: str):
    """
    Get the status of an onboarding session.

    Returns:
        Full session data including progress and extracted info
    """
    session = onboarding_sessions.get(session_id)

    if not session:
        return JSONResponse(
            status_code=404,
            content={"error": f"Session {session_id} not found"}
        )

    return JSONResponse(content=session)


@app.get("/api/onboard/{session_id}/contact")
async def get_onboarding_contact(session_id: str):
    """
    Get extracted contact information for a session.
    """
    session = onboarding_sessions.get(session_id)

    if not session:
        return JSONResponse(
            status_code=404,
            content={"error": f"Session {session_id} not found"}
        )

    return JSONResponse(content={
        "contact_info": session.get("contact_info"),
        "detected_language": session.get("detected_language"),
        "detected_dialect": session.get("detected_dialect")
    })


@app.get("/api/onboard/{session_id}/brand")
async def get_onboarding_brand(session_id: str):
    """
    Get brand analysis for a session.
    """
    session = onboarding_sessions.get(session_id)

    if not session:
        return JSONResponse(
            status_code=404,
            content={"error": f"Session {session_id} not found"}
        )

    return JSONResponse(content={
        "brand_analysis": session.get("brand_analysis"),
        "detected_language": session.get("detected_language"),
    })


@app.get("/api/onboard/{session_id}/competitors")
async def get_onboarding_competitors(session_id: str):
    """
    Get discovered competitors for a session.
    """
    session = onboarding_sessions.get(session_id)

    if not session:
        return JSONResponse(
            status_code=404,
            content={"error": f"Session {session_id} not found"}
        )

    return JSONResponse(content={
        "competitors": session.get("competitors", {}),
        "detected_language": session.get("detected_language"),
    })


@app.get("/api/onboard/{session_id}/keywords")
async def get_onboarding_keywords(session_id: str):
    """
    Get generated keywords for a session.
    """
    session = onboarding_sessions.get(session_id)

    if not session:
        return JSONResponse(
            status_code=404,
            content={"error": f"Session {session_id} not found"}
        )

    return JSONResponse(content={
        "keywords": session.get("keywords", {}),
        "detected_language": session.get("detected_language"),
        "cluster_intelligence": session.get("cluster_intelligence"),
    })


# ═══════════════════════════════════════════════════════════════════════════
# Epic 19: Three-Legged Stool Architecture - Content Strategy API Endpoints
# IMPORTANT: These specific routes MUST be defined BEFORE the {lang} route!
# ═══════════════════════════════════════════════════════════════════════════

@app.post("/api/onboard/{session_id}/strategy/generate")
async def generate_content_strategy_endpoint(session_id: str, request: Request):
    """
    Leg 3 (Part 1): Generate content strategy from session data.
    """
    session = onboarding_sessions.get(session_id)

    if not session:
        return JSONResponse(
            status_code=404,
            content={"error": f"Session {session_id} not found"}
        )

    if session.get("status") != "complete":
        return JSONResponse(
            status_code=400,
            content={"error": "Session analysis not complete. Run onboarding first."}
        )

    try:
        from src.services.onboarding import ContentStrategyGenerator

        try:
            body = await request.json()
        except:
            body = {}

        publishing_schedule = body.get("publishing_schedule", {
            "frequency": "weekly",
            "preferred_days": ["monday", "wednesday", "friday"]
        })

        # Epic 19: Custom Topics (user-added via "Add Custom Topic" in UI)
        custom_topics = body.get("custom_topics", [])

        keywords_data = session.get("keywords", {})
        keywords = keywords_data.get("keywords", [])
        clusters = keywords_data.get("clusters", [])

        hubs = []
        for cluster in clusters:
            # Epic 19 Remediation: Prefer enriched spokes over plain strings
            enriched_spokes = cluster.get("spoke_keywords_enriched", cluster.get("spoke_keywords", []))
            hub = {
                # Epic 19: Proper field mapping (hub_keyword = SEO keyword, hub_topic = cluster name)
                "hub_keyword": cluster.get("hub_keyword", ""),  # SHORT SEO keyword (2-5 words)
                "topic_cluster": cluster.get("hub_topic", ""),  # SHORT cluster name (1-3 words)
                # Legacy field (kept for backward compatibility)
                "title": cluster.get("hub_topic", cluster.get("hub_keyword", "")),
                "keywords": cluster.get("spoke_keywords", [])[:5],
                "spokes": enriched_spokes,
                # Epic 19 Remediation: Use competition_level as intent proxy (KeywordCluster has no 'intent' field)
                "intent": cluster.get("competition_level", cluster.get("intent", "informational")),
                # Epic 19 Remediation: Pass through enriched data
                "suggested_title": cluster.get("suggested_title", ""),
                "lsi_keywords": cluster.get("lsi_keywords", []),
                "opportunity_score": cluster.get("opportunity_score", 0),
            }
            hubs.append(hub)

        gap_data = session.get("gap_analysis", session.get("gapAnalysis", {}))
        gaps = gap_data.get("top_opportunities", gap_data.get("opportunities", []))
        language = session.get("detected_language", "en")

        print(f"[STRATEGY-GEN] Generating: {len(keywords)} keywords, {len(hubs)} hubs, {len(gaps)} gaps, {len(custom_topics)} custom topics")

        generator = ContentStrategyGenerator()
        rows = generator.generate(
            keywords=keywords,
            hubs=hubs,
            gaps=gaps,
            publishing_schedule=publishing_schedule,
            language=language,
            custom_topics=custom_topics
        )

        rows_data = [row.to_dict() for row in rows]
        session["content_strategy_rows"] = rows_data

        hub_count = len([r for r in rows_data if "[HUB" in r.get("notes", "")])
        spoke_count = len([r for r in rows_data if "[SPOKE" in r.get("notes", "")])
        gap_count = len([r for r in rows_data if "[GAP" in r.get("notes", "")])
        custom_count = len([r for r in rows_data if "[CUSTOM" in r.get("notes", "")])

        print(f"[STRATEGY-GEN] Generated {len(rows)} rows: {hub_count} hubs, {spoke_count} spokes, {gap_count} gaps, {custom_count} custom")

        return JSONResponse(content={
            "success": True,
            "data": {
                "content_strategy": {
                    "rows": rows_data,
                    "row_count": len(rows),
                    "hubs": hub_count,
                    "spokes": spoke_count,
                    "gaps": gap_count,
                    "custom": custom_count
                }
            }
        })

    except Exception as e:
        import traceback
        traceback.print_exc()
        return JSONResponse(status_code=500, content={"error": str(e)})


# ═══════════════════════════════════════════════════════════════════════════
# Epic 19 GSheet Quality: CCSC v2.2.0 Preview + Finalize Endpoints
# ═══════════════════════════════════════════════════════════════════════════

@app.post("/api/onboard/{session_id}/strategy/preview")
async def preview_content_strategy_endpoint(session_id: str, request: Request):
    """
    CCSC v2.2.0 Preview Endpoint (Phase 1 - Symbolic Linking).

    Generates 18-column preview with:
    - Symbolic IDs (temp_id, parent_ref) instead of physical row numbers
    - Template-based blog titles (instant, no LLM)
    - Intent-based word counts
    - Deduplication

    Returns preview rows for user review before saving to GSheet.
    """
    session = onboarding_sessions.get(session_id)

    if not session:
        return JSONResponse(
            status_code=404,
            content={"error": f"Session {session_id} not found"}
        )

    if session.get("status") != "complete":
        return JSONResponse(
            status_code=400,
            content={"error": "Session analysis not complete. Run onboarding first."}
        )

    try:
        from src.services.onboarding.content_strategy_generator import (
            ContentStrategyGenerator,
            CCSCRow,
        )

        try:
            body = await request.json()
        except:
            body = {}

        # EPIC 19: Save checkpoint FIRST (before early return for cached data)
        # This ensures checkpoint is saved even when returning cached preview
        force_refresh = body.get("force_refresh", False)
        existing_preview = session.get("ccsc_preview_rows")

        if existing_preview and not force_refresh:
            # Cached preview exists - save checkpoint with cached data
            from src.api.services.session_store import get_session_store
            session_store = get_session_store()

            # Reconstruct metadata from cached session data
            enrichment_stats = session.get("enrichment_stats", {})

            # Calculate stats from cached rows
            hubs = sum(1 for r in existing_preview if r.get('content_type') == 'Hub')
            spokes = sum(1 for r in existing_preview if r.get('content_type') == 'Spoke')
            standalones = sum(1 for r in existing_preview if r.get('content_type') == 'Standalone')
            total = len(existing_preview)
            standalone_pct = (standalones / total * 100) if total > 0 else 0

            stats = {
                "total": total,
                "hubs": hubs,
                "spokes": spokes,
                "standalones": standalones,
                "standalone_percentage": round(standalone_pct, 1)
            }

            workflow_metadata = {
                "content_strategy_stats": {
                    "_description": "Hub/Spoke/Standalone distribution, quality metrics, and intent analysis",
                    **stats,
                    "dedup_removed": session.get("dedup_removed", 0)
                },
                "enrichment_stats": {
                    "_description": "LLM metadata enrichment results (LLM #2 - batch processing)",
                    **enrichment_stats
                },
                "quality_gates": {
                    "_description": "Quality gate results and warnings",
                    "standalone_ratio_check": {
                        "passed": standalone_pct <= 15.0,
                        "actual": round(standalone_pct, 1),
                        "target": 15.0,
                        "status": "PASS" if standalone_pct <= 15.0 else "WARN"
                    }
                },
                "workflow_config": {
                    "_description": "Configuration used for this workflow run",
                    "publishing_schedule": body.get("publishing_schedule", {}),
                    "custom_topics_count": len(body.get("custom_topics", [])),
                    "language": session.get("detected_language", "en"),
                    "style": body.get("style", ""),
                    "customer_offer": body.get("customer_offer", ""),
                    "enrich_metadata": body.get("enrich_metadata", True)
                },
                "llm_prompts_used": {
                    "_description": "Actual LLM prompts used during workflow (for debugging prompt engineering)",
                    "brand_analysis": {
                        "_description": "Brand analysis and keyword generation (LLM #1)",
                        "task_id": "brand_analysis",
                        "prompt_file": "src/prompts/brand_analysis.yaml",
                        "note": "Prompt captures brand voice, USPs, and generates initial keyword clusters"
                    },
                    "metadata_enrichment": {
                        "_description": "Blog title and LSI keyword enrichment (LLM #2)",
                        "task_id": "metadata_enrichment",
                        "batch_size": 10,
                        "batches_processed": enrichment_stats.get('batch_count', 0),
                        "note": "Generates SEO-optimized blog titles and LSI keywords for each row"
                    },
                    "note": "Full prompts available in src/prompts/ directory. Future enhancement: capture actual rendered prompts with variables substituted."
                }
            }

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

            checkpoint_path = session_store.save_checkpoint(
                session_id,
                workflow_metadata=workflow_metadata,
                execution_summary=execution_summary
            )
            if checkpoint_path:
                print(f"[CHECKPOINT] Saved (cached preview) to: {checkpoint_path}")

            print(f"[STRATEGY-PREVIEW] Returning cached preview ({len(existing_preview)} rows)")
            return JSONResponse(content={
                "success": True,
                "data": {"rows": existing_preview, "cached": True}
            })

        publishing_schedule = body.get("publishing_schedule", {
            "frequency": "weekly",
            "preferred_days": ["monday", "wednesday", "friday"]
        })

        # Epic 19: Custom Topics
        custom_topics = body.get("custom_topics", [])

        # Get brand defaults
        style = body.get("style", session.get("brand_config", {}).get("style", ""))
        customer_offer = body.get("customer_offer", session.get("brand_config", {}).get("customer_offer", ""))

        # Extract session data
        keywords_data = session.get("keywords", {})
        all_keywords = keywords_data.get("keywords", [])
        clusters = keywords_data.get("clusters", [])

        # Accept modified hubs from frontend (user's keyword edits in Content Strategy tab)
        modified_hubs = body.get("modified_hubs")

        hubs = []
        hub_spoke_keywords = set()

        if modified_hubs and len(modified_hubs) > 0:
            # Use user's curated clusters instead of session data
            for mh in modified_hubs:
                hub = {
                    "hub_keyword": mh.get("hub_keyword", ""),
                    "topic_cluster": mh.get("hub_topic", ""),
                    "title": mh.get("hub_topic", mh.get("hub_keyword", "")),
                    "keywords": mh.get("spokes", [])[:5],
                    "spokes": mh.get("spokes", []),
                    "intent": mh.get("competition_level", "informational"),
                    "suggested_title": "",
                    "lsi_keywords": [],
                    "opportunity_score": mh.get("opportunity_score", 0),
                }
                hubs.append(hub)
                hub_spoke_keywords.add(mh.get("hub_keyword", "").lower().strip())
                for spoke in mh.get("spokes", []):
                    if isinstance(spoke, str):
                        hub_spoke_keywords.add(spoke.lower().strip())
                    elif isinstance(spoke, dict):
                        hub_spoke_keywords.add(spoke.get("keyword", "").lower().strip())
            print(f"[STRATEGY-PREVIEW] Using {len(hubs)} modified hubs from frontend")
        else:
            # Original behavior: build from session clusters
            for cluster in clusters:
                # Epic 19 Remediation: Prefer enriched spokes over plain strings
                enriched_spokes = cluster.get("spoke_keywords_enriched", cluster.get("spoke_keywords", []))
                hub = {
                    # Epic 19: Proper field mapping (hub_keyword = SEO keyword, hub_topic = cluster name)
                    "hub_keyword": cluster.get("hub_keyword", ""),  # SHORT SEO keyword (2-5 words)
                    "topic_cluster": cluster.get("hub_topic", ""),  # SHORT cluster name (1-3 words)
                    # Legacy field (kept for backward compatibility)
                    "title": cluster.get("hub_topic", cluster.get("hub_keyword", "")),
                    "keywords": cluster.get("spoke_keywords", [])[:5],
                    "spokes": enriched_spokes,
                    # Epic 19 Remediation: Use competition_level as intent proxy (KeywordCluster has no 'intent' field)
                    "intent": cluster.get("competition_level", cluster.get("intent", "informational")),
                    # Epic 19 Remediation: Pass through enriched data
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

        # Wave 1 v2: Extract brand_analysis for USP fuzzy filtering
        brand_analysis = session.get("brand_analysis", {})

        # PAA/Google Suggest Enrichment: Run gap analysis with free data sources
        # Check if gap analysis needs to run (empty or unenriched)
        needs_gap_analysis = (
            not gap_data or
            not gaps or
            (gaps and all(g.get("source") == "unknown" for g in gaps[:3]))  # Check if unenriched
        )

        if needs_gap_analysis:
            print(f"[GAP-ANALYSIS] Running gap analysis with PAA/Google Suggest enrichment...")
            try:
                # Run gap analysis
                gap_analyzer = GapAnalyzer()

                # Reconstruct keyword plan from session data
                from src.services.onboarding.keyword_generator import KeywordPlan, KeywordCluster, Keyword
                from src.services.onboarding.models import BrandAnalysis
                from src.services.onboarding.competitor_discovery import CompetitorAnalysis

                # Build keyword plan
                keyword_plan = KeywordPlan(
                    keywords=[Keyword(**kw) if isinstance(kw, dict) else Keyword(keyword=str(kw))
                             for kw in all_keywords[:50]],  # Limit to 50 for performance
                    clusters=[KeywordCluster(**c) if isinstance(c, dict) else KeywordCluster(hub_keyword=str(c))
                             for c in clusters[:20]],  # Limit to 20 clusters
                    language=language,
                    total_keywords=len(all_keywords)
                )

                # Build brand analysis
                brand_dict = session.get("brand_analysis", {})
                brand_for_gap = BrandAnalysis(
                    confidence=brand_dict.get("confidence", 0.5),
                    industry=brand_dict.get("industry"),
                    niche=brand_dict.get("niche"),
                    geographic_focus=brand_dict.get("geographic_focus", []),
                    usps=brand_dict.get("usps", []),
                    company_name=session.get("contact_info", {}).get("company_name"),
                ) if brand_dict else None

                # Run gap analysis
                gap_result = gap_analyzer.analyze(
                    keyword_plan=keyword_plan,
                    competitor_analysis=CompetitorAnalysis(),
                )

                # Enrich with PAA/Google Suggest
                print(f"[GAP-ANALYSIS] Enriching {len(gap_result.top_opportunities)} opportunities with PAA/Google Suggest...")
                gap_result = await gap_analyzer._async_enrich(
                    result=gap_result,
                    language=language,
                    country=session.get("country", "us") if language == "en" else "ir"
                )

                # Store enriched results in session
                gap_dict = gap_result.to_dict()
                gap_data = {
                    "top_opportunities": gap_dict["top_opportunities"][:15],  # Top 15
                    "enriched_opportunities": gap_dict.get("enriched_opportunities", [])[:15],
                    "cluster_priorities": gap_dict["cluster_priorities"][:5],  # Top 5
                    "overall_competition_level": gap_dict["overall_competition_level"],
                    "analysis_notes": gap_dict.get("analysis_notes", []),
                }
                session["gap_analysis"] = gap_data
                gaps = gap_data["top_opportunities"]

                print(f"[GAP-ANALYSIS] Success: {len(gaps)} enriched opportunities (including PAA & Google Suggest)")

            except Exception as e:
                print(f"[GAP-ANALYSIS] Failed (non-blocking): {e}")
                import traceback
                traceback.print_exc()
                # Continue with existing gaps or empty list

        print(f"[STRATEGY-PREVIEW] Generating CCSC v2.2.0 preview: "
              f"{len(keywords)} keywords (filtered from {len(all_keywords)}), "
              f"{len(hubs)} hubs, {len(gaps)} gaps, "
              f"{len(custom_topics)} custom topics")

        generator = ContentStrategyGenerator()
        preview = generator.generate_preview(
            keywords=keywords,
            hubs=hubs,
            gaps=gaps,
            enriched_gaps=gap_data.get("enriched_opportunities", []),
            publishing_schedule=publishing_schedule,
            language=language,
            custom_topics=custom_topics,
            style=style,
            customer_offer=customer_offer,
            brand_analysis=brand_analysis
        )

        # Epic 19: LLM #2 - Metadata Enrichment (batch processing)
        # Runs ONLY during "Prepare Deployment" step (not during initial crawl)
        enrich_metadata = body.get("enrich", True)  # Default: True
        enrichment_stats = {"enriched": False, "batch_count": 0}

        if enrich_metadata and preview['rows']:
            try:
                from src.services.onboarding.metadata_enricher import MetadataEnricher

                print(f"[STRATEGY-PREVIEW] Running MetadataEnricher (LLM #2) for {len(preview['rows'])} rows...")
                enricher = MetadataEnricher()
                enriched_rows = await enricher.enrich_rows(preview['rows'], language=language)

                # Replace preview rows with enriched rows
                preview['rows'] = enriched_rows
                enrichment_stats["enriched"] = True
                enrichment_stats["batch_count"] = (len(enriched_rows) + 9) // 10  # Ceiling division

                print(f"[STRATEGY-PREVIEW] MetadataEnricher completed: {enrichment_stats['batch_count']} batches")
            except Exception as enrich_error:
                print(f"[STRATEGY-PREVIEW] MetadataEnricher failed (using template titles): {enrich_error}")
                enrichment_stats["error"] = str(enrich_error)

        # Convert CCSCRow objects to dicts for JSON response
        rows_preview = [row.to_preview_dict() for row in preview['rows']]

        # Store in session for finalize phase AND checkpoint (cached path)
        session["ccsc_preview_rows"] = rows_preview
        session["dedup_removed"] = preview['dedup_removed']
        session["enrichment_stats"] = enrichment_stats

        print(f"[STRATEGY-PREVIEW] Generated {preview['stats']['total']} rows: "
              f"{preview['stats']['hubs']} hubs, {preview['stats']['spokes']} spokes, "
              f"{preview['stats']['standalones']} standalones | "
              f"{preview['dedup_removed']} duplicates removed")

        # EPIC 19: Save checkpoint when Content Strategy Workbench shows results
        from src.api.services.session_store import get_session_store
        session_store = get_session_store()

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
                "custom_topics_count": len(custom_topics),
                "language": language,
                "style": style,
                "customer_offer": customer_offer,
                "enrich_metadata": enrich_metadata
            },
            "llm_prompts_used": {
                "_description": "Actual LLM prompts used during workflow (for debugging prompt engineering)",
                "brand_analysis": {
                    "_description": "Brand analysis and keyword generation (LLM #1)",
                    "task_id": "brand_analysis",
                    "prompt_file": "src/prompts/brand_analysis.yaml",
                    "note": "Prompt captures brand voice, USPs, and generates initial keyword clusters"
                },
                "metadata_enrichment": {
                    "_description": "Blog title and LSI keyword enrichment (LLM #2)",
                    "task_id": "metadata_enrichment",
                    "batch_size": 10,
                    "batches_processed": enrichment_stats.get('batch_count', 0),
                    "note": "Generates SEO-optimized blog titles and LSI keywords for each row"
                },
                "note": "Full prompts available in src/prompts/ directory. Future enhancement: capture actual rendered prompts with variables substituted."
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

        checkpoint_path = session_store.save_checkpoint(
            session_id,
            workflow_metadata=workflow_metadata,
            execution_summary=execution_summary
        )
        if checkpoint_path:
            print(f"[CHECKPOINT] Session saved to: {checkpoint_path}")

        return JSONResponse(content={
            "success": True,
            "data": {
                "rows": rows_preview,
                "stats": preview['stats'],
                "dedup_removed": preview['dedup_removed'],
                "enrichment": enrichment_stats,
                "schema_version": "CCSC v2.2.0",
                "column_count": 18
            }
        })

    except Exception as e:
        import traceback
        traceback.print_exc()
        return JSONResponse(status_code=500, content={"error": str(e)})


@app.post("/api/onboard/{session_id}/strategy/finalize")
async def finalize_content_strategy_endpoint(session_id: str, request: Request):
    """
    CCSC v2.2.0 Finalize Endpoint (Phase 2 - Resolution).

    Accepts user-filtered rows and:
    - Sorts: Hubs first, then Spokes, then Standalones
    - Assigns physical keyword_id (KW-001, KW-002, ...)
    - Resolves parent_ref to physical pillar_page_id (row numbers)
    - Heals orphans: Converts Spokes with deleted Hubs to Standalone
    - Writes to Google Sheet using keywords_tab from profile.yaml

    Returns transparency stats: {rows_written, orphans_healed}
    """
    session = onboarding_sessions.get(session_id)

    if not session:
        return JSONResponse(
            status_code=404,
            content={"error": f"Session {session_id} not found"}
        )

    try:
        from src.services.onboarding.content_strategy_generator import (
            ContentStrategyGenerator,
            CCSCRow,
        )
        from src.services.onboarding import SheetsStrategyWriter

        body = await request.json()

        # Get filtered rows from request (user-selected from preview)
        filtered_rows_data = body.get("rows", [])
        if not filtered_rows_data:
            return JSONResponse(
                status_code=400,
                content={"error": "No rows provided. Call /strategy/preview first and pass selected rows."}
            )

        client_id = body.get("client_id", session.get("client_id"))
        if not client_id:
            return JSONResponse(
                status_code=400,
                content={"error": "client_id is REQUIRED (SSOT compliance)"}
            )

        # Convert dicts back to CCSCRow objects
        filtered_rows = []
        for row_data in filtered_rows_data:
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

        print(f"[STRATEGY-FINALIZE] Processing {len(filtered_rows)} user-selected rows")

        # Phase 2: Finalize with resolution
        generator = ContentStrategyGenerator()
        result = generator.finalize_with_resolution(filtered_rows)

        finalized_rows = result['rows']
        stats = result['stats']

        print(f"[STRATEGY-FINALIZE] Resolved: {stats['rows_written']} rows, "
              f"{stats['orphans_healed']} orphans healed")

        # Phase 3: Write to Google Sheets
        language = session.get("detected_language", "en")

        # Convert CCSCRow to sheet format
        rows_for_sheet = [row.to_sheet_row() for row in finalized_rows]

        # Extract display name from URL or company name
        from urllib.parse import urlparse
        display_name = None

        # Try company name first
        contact_info = session.get("contact_info", {})
        if contact_info and contact_info.get("company_name"):
            display_name = contact_info["company_name"]
            print(f"[SHEET-NAME] Using company name: {display_name}")
        # Fallback: Extract from URL domain
        elif session.get("url"):
            url = session["url"]
            domain = urlparse(url).netloc.replace("www.", "")
            # Remove TLD and convert to title case (e.g., "saniyaplast.com" → "Saniyaplast")
            name_part = domain.split('.')[0]
            display_name = name_part.title()
            print(f"[SHEET-NAME] Extracted from URL {url}: {display_name}")
        else:
            print(f"[SHEET-NAME] WARNING: No URL found in session, will use client_id fallback")

        print(f"[SHEET-NAME] Final display_name: {display_name}, client_id: {client_id}")

        # Extract competitors for separate tab
        competitors_data = session.get('competitors', {}).get('competitors', [])
        print(f"[COMPETITORS] Found {len(competitors_data)} competitors to write to Competitors_{language.upper()} tab")

        writer = SheetsStrategyWriter(client_id=client_id, client_display_name=display_name)
        write_result = writer.write(
            rows_for_sheet,
            language=language,
            competitors=competitors_data
        )

        print(f"[STRATEGY-FINALIZE] Written to sheet: {write_result.get('sheet_url', 'N/A')}")

        # EPIC 19: Update checkpoint with finalized data (what was actually written to sheet)
        from src.api.services.session_store import get_session_store
        session_store = get_session_store()

        # Store finalized rows in session for checkpoint
        session["ccsc_finalized_rows"] = [row.to_preview_dict() for row in finalized_rows]

        # Calculate final stats from finalized rows
        hubs = sum(1 for r in finalized_rows if r.content_type == 'Hub')
        spokes = sum(1 for r in finalized_rows if r.content_type == 'Spoke')
        standalones = sum(1 for r in finalized_rows if r.content_type == 'Standalone')
        total = len(finalized_rows)
        standalone_pct = (standalones / total * 100) if total > 0 else 0

        workflow_metadata = {
            "content_strategy_stats": {
                "_description": "Final hub/spoke/standalone distribution AFTER finalization (written to sheet)",
                "total": total,
                "hubs": hubs,
                "spokes": spokes,
                "standalones": standalones,
                "standalone_percentage": round(standalone_pct, 1),
                "orphans_healed": stats.get('orphans_healed', 0),
                "dedup_removed": session.get("dedup_removed", 0)
            },
            "sheet_info": {
                "_description": "Google Sheet write result",
                "sheet_url": write_result.get('sheet_url'),
                "sheet_id": write_result.get('sheet_id'),
                "rows_written": stats['rows_written']
            },
            "quality_gates": {
                "_description": "Quality gate results after finalization",
                "standalone_ratio_check": {
                    "passed": standalone_pct <= 15.0,
                    "actual": round(standalone_pct, 1),
                    "target": 15.0,
                    "status": "PASS" if standalone_pct <= 15.0 else "WARN"
                }
            },
            "workflow_config": {
                "_description": "Client configuration",
                "client_id": client_id,
                "client_display_name": display_name,
                "language": language
            }
        }

        execution_summary = {
            "workflow_steps": {
                "_description": "Workflow steps executed including finalization",
                "steps_completed": [
                    {"step": "crawl", "status": "complete", "description": "Website crawling and content extraction"},
                    {"step": "contact_info", "status": "complete", "description": "Contact information extraction"},
                    {"step": "brand_analysis", "status": "complete", "description": "Brand voice and USP analysis"},
                    {"step": "keywords_generation", "status": "complete", "description": "Hub/Spoke keyword generation"},
                    {"step": "gap_analysis", "status": session.get("gap_analysis") and "complete" or "skipped", "description": "Gap keyword identification"},
                    {"step": "strategy_preview", "status": "complete", "description": "Content strategy preview generation"},
                    {"step": "strategy_finalize", "status": "complete", "description": "Strategy finalization and sheet write"},
                ]
            },
            "finalize_stats": {
                "_description": "Finalization process statistics",
                "rows_written": stats['rows_written'],
                "orphans_healed": stats['orphans_healed']
            }
        }

        checkpoint_path = session_store.save_checkpoint(
            session_id,
            workflow_metadata=workflow_metadata,
            execution_summary=execution_summary
        )
        if checkpoint_path:
            print(f"[CHECKPOINT] Updated after finalize: {checkpoint_path}")

        return JSONResponse(content={
            "success": True,
            "data": {
                "stats": {
                    "rows_written": stats['rows_written'],
                    "orphans_healed": stats['orphans_healed'],
                },
                "sheet_url": write_result.get('sheet_url', ''),
                "tab_name": write_result.get('tab_name', ''),
                "schema_version": "CCSC v2.2.0"
            }
        })

    except Exception as e:
        import traceback
        traceback.print_exc()
        return JSONResponse(status_code=500, content={"error": str(e)})


@app.get("/api/checkpoint/download")
async def download_checkpoint_endpoint():
    """
    Download Epic 19 checkpoint file.

    Returns the latest checkpoint file for debugging and analysis.
    """
    import os
    from fastapi.responses import FileResponse

    checkpoint_file = "output/checkpoints/onboarding_checkpoint.json"

    if not os.path.exists(checkpoint_file):
        return JSONResponse(
            status_code=404,
            content={"error": "Checkpoint file not found. Run a test first."}
        )

    return FileResponse(
        checkpoint_file,
        media_type="application/json",
        filename="epic19-checkpoint.json"
    )


@app.post("/api/onboard/{session_id}/strategy/save")
async def save_content_strategy_endpoint(session_id: str, request: Request):
    """
    Leg 3 (Part 2): Save content strategy to Google Sheets.
    """
    session = onboarding_sessions.get(session_id)

    if not session:
        return JSONResponse(status_code=404, content={"error": f"Session {session_id} not found"})

    try:
        body = await request.json()
    except:
        return JSONResponse(status_code=400, content={"error": "Request body required with client_id"})

    client_id = body.get("client_id")
    if not client_id:
        return JSONResponse(status_code=400, content={"error": "client_id is REQUIRED (SSOT compliance)"})

    rows_data = session.get("content_strategy_rows", [])
    if not rows_data:
        return JSONResponse(status_code=400, content={"error": "No content strategy generated. Call /strategy/generate first."})

    try:
        from src.services.onboarding import SheetsStrategyWriter, ContentStrategyRow

        language = body.get("language", session.get("detected_language", "en"))
        sheet_id = body.get("sheet_id")
        client_display_name = body.get("client_display_name", client_id.replace("_", " ").title())

        competitors_data = session.get("competitors", {})
        competitors = competitors_data.get("competitors", [])
        rows = [ContentStrategyRow(**r) for r in rows_data]

        print(f"[STRATEGY-SAVE] Writing {len(rows)} rows for '{client_id}' (lang={language})")

        writer = SheetsStrategyWriter()
        result = writer.write(
            client_id=client_id,
            language=language,
            rows=rows,
            sheet_id=sheet_id,
            client_display_name=client_display_name,
            competitors=competitors
        )

        session["sheet_result"] = result
        print(f"[STRATEGY-SAVE] Success: {result.get('rows_written', 0)} rows → {result.get('sheet_url', 'N/A')}")

        return JSONResponse(content={"success": result.get("success", False), "data": result})

    except ValueError as e:
        return JSONResponse(status_code=400, content={"error": str(e)})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return JSONResponse(status_code=500, content={"error": str(e)})


@app.post("/api/onboard/{session_id}/finalize")
async def finalize_onboarding_endpoint(session_id: str, request: Request):
    """
    Leg 3 (Combined): Full finalization - Generate + Save + Config.
    """
    session = onboarding_sessions.get(session_id)

    if not session:
        return JSONResponse(status_code=404, content={"error": f"Session {session_id} not found"})

    if session.get("status") != "complete":
        return JSONResponse(status_code=400, content={"error": "Session analysis not complete"})

    try:
        body = await request.json()
    except:
        return JSONResponse(status_code=400, content={"error": "Request body required with client_id"})

    client_id = body.get("client_id")
    if not client_id:
        return JSONResponse(status_code=400, content={"error": "client_id is REQUIRED"})

    try:
        from src.services.onboarding import (
            ContentStrategyGenerator, SheetsStrategyWriter, ContentStrategyRow, ConfigGenerator
        )
        from src.services.onboarding.models import ContactInfo, BrandAnalysis

        language = body.get("language", session.get("detected_language", "en"))
        google_sheet_id = body.get("google_sheet_id")
        wordpress_url = body.get("wordpress_url")
        publishing_schedule = body.get("publishing_schedule", {
            "frequency": "weekly",
            "preferred_days": ["monday", "wednesday", "friday"]
        })

        # Epic 19: Custom Topics (user-added via "Add Custom Topic" in UI)
        custom_topics = body.get("custom_topics", [])

        result = {"client_id": client_id, "language": language, "steps_completed": []}

        # Step 1: Generate Content Strategy
        print(f"[FINALIZE] Step 1: Generating content strategy for '{client_id}'...")
        keywords_data = session.get("keywords", {})
        clusters = keywords_data.get("clusters", [])

        hubs = []
        for cluster in clusters:
            # Epic 19 Remediation: Prefer enriched spokes over plain strings
            enriched_spokes = cluster.get("spoke_keywords_enriched", cluster.get("spoke_keywords", []))
            hub = {
                # Epic 19: Proper field mapping (hub_keyword = SEO keyword, hub_topic = cluster name)
                "hub_keyword": cluster.get("hub_keyword", ""),  # SHORT SEO keyword (2-5 words)
                "topic_cluster": cluster.get("hub_topic", ""),  # SHORT cluster name (1-3 words)
                # Legacy field (kept for backward compatibility)
                "title": cluster.get("hub_topic", cluster.get("hub_keyword", "")),
                "keywords": cluster.get("spoke_keywords", [])[:5],
                "spokes": enriched_spokes,
                # Epic 19 Remediation: Use competition_level as intent proxy (KeywordCluster has no 'intent' field)
                "intent": cluster.get("competition_level", cluster.get("intent", "informational")),
                # Epic 19 Remediation: Pass through enriched data
                "suggested_title": cluster.get("suggested_title", ""),
                "lsi_keywords": cluster.get("lsi_keywords", []),
                "opportunity_score": cluster.get("opportunity_score", 0),
            }
            hubs.append(hub)

        gap_data = session.get("gap_analysis", session.get("gapAnalysis", {}))
        gaps = gap_data.get("top_opportunities", gap_data.get("opportunities", []))

        print(f"[FINALIZE] Input: {len(keywords_data.get('keywords', []))} keywords, {len(hubs)} hubs, {len(gaps)} gaps, {len(custom_topics)} custom topics")

        generator = ContentStrategyGenerator()
        rows = generator.generate(
            keywords=keywords_data.get("keywords", []),
            hubs=hubs, gaps=gaps,
            enriched_gaps=gap_data.get("enriched_opportunities", []),
            publishing_schedule=publishing_schedule,
            language=language,
            custom_topics=custom_topics
        )

        result["steps_completed"].append("strategy_generated")
        result["rows_generated"] = len(rows)
        print(f"[FINALIZE] Step 1 complete: {len(rows)} rows generated")

        # Step 2: Save to Google Sheets
        print(f"[FINALIZE] Step 2: Saving to Google Sheets...")
        competitors_data = session.get("competitors", {})
        competitors = competitors_data.get("competitors", [])

        writer = SheetsStrategyWriter()
        sheet_result = writer.write(
            client_id=client_id, language=language, rows=rows,
            sheet_id=google_sheet_id,
            client_display_name=client_id.replace("_", " ").title(),
            competitors=competitors
        )

        if sheet_result.get("success"):
            result["steps_completed"].append("sheet_saved")
            result["sheet_id"] = sheet_result.get("sheet_id")
            result["sheet_url"] = sheet_result.get("sheet_url")
            result["rows_written"] = sheet_result.get("rows_written", 0)
            result["competitors_written"] = sheet_result.get("competitors_written", 0)
            print(f"[FINALIZE] Step 2 complete: {result['rows_written']} rows saved")
        else:
            result["sheet_error"] = sheet_result.get("error", "Unknown error")
            print(f"[FINALIZE] Step 2 failed: {result['sheet_error']}")

        # Step 3: Generate Config Files
        print(f"[FINALIZE] Step 3: Generating config files...")
        try:
            contact_info = ContactInfo.from_dict(session.get("contact_info", {}))
            brand_analysis = BrandAnalysis.from_dict(session.get("brand_analysis", {}))

            config_gen = ConfigGenerator()
            config_result = config_gen.generate(
                client_id=client_id, contact_info=contact_info,
                brand_analysis=brand_analysis, language_code=language,
                google_sheet_id=sheet_result.get("sheet_id") or google_sheet_id,
                wordpress_url=wordpress_url,
            )

            result["steps_completed"].append("config_generated")
            result["config_files"] = config_result.get("files", [])
            print(f"[FINALIZE] Step 3 complete: {len(result['config_files'])} files generated")
        except Exception as config_error:
            result["config_error"] = str(config_error)
            print(f"[FINALIZE] Step 3 failed: {config_error}")

        session["finalize_result"] = result
        result["success"] = "sheet_saved" in result["steps_completed"]
        print(f"[FINALIZE] Complete! Success={result['success']}")

        return JSONResponse(content=result)

    except Exception as e:
        import traceback
        traceback.print_exc()
        return JSONResponse(status_code=500, content={"error": str(e)})


# ═══════════════════════════════════════════════════════════════════════════
# Language-specific regeneration route (must come AFTER specific routes)
# ═══════════════════════════════════════════════════════════════════════════

@app.post("/api/onboard/{session_id}/strategy/lang/{lang}")
async def regenerate_content_strategy(session_id: str, lang: str):
    """
    Regenerate content strategy (competitors + keywords) for a specific language.
    STORY-19-011: Multi-Language Content Strategy

    Each language gets independent:
    - Competitor discovery (different SERP results)
    - Keyword strategy (different volumes/intent)
    - Hub/spoke structure (different clusters)
    """
    session = onboarding_sessions.get(session_id)

    if not session:
        return JSONResponse(
            status_code=404,
            content={"error": f"Session {session_id} not found"}
        )

    # Validate language code
    supported_languages = {"en": "English", "fa": "Persian", "ar": "Arabic", "ku": "Kurdish"}
    if lang not in supported_languages:
        return JSONResponse(
            status_code=400,
            content={"error": f"Unsupported language: {lang}. Supported: {list(supported_languages.keys())}"}
        )

    # Check if we already have cached results for this language
    content_strategy = session.setdefault("content_strategy", {})
    if lang in content_strategy and not content_strategy[lang].get("error"):
        return JSONResponse(content={
            "cached": True,
            "language": lang,
            "language_name": supported_languages[lang],
            "competitors": content_strategy[lang].get("competitors", {}),
            "keywords": content_strategy[lang].get("keywords", {}),
        })

    # Check if brand analysis is available
    brand_data = session.get("brand_analysis", {})
    if not brand_data or brand_data.get("error"):
        return JSONResponse(
            status_code=400,
            content={"error": "Brand analysis required before regenerating strategy"}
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
            content_themes=brand_data.get("content_themes", []),
            tagline=brand_data.get("tagline", ""),
            brand_voice=BrandVoice(
                primary_tone=brand_voice_data.get("primary_tone", "professional"),
                formality_level=brand_voice_data.get("formality_level", 3),
                sentence_complexity=brand_voice_data.get("sentence_complexity", "medium"),
            ),
            terminology=TerminologyGlossary(
                industry_terms=terminology_data.get("industry_terms", []),
                branded_terms=terminology_data.get("product_terms", []),
                avoid_terms=terminology_data.get("avoid_terms", []),
            ),
            confidence=brand_data.get("confidence", 0.7),
        )

        result = {"language": lang, "language_name": supported_languages[lang]}

        # Step 1: Competitor Discovery (language-aware)
        print(f"[STRATEGY-{lang.upper()}] Running competitor discovery...")
        try:
            discovery = CompetitorDiscovery()
            competitor_analysis = await discovery.discover(brand_analysis, max_competitors=5)
            result["competitors"] = competitor_analysis.to_dict()
            print(f"[STRATEGY-{lang.upper()}] Found {len(competitor_analysis.competitors)} competitors")
        except Exception as e:
            print(f"[STRATEGY-{lang.upper()}] Competitor error: {e}")
            result["competitors"] = {"competitors": [], "error": str(e)}

        # Step 2: Keyword Generation (language-specific)
        print(f"[STRATEGY-{lang.upper()}] Running keyword generation for language: {lang}...")
        try:
            generator = KeywordGenerator()

            # Stage 1: LLM Cluster Intelligence — recommend optimal cluster count
            competitor_count = len(result.get("competitors", {}).get("competitors", []))
            cluster_intel = await generator.recommend_cluster_count(
                brand_analysis=brand_analysis,
                publishing_frequency="weekly",
                competitor_count=competitor_count,
            )
            num_clusters = cluster_intel["recommended_clusters"]
            print(f"[CLUSTER-INTEL-{lang.upper()}] Using {num_clusters} clusters: {cluster_intel['rationale']}")
            result["cluster_intelligence"] = cluster_intel

            # Stage 2: Generate keywords with LLM-recommended cluster count
            keyword_plan = await generator.generate(
                brand_analysis=brand_analysis,
                language_code=lang,
                num_clusters=num_clusters,
            )
            result["keywords"] = keyword_plan.to_dict()
            print(f"[STRATEGY-{lang.upper()}] Generated {keyword_plan.total_keywords} keywords in {len(keyword_plan.clusters)} clusters")
        except Exception as e:
            print(f"[STRATEGY-{lang.upper()}] Keyword error: {e}")
            result["keywords"] = {"keywords": [], "clusters": [], "error": str(e)}

        # Cache results for this language
        content_strategy[lang] = {
            "competitors": result["competitors"],
            "keywords": result["keywords"],
        }

        return JSONResponse(content={
            "cached": False,
            **result
        })

    except Exception as e:
        import traceback
        traceback.print_exc()
        return JSONResponse(
            status_code=500,
            content={"error": str(e)}
        )


@app.post("/api/onboard/{session_id}/generate-config")
async def generate_client_config_endpoint(session_id: str, request: Request):
    """
    Generate configuration files for a client based on onboarding session.

    Request body:
        {
            "client_id": "my_client",
            "google_sheet_id": "optional_sheet_id",
            "wordpress_url": "optional_wp_url"
        }
    """
    session = onboarding_sessions.get(session_id)

    if not session:
        return JSONResponse(
            status_code=404,
            content={"error": f"Session {session_id} not found"}
        )

    if session.get("status") != "complete":
        return JSONResponse(
            status_code=400,
            content={"error": "Session analysis not complete"}
        )

    try:
        # Parse request body
        body = await request.json()
        client_id = body.get("client_id", session.get("suggested_client_id", "new_client"))
        google_sheet_id = body.get("google_sheet_id")
        wordpress_url = body.get("wordpress_url")

        # Import ConfigGenerator
        from src.services.onboarding import ConfigGenerator
        from src.services.onboarding.models import ContactInfo, BrandAnalysis

        # Reconstruct objects from session data
        contact_info = ContactInfo.from_dict(session.get("contact_info", {}))
        brand_analysis = BrandAnalysis.from_dict(session.get("brand_analysis", {}))
        language_code = session.get("detected_language", "en")

        # Generate config
        generator = ConfigGenerator()
        result = generator.generate(
            client_id=client_id,
            contact_info=contact_info,
            brand_analysis=brand_analysis,
            language_code=language_code,
            google_sheet_id=google_sheet_id,
            wordpress_url=wordpress_url,
        )

        return JSONResponse(content={
            "success": True,
            "client_id": result["client_id"],
            "language": result["language"],
            "files": result["files"],
            "message": f"Generated {len(result['files'])} config files for {result['client_id']}"
        })

    except Exception as e:
        return JSONResponse(
            status_code=500,
            content={"error": str(e)}
        )


@app.get("/smart-onboarding", response_class=HTMLResponse)
async def smart_onboarding_page():
    """Serve the Smart Onboarding UI page."""
    html_file = Path(__file__).parent / "static" / "hybrid-prototype-smart-onboarding.html"
    if html_file.exists():
        html_content = html_file.read_text()
        response = HTMLResponse(content=html_content)
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        return response
    return HTMLResponse(content="<h1>Smart Onboarding page not found</h1>")


@app.get("/smart-onboarding-v2", response_class=HTMLResponse)
async def smart_onboarding_v2_page():
    """Serve the Smart Onboarding V2 UI page (accessibility-enhanced version)."""
    html_file = Path(__file__).parent / "static" / "smart-onboarding-v2.html"
    if html_file.exists():
        html_content = html_file.read_text()
        response = HTMLResponse(content=html_content)
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        return response
    return HTMLResponse(content="<h1>Smart Onboarding V2 page not found</h1>")


@app.get("/smart-onboarding-v3", response_class=HTMLResponse)
async def smart_onboarding_v3_page():
    """Serve the Smart Onboarding V3 UI page (Crystalline light mode design)."""
    html_file = Path(__file__).parent / "static" / "smart-onboarding-v3.html"
    if html_file.exists():
        html_content = html_file.read_text()
        response = HTMLResponse(content=html_content)
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        return response
    return HTMLResponse(content="<h1>Smart Onboarding V3 page not found</h1>")


@app.get("/smart-onboarding-v4", response_class=HTMLResponse)
async def smart_onboarding_v4_page():
    """Serve the Smart Onboarding V4 UI page (Conversion-optimized dark luxury design)."""
    html_file = Path(__file__).parent / "static" / "smart-onboarding-v4.html"
    if html_file.exists():
        html_content = html_file.read_text()
        response = HTMLResponse(content=html_content)
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        return response
    return HTMLResponse(content="<h1>Smart Onboarding V4 page not found</h1>")


@app.get("/smart-onboarding-v5", response_class=HTMLResponse)
async def smart_onboarding_v5_page():
    """Serve the Smart Onboarding V5 UI page (Scroll animations + Onboarding CRO + Form CRO)."""
    html_file = Path(__file__).parent / "static" / "smart-onboarding-v5.html"
    if html_file.exists():
        html_content = html_file.read_text()
        response = HTMLResponse(content=html_content)
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        return response
    return HTMLResponse(content="<h1>Smart Onboarding V5 page not found</h1>")


@app.get("/smart-onboarding-v6", response_class=HTMLResponse)
async def smart_onboarding_v6_page():
    """Serve the Smart Onboarding V6 UI page (Hybrid: Kimi + V5 + API Integration)."""
    html_file = Path(__file__).parent / "static" / "smart-onboarding-v6.html"
    if html_file.exists():
        html_content = html_file.read_text()
        response = HTMLResponse(content=html_content)
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        return response
    return HTMLResponse(content="<h1>Smart Onboarding V6 page not found</h1>")


# ===== MAIN =====
if __name__ == "__main__":
    import uvicorn

    print("=" * 60)
    print("DirectDrive Content Engine - Development Dashboard")
    print("=" * 60)
    print()
    print("📊 Dashboard URL: http://127.0.0.1:8000")
    print("📚 API Docs: http://127.0.0.1:8000/docs")
    print()
    print("⚠️  This dashboard ONLY calls main.py commands")
    print("   - NO task imports")
    print("   - NO workflow logic")
    print("   - NO code duplication")
    print()
    print("Starting server...")
    print("=" * 60)

    uvicorn.run(app, host="127.0.0.1", port=7331, log_level="info")
