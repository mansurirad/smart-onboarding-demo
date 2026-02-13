"""
Epic 19: ConfigGenerator - STORY-19-008

Generates YAML configuration files for new clients based on onboarding analysis.
Part of Phase 3 (Load) of the onboarding pipeline.

Usage:
    generator = ConfigGenerator()
    result = generator.generate(
        client_id="my_client",
        contact_info=contact_info,
        brand_analysis=brand_analysis,
        language_code="fa"
    )
"""

import logging
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Any

import yaml

from .models import ContactInfo
from .models.brand_analysis import BrandAnalysis

logger = logging.getLogger(__name__)


class ConfigGenerator:
    """
    Generates YAML configuration files for new clients.

    Design Principles:
    - CCSC Compliant: Outputs match CLIENT-CONTENT-STRATEGY-CONTRACT v2.1.1
    - Multi-language: Supports English, Persian, Arabic, Kurdish
    - Complete: Generates all required config files

    Generates:
    - profile.yaml: Client identity and integrations
    - brand_{lang}.yaml: Brand voice, audience, keywords
    - contact_info.yaml: Contact details and service areas
    """

    # RTL languages
    RTL_LANGUAGES = {"fa", "ar", "ku", "he", "ur"}

    # Language display names
    LANGUAGE_NAMES = {
        "en": {"name": "English", "native": "English", "locale": "en-US"},
        "fa": {"name": "Persian", "native": "فارسی", "locale": "fa-IR"},
        "ar": {"name": "Arabic", "native": "العربية", "locale": "ar-IQ"},
        "ku": {"name": "Kurdish", "native": "کوردی", "locale": "ku-IQ"},
    }

    def __init__(self, output_base_path: Optional[str] = None):
        """
        Initialize ConfigGenerator.

        Args:
            output_base_path: Base path for config output (default: config/clients)
        """
        if output_base_path:
            self.output_base_path = Path(output_base_path)
        else:
            self.output_base_path = Path(__file__).parent.parent.parent.parent / "config" / "clients"

    def generate(
        self,
        client_id: str,
        contact_info: ContactInfo,
        brand_analysis: BrandAnalysis,
        language_code: str = "en",
        google_sheet_id: Optional[str] = None,
        wordpress_url: Optional[str] = None,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """
        Generate all configuration files for a new client.

        Args:
            client_id: Unique client identifier (lowercase, underscores)
            contact_info: ContactInfo from ContactExtractor
            brand_analysis: BrandAnalysis from BrandAnalyzer
            language_code: Primary language code (en, fa, ar, ku)
            google_sheet_id: Optional Google Sheets ID for keywords
            wordpress_url: Optional WordPress site URL
            dry_run: If True, return configs without writing files

        Returns:
            Dict with generated configs and file paths
        """
        logger.info(f"Generating config for client: {client_id} (language: {language_code})")

        # Sanitize client_id
        client_id = self._sanitize_client_id(client_id)

        # Determine language settings
        is_rtl = language_code in self.RTL_LANGUAGES
        lang_info = self.LANGUAGE_NAMES.get(language_code, self.LANGUAGE_NAMES["en"])

        # Generate each config
        profile_config = self._generate_profile(
            client_id=client_id,
            contact_info=contact_info,
            language_code=language_code,
            is_rtl=is_rtl,
            google_sheet_id=google_sheet_id,
            wordpress_url=wordpress_url,
        )

        brand_config = self._generate_brand(
            brand_analysis=brand_analysis,
            language_code=language_code,
            lang_info=lang_info,
            is_rtl=is_rtl,
        )

        contact_config = self._generate_contact(
            contact_info=contact_info,
            brand_analysis=brand_analysis,
            language_code=language_code,
        )

        # Prepare result
        result = {
            "client_id": client_id,
            "language": language_code,
            "configs": {
                "profile": profile_config,
                f"brand_{language_code}": brand_config,
                "contact_info": contact_config,
            },
            "files": [],
        }

        if not dry_run:
            # Write files
            client_dir = self.output_base_path / client_id
            client_dir.mkdir(parents=True, exist_ok=True)

            files_written = []

            # Write profile.yaml
            profile_path = client_dir / "profile.yaml"
            self._write_yaml(profile_path, profile_config)
            files_written.append(str(profile_path))

            # Write brand_{lang}.yaml
            brand_path = client_dir / f"brand_{language_code}.yaml"
            self._write_yaml(brand_path, brand_config)
            files_written.append(str(brand_path))

            # Write contact_info.yaml
            contact_path = client_dir / "contact_info.yaml"
            self._write_yaml(contact_path, contact_config)
            files_written.append(str(contact_path))

            result["files"] = files_written
            logger.info(f"Generated {len(files_written)} config files in {client_dir}")

        return result

    def _sanitize_client_id(self, client_id: str) -> str:
        """
        Sanitize client ID to valid format.

        Args:
            client_id: Raw client ID

        Returns:
            Sanitized client ID (lowercase, underscores, alphanumeric)
        """
        # Remove non-alphanumeric characters except underscores
        sanitized = re.sub(r'[^a-z0-9_]', '_', client_id.lower())
        # Remove consecutive underscores
        sanitized = re.sub(r'_+', '_', sanitized)
        # Remove leading/trailing underscores
        sanitized = sanitized.strip('_')
        # Ensure not empty
        if not sanitized:
            sanitized = "new_client"
        return sanitized[:30]  # Max 30 chars

    def _generate_profile(
        self,
        client_id: str,
        contact_info: ContactInfo,
        language_code: str,
        is_rtl: bool,
        google_sheet_id: Optional[str],
        wordpress_url: Optional[str],
    ) -> Dict[str, Any]:
        """Generate profile.yaml config."""
        display_name = contact_info.get_display_name()

        profile = {
            "client_id": client_id,
            "display_name": display_name,
            "integrations": {
                "google_sheets": {
                    "keywords_sheet_id": google_sheet_id or "",
                    "keywords_tab": "ALL_TOPICS",
                    "completed_sheet_id": google_sheet_id or "",
                    "completed_tab": f"Completed_{language_code.upper()}",
                    "competitors_tab": f"Competitors_{language_code.upper()}",
                    "ghost_update_tab": "GHOST_UPDATE",
                },
            },
            "wordpress": {
                "enabled": bool(wordpress_url),
                "site_url": wordpress_url or "",
            },
            "telegram": {
                "enabled": False,
            },
            "language": {
                "primary": language_code,
                "direction": "rtl" if is_rtl else "ltr",
            },
        }

        return profile

    def _generate_brand(
        self,
        brand_analysis: BrandAnalysis,
        language_code: str,
        lang_info: Dict[str, str],
        is_rtl: bool,
    ) -> Dict[str, Any]:
        """Generate brand_{lang}.yaml config."""
        voice = brand_analysis.brand_voice

        # Build brand config
        brand = {
            "language": {
                "code": language_code,
                "name": lang_info["native"],
                "direction": "rtl" if is_rtl else "ltr",
                "locale": lang_info["locale"],
            },
            "brand_voice": {
                "tone": voice.primary_tone,
                "characteristics": voice.secondary_tones or [
                    "Professional and knowledgeable",
                    "Solution-oriented",
                    "Clear and transparent",
                ],
                "writing_style": [
                    f"Formality level: {voice.formality_level}/5",
                    f"Sentence complexity: {voice.sentence_complexity}",
                    f"Uses first person: {'Yes' if voice.uses_first_person else 'No'}",
                ],
            },
            "audience": {
                "primary": {
                    "type": "Business" if brand_analysis.target_audience else "General",
                    "description": ", ".join(brand_analysis.target_audience[:5]) if brand_analysis.target_audience else "",
                    "industries": brand_analysis.target_audience[:5] if brand_analysis.target_audience else [],
                    "regions": brand_analysis.geographic_focus[:5] if brand_analysis.geographic_focus else [],
                },
                "pain_points": [],  # To be filled by user
                "goals": [],  # To be filled by user
            },
            "keywords": {
                "brand_terms": brand_analysis.terminology.branded_terms[:10] if brand_analysis.terminology.branded_terms else [brand_analysis.company_name] if brand_analysis.company_name else [],
                "industry_terms": brand_analysis.terminology.industry_terms[:20] if brand_analysis.terminology.industry_terms else [],
                "avoid_terms": brand_analysis.terminology.avoid_terms[:10] if brand_analysis.terminology.avoid_terms else [],
            },
            "usps": brand_analysis.usps[:10] if brand_analysis.usps else [],
            "taglines": {
                "primary": brand_analysis.tagline or "",
            },
            "ctas": {
                "primary": "Contact Us",
                "secondary": "Learn More",
            },
        }

        # Add company info section
        if brand_analysis.company_name or brand_analysis.industry:
            brand["company"] = {
                "name": brand_analysis.company_name or "",
                "industry": brand_analysis.industry or "",
                "niche": brand_analysis.niche or "",
            }

        return brand

    def _generate_contact(
        self,
        contact_info: ContactInfo,
        brand_analysis: BrandAnalysis,
        language_code: str,
    ) -> Dict[str, Any]:
        """Generate contact_info.yaml config."""
        contact = {
            "contact": {
                "company_name": contact_info.company_name_persian or contact_info.company_name_arabic or contact_info.company_name or "",
                "company_name_english": contact_info.company_name or "",
                "business_type": "Organization",
                "address": {
                    "street": "",
                    "city": contact_info.city or "",
                    "country": contact_info.country or "",
                    "postal_code": "",
                },
                "phone": contact_info.primary_phone or "",
                "email": contact_info.primary_email or "",
                "website": contact_info.website or "",
                "social_profiles": [],
                "service_areas": [],
                "description": brand_analysis.tagline or "",
            }
        }

        # Add social profiles
        for platform, url in contact_info.social_links.items():
            if url:
                contact["contact"]["social_profiles"].append(url)

        # Add service areas from geographic focus
        for region in brand_analysis.geographic_focus[:5]:
            contact["contact"]["service_areas"].append({
                "name": region,
                "type": "Region",
            })

        # Add address if available
        if contact_info.address:
            contact["contact"]["address"]["street"] = contact_info.address

        return contact

    def preview(
        self,
        client_id: str,
        contact_info: ContactInfo,
        brand_analysis: BrandAnalysis,
        language_code: str = "en",
        google_sheet_id: Optional[str] = None,
        wordpress_url: Optional[str] = None,
    ) -> Dict[str, str]:
        """
        Preview configuration files without writing to disk.

        Returns a dict of filename → YAML content as strings.
        Use this for API preview endpoints.

        Args:
            client_id: Unique client identifier (lowercase, underscores)
            contact_info: ContactInfo from ContactExtractor
            brand_analysis: BrandAnalysis from BrandAnalyzer
            language_code: Primary language code (en, fa, ar, ku)
            google_sheet_id: Optional Google Sheets ID for keywords
            wordpress_url: Optional WordPress site URL

        Returns:
            Dict mapping filename to YAML content string
        """
        # Sanitize client_id
        client_id = self._sanitize_client_id(client_id)

        # Determine language settings
        is_rtl = language_code in self.RTL_LANGUAGES
        lang_info = self.LANGUAGE_NAMES.get(language_code, self.LANGUAGE_NAMES["en"])

        # Generate each config
        profile_config = self._generate_profile(
            client_id=client_id,
            contact_info=contact_info,
            language_code=language_code,
            is_rtl=is_rtl,
            google_sheet_id=google_sheet_id,
            wordpress_url=wordpress_url,
        )

        brand_config = self._generate_brand(
            brand_analysis=brand_analysis,
            language_code=language_code,
            lang_info=lang_info,
            is_rtl=is_rtl,
        )

        contact_config = self._generate_contact(
            contact_info=contact_info,
            brand_analysis=brand_analysis,
            language_code=language_code,
        )

        # Convert to YAML strings
        return {
            "profile.yaml": self._to_yaml_string(profile_config),
            f"brand_{language_code}.yaml": self._to_yaml_string(brand_config),
            "contact_info.yaml": self._to_yaml_string(contact_config),
        }

    def _to_yaml_string(self, data: Dict[str, Any]) -> str:
        """
        Convert config dict to YAML string with header comments.

        Args:
            data: Config dictionary

        Returns:
            YAML string with header comments
        """
        import io

        # Custom representer for clean output
        def str_representer(dumper, data):
            if '\n' in data:
                return dumper.represent_scalar('tag:yaml.org,2002:str', data, style='|')
            return dumper.represent_scalar('tag:yaml.org,2002:str', data)

        yaml.add_representer(str, str_representer)

        output = io.StringIO()
        output.write(f"# Auto-generated by Smart Client Onboarding\n")
        output.write(f"# Generated: {datetime.now().isoformat()}\n")
        output.write(f"# Epic 19: Smart Client Intelligence System\n\n")

        yaml.dump(
            data,
            output,
            default_flow_style=False,
            allow_unicode=True,
            sort_keys=False,
            width=120,
        )

        return output.getvalue()

    def _write_yaml(self, path: Path, data: Dict[str, Any]) -> None:
        """
        Write config data to YAML file.

        Args:
            path: File path
            data: Config dictionary
        """
        yaml_content = self._to_yaml_string(data)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(yaml_content)

        logger.debug(f"Wrote config to {path}")


# Convenience function
def generate_client_config(
    client_id: str,
    contact_info: ContactInfo,
    brand_analysis: BrandAnalysis,
    **kwargs
) -> Dict[str, Any]:
    """
    Convenience function to generate client config.

    Args:
        client_id: Unique client identifier
        contact_info: ContactInfo from extractor
        brand_analysis: BrandAnalysis from analyzer
        **kwargs: Additional options (language_code, google_sheet_id, etc.)

    Returns:
        Generated config result
    """
    generator = ConfigGenerator()
    return generator.generate(
        client_id=client_id,
        contact_info=contact_info,
        brand_analysis=brand_analysis,
        **kwargs
    )
