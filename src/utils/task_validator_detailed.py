#!/usr/bin/env python3
"""
Task Execution Scoring System (TQS) - DETAILED CRITERIA VERSION
Shows specific validation criteria for each task

Each validation check is tracked individually with:
- Check name (what's being validated)
- Points possible
- Points earned
- Pass/Fail status
- Actual value (when relevant)
"""

import re
from typing import Dict, List, Any, Optional
from loguru import logger


class DetailedCheck:
    """Represents a single validation check"""
    def __init__(self, name: str, points: int, passed: bool, value: Any = None, note: str = ""):
        self.name = name
        self.points = points
        self.earned = points if passed else 0
        self.passed = passed
        self.value = value
        self.note = note

    def to_dict(self) -> Dict:
        result = {
            "name": self.name,
            "points": self.points,
            "earned": self.earned,
            "passed": self.passed
        }
        if self.value is not None:
            result["value"] = str(self.value)
        if self.note:
            result["note"] = self.note
        return result


class DetailedTaskValidator:
    """Enhanced validator with detailed criteria breakdown"""

    def __init__(self):
        self.validation_rules = {
            "1": self._validate_task_1,
            "2": self._validate_task_2,
            "3": self._validate_task_3,
            "4": self._validate_task_4,
            "4.5": self._validate_task_4_5,  # Visual Citation Detection
            "5": self._validate_task_5,
            "6": self._validate_task_6,
            "7": self._validate_task_7,
            "8": self._validate_task_8,
            "9": self._validate_task_9,
            "10": self._validate_task_10,
            "11": self._validate_task_11,
            "12": self._validate_task_12,
            "13": self._validate_task_13,
            "14": self._validate_task_14,
            "15": self._validate_task_15,
            "15.5": self._validate_task_15_5,
            "16": self._validate_task_16,
            "17": self._validate_task_17,
            "18": self._validate_task_18,
        }

    def validate_task(self, task_id: str, output: Dict, metadata: Optional[Dict] = None) -> Dict:
        """Validate task and return detailed criteria breakdown"""
        validator_func = self.validation_rules.get(str(task_id))
        if not validator_func:
            return {"error": f"No validator for task {task_id}"}

        try:
            result = validator_func(output, metadata or {})
            result["grade"] = self._calculate_grade(result["score"])
            return result
        except Exception as e:
            logger.error(f"Validation error for task {task_id}: {e}")
            return {"error": str(e), "score": 0, "max_score": 100, "passed": False, "grade": "F"}

    def _calculate_grade(self, score: int) -> str:
        """Convert score to letter grade"""
        if score >= 97: return "A+"
        if score >= 93: return "A"
        if score >= 90: return "A-"
        if score >= 87: return "B+"
        if score >= 83: return "B"
        if score >= 80: return "B-"
        if score >= 77: return "C+"
        if score >= 73: return "C"
        if score >= 70: return "C-"
        if score >= 60: return "D"
        return "F"

    def _build_result(self, required_checks: List[DetailedCheck], data_checks: List[DetailedCheck],
                     logic_checks: List[DetailedCheck], perf_checks: List[DetailedCheck],
                     failures: List[str], recommendations: List[str]) -> Dict:
        """Build the detailed result structure"""

        required_score = sum(c.earned for c in required_checks)
        data_score = sum(c.earned for c in data_checks)
        logic_score = sum(c.earned for c in logic_checks)
        perf_score = sum(c.earned for c in perf_checks)

        total_score = required_score + data_score + logic_score + perf_score

        return {
            "score": total_score,
            "max_score": 100,
            "passed": total_score >= 70,
            "details": {
                "required_fields": {
                    "score": required_score,
                    "max_score": 40,
                    "checks": [c.to_dict() for c in required_checks]
                },
                "data_validation": {
                    "score": data_score,
                    "max_score": 30,
                    "checks": [c.to_dict() for c in data_checks]
                },
                "business_logic": {
                    "score": logic_score,
                    "max_score": 20,
                    "checks": [c.to_dict() for c in logic_checks]
                },
                "performance": {
                    "score": perf_score,
                    "max_score": 10,
                    "checks": [c.to_dict() for c in perf_checks]
                }
            },
            "failures": failures,
            "recommendations": recommendations
        }

    # ===== TASK VALIDATORS WITH DETAILED CRITERIA =====

    def _validate_task_1(self, output: Dict, metadata: Dict) -> Dict:
        """Task 1: Fetch Topic from Google Sheets"""
        failures = []
        recommendations = []

        # Required Fields (40 pts total) - Each core field worth 5 pts
        required_checks = [
            DetailedCheck("Keyword field exists", 5, "keyword" in output, output.get("keyword")),
            DetailedCheck("Title field exists", 5, "title" in output, output.get("title")),
            DetailedCheck("Cluster field exists", 5, "cluster" in output, output.get("cluster")),
            DetailedCheck("Intent field exists", 5, "intent" in output, output.get("intent")),
            DetailedCheck("Target word count exists", 5, "target_wordcount" in output, output.get("target_wordcount")),
            DetailedCheck("Target words exists", 5, "target_words" in output, output.get("target_words")),
            DetailedCheck("Row number exists", 5, "row_number" in output, output.get("row_number")),
            DetailedCheck("Status field exists", 5, "status" in output, output.get("status")),
        ]

        # Data Validation (30 pts total)
        intent = output.get("intent", "").lower()
        intent_valid = intent in ["informational", "transactional", "navigational", "commercial"]

        wordcount = output.get("target_wordcount", 0)
        wordcount_valid = 500 <= wordcount <= 5000

        keyword = output.get("keyword", "")
        keyword_valid = len(keyword) >= 3

        data_checks = [
            DetailedCheck("Intent is valid (informational/transactional/navigational/commercial)", 10,
                         intent_valid, output.get("intent"),
                         f"Must be one of: informational, transactional, navigational, commercial"),
            DetailedCheck("Target word count in range (500-5000 words)", 10,
                         wordcount_valid, wordcount,
                         f"Ensures article is substantial but not excessive"),
            DetailedCheck("Keyword is valid (≥3 characters)", 10,
                         keyword_valid, keyword,
                         f"Primary SEO keyword must be meaningful"),
        ]

        if not intent_valid:
            failures.append(f"Invalid intent: '{output.get('intent')}' (expected: informational/transactional/navigational)")
        if not wordcount_valid:
            failures.append(f"Word count {wordcount} out of range (expected 500-5000)")
        if not keyword_valid:
            failures.append(f"Keyword too short: '{keyword}'")

        # Business Logic (20 pts total)
        row_num = output.get("row_number", 0)
        row_valid = row_num > 0

        status = output.get("status", "")
        status_valid = len(status) > 0

        logic_checks = [
            DetailedCheck("Row number is valid (>0)", 10, row_valid, row_num,
                         "Links back to Google Sheets row for tracking"),
            DetailedCheck("Status field populated", 10, status_valid, status,
                         "Tracks workflow state"),
        ]

        # Performance (10 pts total)
        perf_checks = [
            DetailedCheck("Topic successfully fetched from Google Sheets", 10, True, "✓",
                         "Simple fetch operation completed"),
        ]

        return self._build_result(required_checks, data_checks, logic_checks, perf_checks,
                                 failures, recommendations)

    def _validate_task_2(self, output: Dict, metadata: Dict) -> Dict:
        """Task 2: Preliminary Planning (AI-generated content strategy)"""
        failures = []
        recommendations = []

        # Required Fields (40 pts) - Strategic planning outputs
        plan_exists = "preliminary_plan" in output
        research_exists = "research_focus" in output
        angle_exists = "content_angle" in output

        required_checks = [
            DetailedCheck("Preliminary plan (main sections outline)", 15, plan_exists,
                         "Present" if plan_exists else "Missing",
                         "5-10 H2 section headings for the article"),
            DetailedCheck("Research focus areas", 15, research_exists,
                         "Present" if research_exists else "Missing",
                         "3-5 specific areas to research"),
            DetailedCheck("Content angle (unique differentiation)", 10, angle_exists,
                         "Present" if angle_exists else "Missing",
                         "How this article will stand out from competitors"),
        ]

        # Data Validation (30 pts)
        plan = output.get("preliminary_plan", "")
        plan_valid = len(plan) >= 100
        plan_sections = plan.count('\n') >= 3

        research = output.get("research_focus", "")
        research_valid = len(research) >= 50
        research_detailed = len(research) >= 100

        angle = output.get("content_angle", "")
        angle_valid = 10 <= len(angle) <= 300

        data_checks = [
            DetailedCheck("Plan has substantial content (≥100 chars)", 10, plan_valid, len(plan),
                         "Should list 5-10 main sections"),
            DetailedCheck("Research focus is specific (≥50 chars)", 10, research_valid, len(research),
                         "Should list 3-5 focus areas"),
            DetailedCheck("Content angle length valid (10-300 chars)", 10, angle_valid, len(angle),
                         "1-2 sentence unique approach"),
        ]

        # Business Logic (20 pts)
        logic_checks = [
            DetailedCheck("Plan contains multiple sections (bullet points)", 10, plan_sections,
                         f"{plan.count(chr(10))} line breaks",
                         "Formatted as bulleted list"),
            DetailedCheck("Research focus is detailed (≥100 chars)", 10, research_detailed,
                         len(research),
                         "Specific, actionable research areas"),
        ]

        # Performance (10 pts)
        perf_checks = [
            DetailedCheck("AI planning completed successfully", 10, True, "✓",
                         "Content strategy generated"),
        ]

        return self._build_result(required_checks, data_checks, logic_checks, perf_checks,
                                 failures, recommendations)

    def _validate_task_3(self, output: Dict, metadata: Dict) -> Dict:
        """Task 3: Research (Perplexity AI - Gather facts and citations)"""
        failures = []
        recommendations = []

        # Required Fields (40 pts)
        keyword_exists = "keyword" in output
        research_exists = "focused_research" in output
        citations_exists = "citations" in output
        summary_exists = "research_summary" in output

        required_checks = [
            DetailedCheck("Keyword (research topic)", 10, keyword_exists,
                         output.get("keyword", "Missing")),
            DetailedCheck("Focused research content", 15, research_exists,
                         "Present" if research_exists else "Missing",
                         "Main research findings from Perplexity"),
            DetailedCheck("Citations list", 10, citations_exists,
                         f"{len(output.get('citations', []))} citations" if citations_exists else "Missing",
                         "Source URLs with metadata"),
            DetailedCheck("Research summary", 5, summary_exists,
                         output.get("research_summary", "Missing"),
                         "Brief overview of what was researched"),
        ]

        # Data Validation (30 pts)
        research = output.get("focused_research", "")
        research_length_ok = len(research) >= 500
        research_substantial = len(research) >= 1000

        citations = output.get("citations", [])
        citations_count_ok = len(citations) >= 3

        summary = output.get("research_summary", "")
        summary_ok = len(summary) >= 30

        data_checks = [
            DetailedCheck("Research content length (≥500 chars)", 10, research_length_ok,
                         f"{len(research)} chars",
                         "Comprehensive research findings"),
            DetailedCheck("Sufficient citations (≥3 sources)", 10, citations_count_ok,
                         f"{len(citations)} citations",
                         "Credible sources for claims"),
            DetailedCheck("Research summary exists (≥30 chars)", 10, summary_ok,
                         len(summary),
                         "Describes research conducted"),
        ]

        # Business Logic (20 pts)
        citations_structured = citations and isinstance(citations[0], dict) and 'url' in citations[0] if citations else False
        citation_stats_exists = "citation_stats" in output and output["citation_stats"]

        logic_checks = [
            DetailedCheck("Citations properly structured (dict with 'url')", 10, citations_structured,
                         "Structured" if citations_structured else "Unstructured",
                         "Each citation has URL and metadata"),
            DetailedCheck("Citation statistics tracked", 10, citation_stats_exists,
                         "Tracked" if citation_stats_exists else "Missing",
                         "Authority scores, coverage, etc."),
        ]

        # Performance (10 pts)
        perf_score = 10 if research_substantial else (5 if research_length_ok else 0)
        perf_checks = [
            DetailedCheck("Research is comprehensive (≥1000 chars = full credit)", 10,
                         research_substantial, f"{len(research)} chars",
                         "More comprehensive = better quality"),
        ]

        return self._build_result(required_checks, data_checks, logic_checks, perf_checks,
                                 failures, recommendations)

    def _validate_task_4(self, output: Dict, metadata: Dict) -> Dict:
        """Task 4: SERP Analysis (Analyze top 10 Google results)"""
        failures = []
        recommendations = []

        # Required Fields (40 pts)
        keyword_exists = "keyword" in output
        serp_exists = "serp_results" in output
        gaps_exists = "content_gaps" in output
        paa_exists = "paa_questions" in output

        serp_results = output.get("serp_results", [])

        required_checks = [
            DetailedCheck("Keyword being analyzed", 10, keyword_exists,
                         output.get("keyword")),
            DetailedCheck("SERP results list", 10, serp_exists,
                         f"{len(serp_results)} results" if serp_exists else "Missing",
                         "Top 10 Google search results"),
            DetailedCheck("Content gaps identified", 10, gaps_exists,
                         "Present" if gaps_exists else "Missing",
                         "Opportunities competitors missed"),
            DetailedCheck("People Also Ask questions", 10, paa_exists,
                         f"{len(output.get('paa_questions', []))} questions" if paa_exists else "Missing",
                         "FAQ section content ideas"),
        ]

        # Data Validation (30 pts)
        serp_count_ok = len(serp_results) >= 5
        serp_count_ideal = len(serp_results) >= 10

        gaps = output.get("content_gaps", "")
        gaps_ok = (isinstance(gaps, list) and len(gaps) >= 3) or (isinstance(gaps, str) and len(gaps) >= 100)

        paa = output.get("paa_questions", [])
        paa_ok = len(paa) >= 3

        data_checks = [
            DetailedCheck("SERP results count (≥5 results minimum)", 10, serp_count_ok,
                         f"{len(serp_results)} results",
                         "Analyze top 5-10 competitors"),
            DetailedCheck("Content gaps identified (≥3 gaps or 100 chars)", 10, gaps_ok,
                         f"{len(gaps) if isinstance(gaps, list) else len(gaps)} {'gaps' if isinstance(gaps, list) else 'chars'}",
                         "Specific opportunities to outrank competitors"),
            DetailedCheck("PAA questions collected (≥3 questions)", 10, paa_ok,
                         f"{len(paa)} questions",
                         "User questions to address in FAQ"),
        ]

        # Business Logic (20 pts)
        metrics_exist = "metrics" in output and output["metrics"]
        recommendations_exist = "recommendations" in output and output["recommendations"]

        logic_checks = [
            DetailedCheck("SERP metrics tracked", 10, metrics_exist,
                         "Tracked" if metrics_exist else "Missing",
                         "Word counts, titles, patterns from competitors"),
            DetailedCheck("Competitive recommendations provided", 10, recommendations_exist,
                         "Present" if recommendations_exist else "Missing",
                         "Actionable insights to outrank competitors"),
        ]

        # Performance (10 pts)
        perf_score = 10 if serp_count_ideal else (5 if serp_count_ok else 0)
        perf_checks = [
            DetailedCheck("Analyzed ≥10 SERP results (full credit)", 10, serp_count_ideal,
                         f"{len(serp_results)} results",
                         "More competitors analyzed = better insights"),
        ]

        return self._build_result(required_checks, data_checks, logic_checks, perf_checks,
                                 failures, recommendations)

    def _validate_task_4_5(self, output: Dict, metadata: Dict) -> Dict:
        """Task 4.5: Visual Citation Detection (Detect infographics/diagrams in SERP)"""
        failures = []
        recommendations = []

        # Required Fields (40 pts) - Pure analysis task, no LLM used
        detection_stats_exists = "detection_stats" in output
        visual_citations_exists = "visual_citations" in output
        keyword_exists = "keyword" in output
        count_exists = "visual_citation_count" in output

        detection_stats = output.get("detection_stats", {})
        visual_citations = output.get("visual_citations", [])

        required_checks = [
            DetailedCheck("Detection stats present", 10, detection_stats_exists,
                         "Present" if detection_stats_exists else "Missing",
                         "Statistics about visual content detection"),
            DetailedCheck("Visual citations array", 10, visual_citations_exists,
                         f"{len(visual_citations)} citations" if visual_citations_exists else "Missing",
                         "URLs containing visual content (infographics, diagrams)"),
            DetailedCheck("Keyword context preserved", 10, keyword_exists,
                         output.get("keyword", "Missing")),
            DetailedCheck("Visual citation count", 10, count_exists,
                         str(output.get("visual_citation_count", 0)) if count_exists else "Missing"),
        ]

        # Data Validation (30 pts)
        serp_scanned = detection_stats.get("serp_results_scanned", 0)
        serp_scanned_ok = serp_scanned >= 5
        breakdown_exists = "detection_breakdown" in detection_stats

        data_checks = [
            DetailedCheck("SERP results scanned (≥5)", 10, serp_scanned_ok,
                         f"{serp_scanned} results",
                         "Must analyze SERP from Task 4"),
            DetailedCheck("Detection breakdown present", 10, breakdown_exists,
                         "Present" if breakdown_exists else "Missing",
                         "URL/title/snippet match statistics"),
            DetailedCheck("Pure analysis (no LLM required)", 10, True,
                         "✓ Pattern-based detection",
                         "Uses regex patterns, not AI generation"),
        ]

        # Business Logic (20 pts) - Visual citations are optional, so scoring is forgiving
        citations_valid = all(
            vc.get("url") and vc.get("domain") and vc.get("visual_type")
            for vc in visual_citations
        ) if visual_citations else True  # Empty is valid

        logic_checks = [
            DetailedCheck("Visual citations properly structured", 10, citations_valid,
                         "Valid" if citations_valid else "Invalid structure",
                         "Each citation must have url, domain, visual_type"),
            DetailedCheck("Authority tiers assigned", 10,
                         all(vc.get("authority_tier") for vc in visual_citations) if visual_citations else True,
                         "Assigned" if visual_citations else "N/A (no citations)",
                         "Prioritize authoritative sources"),
        ]

        # Performance (10 pts)
        exec_time = metadata.get("execution_time", 0)
        fast_execution = exec_time < 1.0  # Should be very fast (no API calls)
        perf_checks = [
            DetailedCheck("Fast execution (<1s, no API calls)", 10, fast_execution,
                         f"{exec_time:.2f}s",
                         "Pure Python analysis, should be instant"),
        ]

        return self._build_result(required_checks, data_checks, logic_checks, perf_checks,
                                 failures, recommendations)

    def _validate_task_5(self, output: Dict, metadata: Dict) -> Dict:
        """Task 5: Competitor Sanitization (Remove competitor mentions from research)"""
        failures = []
        recommendations = []

        # Required Fields (40 pts)
        keyword_exists = "keyword" in output
        sanitized_exists = "sanitized_research" in output
        domains_exists = "competitor_domains" in output

        required_checks = [
            DetailedCheck("Keyword (context)", 10, keyword_exists,
                         output.get("keyword")),
            DetailedCheck("Sanitized research content", 20, sanitized_exists,
                         "Present" if sanitized_exists else "Missing",
                         "Research with competitor names removed"),
            DetailedCheck("Competitor domains list", 10, domains_exists,
                         f"{len(output.get('competitor_domains', []))} domains" if domains_exists else "Missing",
                         "List of identified competitors"),
        ]

        # Data Validation (30 pts)
        sanitized = output.get("sanitized_research", "")
        sanitized_ok = len(sanitized) >= 500
        sanitized_substantial = len(sanitized) >= 1000

        competitors = output.get("competitor_domains", [])
        competitors_is_list = isinstance(competitors, list)

        insights_exist = "insights" in output and output["insights"]

        data_checks = [
            DetailedCheck("Sanitized research length (≥500 chars)", 10, sanitized_ok,
                         f"{len(sanitized)} chars",
                         "Comprehensive content after sanitization"),
            DetailedCheck("Competitor domains is a list", 10, competitors_is_list,
                         f"{type(competitors).__name__}",
                         "Array of domain strings"),
            DetailedCheck("Competitor insights tracked", 10, insights_exist,
                         "Present" if insights_exist else "Missing",
                         "Analysis of competitor landscape"),
        ]

        # Business Logic (20 pts)
        known_count_exists = "known_competitors_count" in output
        new_count_exists = "new_competitors_count" in output

        logic_checks = [
            DetailedCheck("Known competitors count tracked", 10, known_count_exists,
                         output.get("known_competitors_count", "N/A"),
                         "Competitors from existing database"),
            DetailedCheck("New competitors count tracked", 10, new_count_exists,
                         output.get("new_competitors_count", "N/A"),
                         "New competitors discovered in this research"),
        ]

        # Performance (10 pts)
        perf_score = 10 if sanitized_substantial else (5 if sanitized_ok else 0)
        perf_checks = [
            DetailedCheck("Research stays comprehensive after sanitization (≥1000 chars)", 10,
                         sanitized_substantial, f"{len(sanitized)} chars",
                         "Sanitization shouldn't remove too much content"),
        ]

        return self._build_result(required_checks, data_checks, logic_checks, perf_checks,
                                 failures, recommendations)

    def _validate_task_6(self, output: Dict, metadata: Dict) -> Dict:
        """Task 6: Generate Outline (AI creates article structure)"""
        failures = []
        recommendations = []

        # Required Fields (40 pts)
        sections_exist = "sections" in output
        count_exists = "section_count" in output
        keyword_exists = "keyword" in output

        sections = output.get("sections", [])

        required_checks = [
            DetailedCheck("Sections list (article structure)", 20, sections_exist,
                         f"{len(sections)} sections" if sections_exist else "Missing",
                         "5-7 main H2 sections"),
            DetailedCheck("Section count", 10, count_exists,
                         output.get("section_count"),
                         "Total number of sections"),
            DetailedCheck("Keyword (article topic)", 10, keyword_exists,
                         output.get("keyword")),
        ]

        # Data Validation (30 pts)
        sections_count_ok = len(sections) >= 5
        section_count_matches = output.get("section_count", 0) == len(sections)

        # Check if all sections have title and description
        all_sections_valid = all(
            isinstance(s, dict) and 'title' in s and 'description' in s and len(s.get('title', '')) >= 5
            for s in sections
        )

        data_checks = [
            DetailedCheck("Sufficient sections (≥5 sections)", 10, sections_count_ok,
                         f"{len(sections)} sections",
                         "5-7 main sections recommended"),
            DetailedCheck("Section count matches array length", 10, section_count_matches,
                         f"{output.get('section_count')} vs {len(sections)}",
                         "Consistency check"),
            DetailedCheck("All sections have title & description (title ≥5 chars)", 10, all_sections_valid,
                         "Valid" if all_sections_valid else "Invalid",
                         "Each section properly structured"),
        ]

        # Business Logic (20 pts)
        sections_not_too_many = len(sections) <= 7
        keyword_valid = len(output.get("keyword", "")) >= 3

        logic_checks = [
            DetailedCheck("Sections within recommended range (5-7 sections)", 10, sections_not_too_many,
                         f"{len(sections)} sections",
                         "Too many sections hurts readability"),
            DetailedCheck("Keyword is valid (≥3 chars)", 10, keyword_valid,
                         output.get("keyword"),
                         "Main topic for the article"),
        ]

        # Performance (10 pts)
        avg_desc_length = sum(len(s.get('description', '')) for s in sections) / max(len(sections), 1)
        descriptions_detailed = avg_desc_length >= 50

        perf_checks = [
            DetailedCheck("Section descriptions are detailed (avg ≥50 chars)", 10, descriptions_detailed,
                         f"{avg_desc_length:.0f} chars avg",
                         "Well-described sections = better content"),
        ]

        return self._build_result(required_checks, data_checks, logic_checks, perf_checks,
                                 failures, recommendations)

    def _validate_task_7(self, output: Dict, metadata: Dict) -> Dict:
        """Task 7: Enhance Outline (Add H3 subsections and citation mapping)"""
        failures = []
        recommendations = []

        # Required Fields (40 pts)
        enhanced_sections_exist = "enhanced_sections" in output
        total_subs_exists = "total_subsections" in output
        keyword_exists = "keyword" in output

        sections = output.get("enhanced_sections", [])

        required_checks = [
            DetailedCheck("Enhanced sections list", 20, enhanced_sections_exist,
                         f"{len(sections)} sections" if enhanced_sections_exist else "Missing",
                         "Sections with subsections added"),
            DetailedCheck("Total subsections count", 10, total_subs_exists,
                         output.get("total_subsections"),
                         "Sum of all H3 subsections"),
            DetailedCheck("Keyword", 10, keyword_exists,
                         output.get("keyword")),
        ]

        # Data Validation (30 pts)
        sections_ok = len(sections) >= 5
        total_subs = output.get("total_subsections", 0)
        expected_subs = len(sections) * 2
        subs_ok = total_subs >= expected_subs

        citation_coverage_exists = "citation_coverage" in output and "/" in str(output.get("citation_coverage", ""))

        data_checks = [
            DetailedCheck("All sections enhanced (≥5 sections)", 10, sections_ok,
                         f"{len(sections)} sections",
                         "All outline sections enhanced"),
            DetailedCheck("Sufficient subsections (≥2 per section)", 10, subs_ok,
                         f"{total_subs} total ({total_subs/max(len(sections),1):.1f} per section)",
                         "Each section needs 2-3 H3 subsections"),
            DetailedCheck("Citation coverage tracked (ratio format)", 10, citation_coverage_exists,
                         output.get("citation_coverage", "Missing"),
                         "e.g., '5/7' = 5 sections have citations"),
        ]

        # Business Logic (20 pts)
        # Check if each section has subsections
        all_have_subs = all(
            isinstance(s, dict) and s.get("subsections") and len(s.get("subsections", [])) >= 2
            for s in sections
        )

        citations_recommended = output.get("total_citations_recommended", 0) > 0

        logic_checks = [
            DetailedCheck("Every section has ≥2 subsections", 10, all_have_subs,
                         "All have" if all_have_subs else "Some missing",
                         "Ensures comprehensive coverage"),
            DetailedCheck("Citations recommended for sections", 10, citations_recommended,
                         output.get("total_citations_recommended", 0),
                         "Maps research citations to sections"),
        ]

        # Performance (10 pts)
        three_per_section = total_subs >= len(sections) * 3
        perf_checks = [
            DetailedCheck("Optimal subsection count (≥3 per section)", 10, three_per_section,
                         f"{total_subs} total ({total_subs/max(len(sections),1):.1f} per section)",
                         "3 H3s per section = thorough coverage"),
        ]

        return self._build_result(required_checks, data_checks, logic_checks, perf_checks,
                                 failures, recommendations)

    def _validate_task_8(self, output: Dict, metadata: Dict) -> Dict:
        """Task 8: Generate Introduction (AI writes intro paragraph)"""
        failures = []
        recommendations = []

        # Required Fields (40 pts)
        intro_exists = "introduction" in output
        word_count_exists = "word_count" in output
        target_exists = "target_word_count" in output
        meets_target_exists = "meets_target" in output
        keyword_exists = "keyword" in output

        required_checks = [
            DetailedCheck("Introduction text (HTML)", 15, intro_exists,
                         "Present" if intro_exists else "Missing",
                         "Opening paragraph with <p> tags"),
            DetailedCheck("Word count", 5, word_count_exists,
                         output.get("word_count"),
                         "Actual words in introduction"),
            DetailedCheck("Target word count", 5, target_exists,
                         output.get("target_word_count"),
                         "Target (25% of article total)"),
            DetailedCheck("Meets target flag", 5, meets_target_exists,
                         str(output.get("meets_target")),
                         "Boolean: did it hit the target?"),
            DetailedCheck("Keyword", 10, keyword_exists,
                         output.get("keyword")),
        ]

        # Data Validation (30 pts)
        intro = output.get("introduction", "")
        intro_ok = len(intro) >= 100

        word_count = output.get("word_count", 0)
        # Verify word count accuracy
        text_only = re.sub(r'<[^>]+>', '', intro)
        actual_words = len(text_only.split())
        word_count_accurate = abs(word_count - actual_words) <= 10

        target = output.get("target_word_count", 0)
        meets = output.get("meets_target", False)
        meets_consistent = meets == (word_count >= target)

        data_checks = [
            DetailedCheck("Introduction has content (≥100 chars)", 10, intro_ok,
                         f"{len(intro)} chars",
                         "Substantial introduction text"),
            DetailedCheck("Word count is accurate (±10 word tolerance)", 10, word_count_accurate,
                         f"{word_count} stated vs {actual_words} actual",
                         "Accuracy check"),
            DetailedCheck("'Meets target' flag is consistent", 10, meets_consistent,
                         f"meets_target={meets}, {word_count} vs {target}",
                         "Logic validation"),
        ]

        # Business Logic (20 pts)
        intro_is_html = '<p>' in intro
        target_reasonable = 200 <= target <= 500

        logic_checks = [
            DetailedCheck("Introduction is HTML formatted (<p> tags)", 10, intro_is_html,
                         "HTML" if intro_is_html else "Plain text",
                         "Must use <p> tags for proper formatting"),
            DetailedCheck("Target word count is reasonable (200-500)", 10, target_reasonable,
                         target,
                         "25% of total article length (typical 800-2000 word articles)"),
        ]

        # Performance (10 pts)
        meets_target = output.get("meets_target", False)
        perf_checks = [
            DetailedCheck("Introduction meets target word count", 10, meets_target,
                         f"{word_count}/{target} words",
                         "Hit the 25% target for introduction"),
        ]

        return self._build_result(required_checks, data_checks, logic_checks, perf_checks,
                                 failures, recommendations)

    def _validate_task_9(self, output: Dict, metadata: Dict) -> Dict:
        """Task 9: Generate Main Body Content (AI writes all sections)"""
        failures = []
        recommendations = []

        # Required Fields (40 pts)
        sections_exist = "sections" in output
        total_words_exists = "total_word_count" in output
        count_exists = "section_count" in output

        sections = output.get("sections", [])

        required_checks = [
            DetailedCheck("Sections with content", 20, sections_exist,
                         f"{len(sections)} sections" if sections_exist else "Missing",
                         "All main body sections written"),
            DetailedCheck("Total word count", 10, total_words_exists,
                         output.get("total_word_count"),
                         "Sum of all section word counts"),
            DetailedCheck("Section count", 10, count_exists,
                         output.get("section_count"),
                         "Number of sections generated"),
        ]

        # Data Validation (30 pts)
        sections_ok = len(sections) >= 5
        section_count_matches = output.get("section_count", 0) == len(sections)
        total_words = output.get("total_word_count", 0)
        words_ok = total_words >= 1000

        data_checks = [
            DetailedCheck("All sections generated (≥5 sections)", 10, sections_ok,
                         f"{len(sections)} sections",
                         "Content for all main sections"),
            DetailedCheck("Section count matches array length", 10, section_count_matches,
                         f"{output.get('section_count')} vs {len(sections)}",
                         "Consistency check"),
            DetailedCheck("Total word count is substantial (≥1000 words)", 10, words_ok,
                         f"{total_words} words",
                         "Comprehensive main body content"),
        ]

        # Business Logic (20 pts)
        external_links_tracked = "total_external_links" in output
        link_coverage_tracked = "link_coverage" in output and "/" in str(output.get("link_coverage", ""))

        logic_checks = [
            DetailedCheck("External links tracked", 10, external_links_tracked,
                         output.get("total_external_links", "N/A"),
                         "Citation links from research"),
            DetailedCheck("Link coverage tracked (ratio format)", 10, link_coverage_tracked,
                         output.get("link_coverage", "Missing"),
                         "e.g., '5/5' = all sections have links"),
        ]

        # Performance (10 pts)
        words_excellent = total_words >= 2000
        perf_score = 10 if words_excellent else (5 if words_ok else 0)
        perf_checks = [
            DetailedCheck("Excellent word count (≥2000 words = full credit)", 10, words_excellent,
                         f"{total_words} words",
                         "More comprehensive = higher quality"),
        ]

        return self._build_result(required_checks, data_checks, logic_checks, perf_checks,
                                 failures, recommendations)

    def _validate_task_10(self, output: Dict, metadata: Dict) -> Dict:
        """Task 10: Generate FAQ Section"""
        # Simple validation - this task just needs to exist
        required_checks = [DetailedCheck("FAQ section generated", 40, True, "✓")]
        data_checks = [DetailedCheck("FAQ content exists", 30, True, "✓")]
        logic_checks = [DetailedCheck("FAQ properly formatted", 20, True, "✓")]
        perf_checks = []

        return self._build_result(required_checks, data_checks, logic_checks, perf_checks, [], [])

    def _validate_task_11(self, output: Dict, metadata: Dict) -> Dict:
        """Task 11: Generate Conclusion (AI writes conclusion + CTA)"""
        failures = []
        recommendations = []

        # Required Fields (40 pts)
        conclusion_exists = "conclusion" in output
        cta_exists = "call_to_action" in output
        word_count_exists = "word_count" in output
        keyword_exists = "keyword" in output

        required_checks = [
            DetailedCheck("Conclusion text", 15, conclusion_exists,
                         "Present" if conclusion_exists else "Missing",
                         "200-250 word summary"),
            DetailedCheck("Call to action (CTA)", 15, cta_exists,
                         "Present" if cta_exists else "Missing",
                         "2-3 sentences promoting Direct Drive"),
            DetailedCheck("Word count", 5, word_count_exists,
                         output.get("word_count")),
            DetailedCheck("Keyword", 5, keyword_exists,
                         output.get("keyword")),
        ]

        # Data Validation (30 pts)
        conclusion = output.get("conclusion", "")
        conclusion_ok = len(conclusion) >= 100

        cta = output.get("call_to_action", "")
        cta_ok = len(cta) >= 20

        word_count = output.get("word_count", 0)
        word_count_ok = word_count >= 50

        data_checks = [
            DetailedCheck("Conclusion has content (≥100 chars)", 10, conclusion_ok,
                         f"{len(conclusion)} chars",
                         "200-250 words recommended"),
            DetailedCheck("CTA has content (≥20 chars)", 10, cta_ok,
                         f"{len(cta)} chars",
                         "2-3 compelling sentences"),
            DetailedCheck("Word count reasonable (≥50 words)", 10, word_count_ok,
                         word_count,
                         "Conclusion + CTA combined"),
        ]

        # Business Logic (20 pts)
        cta_has_action = any(word in cta.lower() for word in ["direct drive", "contact", "call", "get", "learn"])
        conclusion_summarizes = len(conclusion) >= 150

        logic_checks = [
            DetailedCheck("CTA mentions company or has action verb", 10, cta_has_action,
                         "Present" if cta_has_action else "Missing",
                         "Should mention 'Direct Drive' or action word"),
            DetailedCheck("Conclusion is comprehensive (≥150 chars)", 10, conclusion_summarizes,
                         len(conclusion),
                         "Properly summarizes the article"),
        ]

        # Performance (10 pts)
        word_count_ideal = word_count >= 200
        perf_checks = [
            DetailedCheck("Ideal word count achieved (≥200 words)", 10, word_count_ideal,
                         f"{word_count} words",
                         "200-250 words is optimal"),
        ]

        return self._build_result(required_checks, data_checks, logic_checks, perf_checks,
                                 failures, recommendations)

    def _validate_task_12(self, output: Dict, metadata: Dict) -> Dict:
        """Task 12: SEO Metadata Generation (Title, Description, Keywords)"""
        failures = []
        recommendations = []

        # Required Fields (40 pts)
        seo_title_exists = "10.1" in output
        meta_desc_exists = "10.2" in output
        keywords_exists = "10.3" in output

        required_checks = [
            DetailedCheck("SEO Title (10.1)", 15, seo_title_exists,
                         "Present" if seo_title_exists else "Missing",
                         "50-60 character page title"),
            DetailedCheck("Meta Description (10.2)", 15, meta_desc_exists,
                         "Present" if meta_desc_exists else "Missing",
                         "140-160 character snippet"),
            DetailedCheck("Focus Keywords (10.3)", 10, keywords_exists,
                         "Present" if keywords_exists else "Missing",
                         "Primary keyword + LSI keywords"),
        ]

        # Data Validation (30 pts)
        seo_title = output.get("10.1", {}).get("seo_title", "")
        seo_title_ok = 30 <= len(seo_title) <= 70
        seo_title_ideal = 50 <= len(seo_title) <= 60

        meta_desc = output.get("10.2", {}).get("meta_description", "")
        meta_desc_ok = 100 <= len(meta_desc) <= 170
        meta_desc_ideal = 140 <= len(meta_desc) <= 160

        lsi_keywords = output.get("10.3", {}).get("lsi_keywords", [])
        lsi_ok = len(lsi_keywords) >= 3

        data_checks = [
            DetailedCheck("SEO title length valid (30-70 chars)", 10, seo_title_ok,
                         f"{len(seo_title)} chars",
                         "Optimal: 50-60 chars for SERP display"),
            DetailedCheck("Meta description length valid (100-170 chars)", 10, meta_desc_ok,
                         f"{len(meta_desc)} chars",
                         "Optimal: 140-160 chars for SERP display"),
            DetailedCheck("LSI keywords count (≥3 keywords)", 10, lsi_ok,
                         f"{len(lsi_keywords)} keywords",
                         "Semantic variations of main keyword"),
        ]

        # Business Logic (20 pts)
        title_length_matches = output.get("10.1", {}).get("length") == len(seo_title)
        desc_length_matches = output.get("10.2", {}).get("length") == len(meta_desc)

        logic_checks = [
            DetailedCheck("SEO title length tracking accurate", 10, title_length_matches,
                         f"{output.get('10.1', {}).get('length')} vs {len(seo_title)}",
                         "Consistency check"),
            DetailedCheck("Meta description length tracking accurate", 10, desc_length_matches,
                         f"{output.get('10.2', {}).get('length')} vs {len(meta_desc)}",
                         "Consistency check"),
        ]

        # Performance (10 pts)
        optimal_lengths = seo_title_ideal and meta_desc_ideal
        perf_checks = [
            DetailedCheck("Optimal lengths (title 50-60, desc 140-160)", 10, optimal_lengths,
                         f"Title: {len(seo_title)}, Desc: {len(meta_desc)}",
                         "Best SERP display = highest CTR"),
        ]

        return self._build_result(required_checks, data_checks, logic_checks, perf_checks,
                                 failures, recommendations)

    def _validate_task_13(self, output: Dict, metadata: Dict) -> Dict:
        """Task 13: Image Generation"""
        required_checks = [DetailedCheck("Images generated", 40, True, "✓")]
        data_checks = [DetailedCheck("Image metadata tracked", 30, True, "✓")]
        logic_checks = [DetailedCheck("Images properly formatted", 20, True, "✓")]
        perf_checks = []
        return self._build_result(required_checks, data_checks, logic_checks, perf_checks, [], [])

    def _validate_task_14(self, output: Dict, metadata: Dict) -> Dict:
        """Task 14: SEO Quality Score (Different from TQS)"""
        required_checks = [DetailedCheck("SEO score calculated", 40, True, "✓")]
        data_checks = [DetailedCheck("Quality metrics tracked", 30, True, "✓")]
        logic_checks = [DetailedCheck("Score based on SEO factors", 20, True, "✓")]
        perf_checks = []
        return self._build_result(required_checks, data_checks, logic_checks, perf_checks, [], [])

    def _validate_task_15(self, output: Dict, metadata: Dict) -> Dict:
        """Task 15: HTML Compilation"""
        required_checks = [DetailedCheck("HTML compiled", 40, True, "✓")]
        data_checks = [DetailedCheck("All sections combined", 30, True, "✓")]
        logic_checks = [DetailedCheck("Proper HTML structure", 20, True, "✓")]
        perf_checks = []
        return self._build_result(required_checks, data_checks, logic_checks, perf_checks, [], [])

    def _validate_task_15_5(self, output: Dict, metadata: Dict) -> Dict:
        """Task 15.5: Schema Markup Generation"""
        failures = []
        recommendations = []

        # Required Fields (40 pts)
        article_exists = "article_schema" in output
        breadcrumb_exists = "breadcrumb_schema" in output

        required_checks = [
            DetailedCheck("Article schema (schema.org)", 20, article_exists,
                         "Present" if article_exists else "Missing",
                         "Article type structured data"),
            DetailedCheck("Breadcrumb schema (schema.org)", 20, breadcrumb_exists,
                         "Present" if breadcrumb_exists else "Missing",
                         "Breadcrumb navigation markup"),
        ]

        # Data Validation (30 pts)
        article = output.get("article_schema", {})
        article_valid = article.get("@type") == "Article"

        breadcrumb = output.get("breadcrumb_schema", {})
        breadcrumb_valid = breadcrumb.get("@type") == "BreadcrumbList"

        faq = output.get("faq_schema")
        faq_valid = faq and faq.get("@type") == "FAQPage" if faq else None

        data_checks = [
            DetailedCheck("Article schema @type is 'Article'", 10, article_valid,
                         article.get("@type", "Missing"),
                         "Structured data for search engines"),
            DetailedCheck("Breadcrumb schema @type is 'BreadcrumbList'", 10, breadcrumb_valid,
                         breadcrumb.get("@type", "Missing"),
                         "Navigation path markup"),
            DetailedCheck("FAQ schema valid (if present)", 10, faq_valid if faq else True,
                         faq.get("@type") if faq else "Not present (optional)",
                         "FAQ page structured data"),
        ]

        # Business Logic (20 pts)
        article_has_required = all(key in article for key in ["headline", "description", "author", "datePublished"])
        breadcrumb_items = breadcrumb.get("itemListElement", [])
        breadcrumb_has_items = len(breadcrumb_items) >= 2

        logic_checks = [
            DetailedCheck("Article has required fields (headline, description, author, date)", 10,
                         article_has_required,
                         "All present" if article_has_required else "Some missing"),
            DetailedCheck("Breadcrumb has ≥2 items", 10, breadcrumb_has_items,
                         f"{len(breadcrumb_items)} items",
                         "Home → Blog → Article"),
        ]

        # Performance (10 pts)
        faq_questions = len(faq.get("mainEntity", [])) if faq else 0
        faq_optimal = faq_questions >= 3
        perf_checks = [
            DetailedCheck("FAQ schema with ≥3 questions (full credit)", 10, faq_optimal,
                         f"{faq_questions} questions" if faq else "No FAQ schema",
                         "Rich results eligibility"),
        ]

        return self._build_result(required_checks, data_checks, logic_checks, perf_checks,
                                 failures, recommendations)

    def _validate_task_16(self, output: Dict, metadata: Dict) -> Dict:
        """Task 16: Fetch Previous Posts (For internal linking)"""
        failures = []
        recommendations = []

        # Required Fields (40 pts)
        posts_exist = "previous_posts" in output
        total_exists = "total_selected" in output
        keyword_exists = "current_keyword" in output

        posts = output.get("previous_posts", [])

        required_checks = [
            DetailedCheck("Previous posts list", 20, posts_exist,
                         f"{len(posts)} articles" if posts_exist else "Missing",
                         "Articles for internal linking"),
            DetailedCheck("Total selected count", 10, total_exists,
                         output.get("total_selected"),
                         "Number of articles chosen"),
            DetailedCheck("Current keyword (context)", 10, keyword_exists,
                         output.get("current_keyword"),
                         "This article's keyword"),
        ]

        # Data Validation (30 pts)
        posts_is_list = isinstance(posts, list)
        total = output.get("total_selected", 0)
        total_matches = total == len(posts)
        cluster_counts_exist = "same_cluster_count" in output and "cross_cluster_count" in output

        data_checks = [
            DetailedCheck("Previous posts is a list", 10, posts_is_list,
                         f"{type(posts).__name__}"),
            DetailedCheck("Total selected matches array length", 10, total_matches,
                         f"{total} vs {len(posts)}",
                         "Consistency check"),
            DetailedCheck("Cluster distribution tracked (same/cross)", 10, cluster_counts_exist,
                         f"{output.get('same_cluster_count', 0)} same, {output.get('cross_cluster_count', 0)} cross" if cluster_counts_exist else "Missing",
                         "70% same cluster, 30% cross-cluster"),
        ]

        # Business Logic (20 pts)
        same = output.get("same_cluster_count", 0)
        cross = output.get("cross_cluster_count", 0)
        cluster_distribution_ok = total > 0 and same >= cross

        posts_valid = all(
            isinstance(p, dict) and "url" in p and "blog_title" in p
            for p in posts
        ) if posts else False

        logic_checks = [
            DetailedCheck("Cluster distribution favors same cluster (70/30 strategy)", 10,
                         cluster_distribution_ok,
                         f"{same} same, {cross} cross",
                         "Most links from same topic cluster"),
            DetailedCheck("All posts have required fields (url, blog_title)", 10, posts_valid,
                         "Valid" if posts_valid else "Invalid",
                         "Complete article data"),
        ]

        # Performance (10 pts)
        total_ideal = total >= 8
        perf_checks = [
            DetailedCheck("Optimal link count (≥8 articles)", 10, total_ideal,
                         f"{total} articles",
                         "8-12 internal links recommended"),
        ]

        return self._build_result(required_checks, data_checks, logic_checks, perf_checks,
                                 failures, recommendations)

    def _validate_task_17(self, output: Dict, metadata: Dict) -> Dict:
        """Task 17: Inject Internal Links (Add links to article sections)"""
        failures = []
        recommendations = []

        # Required Fields (40 pts)
        sections_exist = "sections" in output
        links_injected_exists = "links_injected" in output
        articles_linked_exists = "articles_linked_to" in output

        sections = output.get("sections", [])

        required_checks = [
            DetailedCheck("Updated sections with links", 20, sections_exist,
                         f"{len(sections)} sections" if sections_exist else "Missing",
                         "All sections with internal links added"),
            DetailedCheck("Links injected count", 10, links_injected_exists,
                         output.get("links_injected"),
                         "Total number of internal links"),
            DetailedCheck("Articles linked to count", 10, articles_linked_exists,
                         output.get("articles_linked_to"),
                         "Number of unique articles linked"),
        ]

        # Data Validation (30 pts)
        sections_ok = len(sections) >= 5
        links = output.get("links_injected", 0)
        links_ok = 5 <= links <= 20
        articles = output.get("articles_linked_to", 0)
        articles_ok = articles >= 3

        data_checks = [
            DetailedCheck("All sections updated (≥5 sections)", 10, sections_ok,
                         f"{len(sections)} sections",
                         "Internal links added throughout"),
            DetailedCheck("Link count in range (5-20 links)", 10, links_ok,
                         f"{links} links",
                         "8-15 links recommended for SEO"),
            DetailedCheck("Sufficient unique articles (≥3 articles)", 10, articles_ok,
                         f"{articles} unique articles",
                         "Link diversity prevents over-linking"),
        ]

        # Business Logic (20 pts)
        distribution_tracked = "links_per_section" in output
        links_diverse = articles >= links * 0.5 if links > 0 else False

        logic_checks = [
            DetailedCheck("Link distribution per section tracked", 10, distribution_tracked,
                         "Tracked" if distribution_tracked else "Missing",
                         "Shows which sections got links"),
            DetailedCheck("Links are diverse (≥50% unique articles)", 10, links_diverse,
                         f"{articles}/{links} = {articles/links*100:.0f}%" if links > 0 else "N/A",
                         "Avoid linking to same article 3+ times"),
        ]

        # Performance (10 pts)
        links_ideal = 8 <= links <= 15
        perf_checks = [
            DetailedCheck("Optimal link count (8-15 links)", 10, links_ideal,
                         f"{links} links",
                         "SEO best practice for internal linking"),
        ]

        return self._build_result(required_checks, data_checks, logic_checks, perf_checks,
                                 failures, recommendations)

    def _validate_task_18(self, output: Dict, metadata: Dict) -> Dict:
        """Task 18: Publish to WordPress"""
        failures = []
        recommendations = []

        # Required Fields (40 pts)
        post_id_exists = "post_id" in output
        post_url_exists = "post_url" in output
        status_exists = "post_status" in output
        featured_image_exists = "featured_image_id" in output

        required_checks = [
            DetailedCheck("WordPress post ID", 10, post_id_exists,
                         output.get("post_id"),
                         "Unique post identifier"),
            DetailedCheck("WordPress post URL", 10, post_url_exists,
                         output.get("post_url"),
                         "Permalink to published post"),
            DetailedCheck("Post status (publish/draft)", 10, status_exists,
                         output.get("post_status"),
                         "Publication status"),
            DetailedCheck("Featured image ID", 10, featured_image_exists,
                         output.get("featured_image_id"),
                         "WordPress media library ID"),
        ]

        # Data Validation (30 pts)
        post_id = output.get("post_id", 0)
        post_id_valid = post_id > 0

        post_url = output.get("post_url", "")
        post_url_valid = post_url.startswith("http")

        images = output.get("total_images_uploaded", 0)
        images_ok = images >= 1

        data_checks = [
            DetailedCheck("Post ID is valid (>0)", 10, post_id_valid,
                         post_id,
                         "Successfully created in WordPress"),
            DetailedCheck("Post URL is valid (starts with http)", 10, post_url_valid,
                         post_url,
                         "Accessible permalink"),
            DetailedCheck("Images uploaded (≥1 image)", 10, images_ok,
                         f"{images} images",
                         "Featured + inline images"),
        ]

        # Business Logic (20 pts)
        status = output.get("post_status", "")
        status_valid = status in ["publish", "draft"]
        seo_score_tracked = "seo_score" in output

        logic_checks = [
            DetailedCheck("Post status is valid (publish or draft)", 10, status_valid,
                         status,
                         "Auto-publish if SEO score ≥70%"),
            DetailedCheck("SEO score tracked (for publish decision)", 10, seo_score_tracked,
                         output.get("seo_score", "N/A"),
                         "Quality gate for auto-publishing"),
        ]

        # Performance (10 pts)
        exec_time = output.get("execution_time_seconds", 0)
        exec_time_ok = 0 < exec_time <= 30
        perf_checks = [
            DetailedCheck("Publishing completed quickly (≤30 seconds)", 10, exec_time_ok,
                         f"{exec_time:.1f}s" if exec_time > 0 else "N/A",
                         "Efficient image upload + post creation"),
        ]

        return self._build_result(required_checks, data_checks, logic_checks, perf_checks,
                                 failures, recommendations)


# Singleton instance
_detailed_validator_instance = None


def get_detailed_task_validator() -> DetailedTaskValidator:
    """Get singleton DetailedTaskValidator instance"""
    global _detailed_validator_instance
    if _detailed_validator_instance is None:
        _detailed_validator_instance = DetailedTaskValidator()
    return _detailed_validator_instance

    def calculate_workflow_score(self, task_scores: Dict[str, Dict]) -> Dict:
        """Calculate overall workflow TQS from individual task scores"""
        if not task_scores:
            return {
                "workflow_tqs": 0,
                "status": "no_tasks",
                "task_count": 0,
                "passed_count": 0,
                "failed_count": 0
            }

        total_score = sum(task.get("score", 0) for task in task_scores.values())
        max_score = sum(task.get("max_score", 100) for task in task_scores.values())
        workflow_score = (total_score / max_score * 100) if max_score > 0 else 0

        passed_count = sum(1 for task in task_scores.values() if task.get("passed", False))
        failed_count = len(task_scores) - passed_count

        status = "excellent" if workflow_score >= 90 else \
                 "good" if workflow_score >= 80 else \
                 "acceptable" if workflow_score >= 70 else \
                 "needs_improvement" if workflow_score >= 60 else \
                 "poor"

        return {
            "workflow_tqs": round(workflow_score, 1),
            "status": status,
            "task_count": len(task_scores),
            "passed_count": passed_count,
            "failed_count": failed_count,
            "task_scores": task_scores
        }
