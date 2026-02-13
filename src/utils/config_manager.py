"""
ConfigManager - Central Configuration Loading for Multi-Client Support
Epic 18: Multi-Tenant Multi-Language Platform

Loads configuration from YAML files and provides simple access API.
Designed for surgical precision - minimal changes to existing workflow.

Usage:
    from src.utils.config_manager import get_config_manager

    config = get_config_manager()
    company_name = config.get('contact.company_name', 'Default Company')
    phone = config.get('contact.phone_display')

Epic 18 Enhancement: Added validation for required keys
    config.get_required('contact.company_name')  # Raises ConfigurationError if missing
    config.validate()  # Validates all required keys on startup
"""

from typing import Any, Dict, Optional, List
from pathlib import Path
from loguru import logger
import yaml


class ConfigurationError(Exception):
    """
    Raised when required configuration is missing or invalid.
    Epic 18: Fail-fast validation for multi-tenant safety.
    """
    pass


# Required configuration keys for content generation
# These MUST be present for the workflow to function correctly
REQUIRED_KEYS = [
    'contact.company_name',
    'contact.phone_display',
    'brand.company.name',
    'brand.geographic_coverage.primary_iraq',  # List of cities
]

# Singleton instance
_config_manager_instance = None


class ConfigManager:
    """
    Central configuration manager for loading client configs.

    Loads from client-specific directory if available:
    - config/clients/{client_id}/contact_info.yaml
    - config/clients/{client_id}/brand_context.yaml
    - config/clients/{client_id}/image_prompts.yaml

    Falls back to default config/ directory if client-specific config doesn't exist.

    Epic 18: Multi-Tenant Multi-Language Platform support.
    """

    def __init__(self, config_dir: Optional[Path] = None, client_id: str = "directdrive", language_code: str = "en"):
        """
        Initialize ConfigManager.

        Args:
            config_dir: Path to config directory. Defaults to project config/
            client_id: Client identifier (e.g., 'directdrive', 'nordic_bakery').
            language_code: Language code (e.g., 'en', 'ar').
        """
        # Store client_id and language_code as instance attributes
        self.client_id = client_id
        self.language_code = language_code

        # Determine base config directory
        base_config_dir = Path(__file__).parent.parent.parent / "config"

        if config_dir is not None:
            self.config_dir = Path(config_dir)
        else:
            # Try client-specific directory first
            client_config_dir = base_config_dir / "clients" / client_id
            if client_config_dir.exists():
                self.config_dir = client_config_dir
                logger.info(f"ConfigManager: Using client-specific config from: {client_config_dir}")
            else:
                # Fall back to default config directory
                self.config_dir = base_config_dir
                logger.info(f"ConfigManager: Client config not found for '{client_id}', using default: {base_config_dir}")

        # Store base config dir for fallback loading
        self._base_config_dir = base_config_dir

        # Cache for loaded configs
        self._cache: Dict[str, Dict] = {}

        # Load all configs on init
        self._load_all_configs()

        logger.info(f"ConfigManager initialized for client '{client_id}' (lang: {language_code}) from: {self.config_dir}")

    def _load_all_configs(self) -> None:
        """Load all configuration files into cache.

        Tries to load from client-specific directory first, then falls back
        to base config directory if file not found.
        """
        config_files = {
            'contact': 'contact_info.yaml',
            'brand': 'brand_context.yaml',
            'images': 'image_prompts.yaml',
        }

        for key, filename in config_files.items():
            filepath = self.config_dir / filename
            loaded = False

            # Try client-specific path first
            if filepath.exists():
                try:
                    with open(filepath, 'r', encoding='utf-8') as f:
                        self._cache[key] = yaml.safe_load(f) or {}
                    logger.debug(f"ConfigManager: Loaded {filename} from client config")
                    loaded = True
                except Exception as e:
                    logger.warning(f"ConfigManager: Failed to load {filename}: {e}")

            # Fall back to base config directory if not loaded
            if not loaded and hasattr(self, '_base_config_dir'):
                fallback_path = self._base_config_dir / filename
                if fallback_path.exists() and fallback_path != filepath:
                    try:
                        with open(fallback_path, 'r', encoding='utf-8') as f:
                            self._cache[key] = yaml.safe_load(f) or {}
                        logger.debug(f"ConfigManager: Loaded {filename} from base config (fallback)")
                        loaded = True
                    except Exception as e:
                        logger.warning(f"ConfigManager: Failed to load fallback {filename}: {e}")

            if not loaded:
                logger.warning(f"ConfigManager: Config file not found: {filepath}")
                self._cache[key] = {}

    def _get_nested(self, data: Dict, path: str, default: Any = None) -> Any:
        """
        Get nested value from dict using dot notation.

        Args:
            data: Dictionary to search
            path: Dot-separated path (e.g., 'contact.phone_display')
            default: Default value if not found

        Returns:
            Value at path or default
        """
        keys = path.split('.')
        current = data

        for key in keys:
            if isinstance(current, dict) and key in current:
                current = current[key]
            else:
                return default

        return current

    def get(self, path: str, default: Any = None) -> Any:
        """
        Get configuration value using dot notation.

        Searches across all loaded configs in order:
        1. contact (contact_info.yaml)
        2. brand (brand_context.yaml)
        3. images (image_prompts.yaml)

        Args:
            path: Dot-separated path (e.g., 'contact.company_name')
            default: Default value if not found

        Returns:
            Configuration value or default

        Examples:
            config.get('contact.company_name')  # "Direct Drive Logistic"
            config.get('contact.phone_display')  # "(+964) 750 953 9899"
            config.get('brand.company.name')  # "Direct Drive Logistic"
            config.get('brand.brand_voice.tone')  # "Professional, confident..."
        """
        # Check if path specifies a config namespace
        parts = path.split('.', 1)

        if len(parts) == 2 and parts[0] in self._cache:
            # Direct namespace access: 'contact.phone_display'
            namespace = parts[0]
            subpath = parts[1]
            result = self._get_nested(self._cache[namespace], subpath)
            if result is not None:
                return result

        # Search across all configs
        for namespace, config in self._cache.items():
            result = self._get_nested(config, path)
            if result is not None:
                return result

        return default

    def get_contact(self, key: str, default: Any = None) -> Any:
        """
        Get value from contact_info.yaml.

        Convenience method for contact information.

        Args:
            key: Key path within contact config
            default: Default value if not found

        Examples:
            config.get_contact('company_name')  # "Direct Drive Logistic"
            config.get_contact('phone_display')  # "(+964) 750 953 9899"
            config.get_contact('email')  # "Erbil@DirectDriveLogistic.com"
        """
        contact_data = self._cache.get('contact', {}).get('contact', {})
        return self._get_nested(contact_data, key, default)

    def get_brand(self, key: str, default: Any = None) -> Any:
        """
        Get value from brand_context.yaml.

        Convenience method for brand information.

        Args:
            key: Key path within brand config
            default: Default value if not found

        Examples:
            config.get_brand('company.name')  # "Direct Drive Logistic"
            config.get_brand('brand_voice.tone')  # "Professional, confident..."
        """
        return self._get_nested(self._cache.get('brand', {}), key, default)

    def get_prompt(self, key: str, default: str = "") -> str:
        """
        Get prompt template from brand_context.yaml.

        Convenience method for prompt injection templates.

        Args:
            key: Key path within prompt_injection section
            default: Default prompt if not found

        Examples:
            config.get_prompt('introduction.template')
            config.get_prompt('body_content.template')
        """
        return self._get_nested(
            self._cache.get('brand', {}),
            f'prompt_injection.{key}',
            default
        )

    def get_geographic(self, key: str, default: Any = None) -> Any:
        """
        Get geographic information from brand_context.yaml.

        Args:
            key: Key path within geographic_coverage section
            default: Default value if not found

        Examples:
            config.get_geographic('primary_iraq')  # List of cities
        """
        return self._get_nested(
            self._cache.get('brand', {}),
            f'geographic_coverage.{key}',
            default
        )

    def get_client_profile(self) -> Dict[str, Any]:
        """
        Load client profile from profile.yaml.

        Epic 18 Batch 1.5: Per-client integration configuration.

        Returns:
            Dict with profile data or empty dict if not found
        """
        if not hasattr(self, '_profile_cache'):
            profile_path = self.config_dir / "profile.yaml"
            if profile_path.exists():
                try:
                    with open(profile_path, 'r', encoding='utf-8') as f:
                        self._profile_cache = yaml.safe_load(f) or {}
                except Exception as e:
                    logger.warning(f"ConfigManager: Failed to load profile.yaml: {e}")
                    self._profile_cache = {}
            else:
                self._profile_cache = {}
        return self._profile_cache

    def get_integration(self, path: str, default: Any = None) -> Any:
        """
        Get integration config using dot notation.

        Epic 18 Batch 1.5: Access per-client integration settings.

        Args:
            path: Dot-separated path (e.g., 'google_sheets.competitors_tab')
            default: Default value if not found

        Returns:
            Configuration value or default

        Example:
            config.get_integration('google_sheets.competitors_tab')  # "Competitors_EN"
        """
        profile = self.get_client_profile()
        integrations = profile.get('integrations', {})
        return self._get_nested(integrations, path, default)

    def reload(self) -> None:
        """Reload all configuration files."""
        self._cache.clear()
        self._load_all_configs()
        logger.info("ConfigManager: Reloaded all configs")

    def get_required(self, path: str) -> Any:
        """
        Get required configuration value. Raises ConfigurationError if missing.

        Epic 18: Fail-fast validation for multi-tenant safety.
        Use this for values that MUST exist for content generation to work.

        Args:
            path: Dot-separated path (e.g., 'contact.company_name')

        Returns:
            Configuration value (never None)

        Raises:
            ConfigurationError: If value is missing or None

        Examples:
            company = config.get_required('contact.company_name')  # "Direct Drive Logistic"
            config.get_required('nonexistent.key')  # Raises ConfigurationError
        """
        value = self.get(path)

        if value is None:
            raise ConfigurationError(
                f"Required configuration missing: '{path}'\n"
                f"Please ensure this key exists in your config files.\n"
                f"Config directory: {self.config_dir}"
            )

        # Also catch empty strings for required values
        if isinstance(value, str) and not value.strip():
            raise ConfigurationError(
                f"Required configuration is empty: '{path}'\n"
                f"Please provide a non-empty value in your config files."
            )

        return value

    def validate(self, additional_keys: Optional[List[str]] = None) -> bool:
        """
        Validate that all required configuration keys are present.

        Epic 18: Startup validation for multi-tenant safety.
        Call this on application startup to catch configuration errors early.

        Args:
            additional_keys: Optional list of additional keys to validate

        Returns:
            True if all required keys are present

        Raises:
            ConfigurationError: If any required key is missing

        Example:
            config = get_config_manager()
            config.validate()  # Raises if any required key is missing
        """
        keys_to_check = list(REQUIRED_KEYS)
        if additional_keys:
            keys_to_check.extend(additional_keys)

        missing_keys = []
        empty_keys = []

        for key in keys_to_check:
            value = self.get(key)
            if value is None:
                missing_keys.append(key)
            elif isinstance(value, str) and not value.strip():
                empty_keys.append(key)

        if missing_keys or empty_keys:
            error_parts = []

            if missing_keys:
                error_parts.append(f"Missing keys: {missing_keys}")

            if empty_keys:
                error_parts.append(f"Empty keys: {empty_keys}")

            raise ConfigurationError(
                f"Configuration validation failed!\n"
                f"{' | '.join(error_parts)}\n"
                f"Config directory: {self.config_dir}"
            )

        logger.info(f"ConfigManager: Validated {len(keys_to_check)} required keys ✓")
        return True

    def get_language_name(self) -> str:
        """
        Get the full language name for the current language code.

        Epic 18 Batch 3: Multi-language support for prompt localization.

        Returns:
            str: 'English', 'Arabic', 'Persian', or 'Kurdish'

        Example:
            config = ConfigManager(language_code='ar')
            name = config.get_language_name()  # Returns 'Arabic'
        """
        language_names = {
            'en': 'English',
            'ar': 'Arabic',
            'fa': 'Persian',
            'ku': 'Kurdish'
        }
        return language_names.get(self.language_code, 'English')

    def get_text_direction(self) -> str:
        """
        Get the text direction for the current language.

        Epic 18 Batch 3: Multi-language support for RTL/LTR content.

        Returns:
            str: 'ltr' (left-to-right) or 'rtl' (right-to-left)

        Example:
            config = ConfigManager(language_code='ar')
            direction = config.get_text_direction()  # Returns 'rtl'
        """
        rtl_languages = {'ar', 'fa', 'ku', 'he', 'ur'}
        return 'rtl' if self.language_code in rtl_languages else 'ltr'

    def get_all_placeholders(self) -> Dict[str, Any]:
        """
        Get all standard placeholders for prompt template substitution.

        Epic 18: Central source for all placeholder values.
        Epic 18 Batch 3: Added output_language_name and text_direction.
        Returns a dict ready to be passed to safe_format() or PromptLoader.

        Returns:
            Dictionary with all standard placeholder values

        Example:
            placeholders = config.get_all_placeholders()
            # {'company_name': 'Direct Drive Logistic', 'region': 'Iraq & Kurdistan', ...}
        """
        # Extract city names from primary_iraq list of dicts
        primary_cities = self.get_brand('geographic_coverage.primary_iraq', []) or []
        if primary_cities and isinstance(primary_cities, list):
            # Handle list of dicts: [{'city': 'Baghdad', ...}, ...]
            if primary_cities and isinstance(primary_cities[0], dict):
                cities = ', '.join(c.get('city', '') for c in primary_cities if c.get('city'))
            else:
                # Handle list of strings
                cities = ', '.join(str(c) for c in primary_cities)
        else:
            cities = ''

        # Get region - default to "Iraq and Kurdistan" if not specified
        region = self.get_brand('geographic_coverage.region', 'Iraq and Kurdistan')

        return {
            'company_name': self.get_contact('company_name', 'Company'),
            'phone_number': self.get_contact('phone_display', ''),
            'email': self.get_contact('email', ''),
            'website_url': self.get_contact('website', ''),
            'region': region,
            'industry': self.get_brand('company.industry', 'logistics'),
            'cities': cities,
            'author_name': self.get_brand('company.name', 'Author'),
            # Epic 18 Batch 3: Language localization placeholders
            'output_language_name': self.get_language_name(),
            'text_direction': self.get_text_direction(),
        }


def get_config_manager(client_id: str = None, language_code: str = None) -> ConfigManager:
    """
    Get singleton ConfigManager instance.

    Args:
        client_id: Client identifier (e.g., 'directdrive', 'nordic_bakery').
                   If not provided, defaults to 'directdrive' with deprecation warning.
        language_code: Language code (e.g., 'en', 'ar'). Optional.

    Returns:
        ConfigManager instance

    Usage:
        from src.utils.config_manager import get_config_manager

        # New usage (recommended):
        config = get_config_manager(client_id='directdrive', language_code='en')

        # Legacy usage (deprecated, will warn):
        config = get_config_manager()
        company = config.get_contact('company_name')
    """
    global _config_manager_instance

    if client_id is None:
        import warnings
        warnings.warn(
            "get_config_manager() called without client_id. "
            "This will be required in v2.1. Defaulting to 'directdrive'.",
            DeprecationWarning,
            stacklevel=2
        )
        client_id = "directdrive"

    # Epic 18 Fix: Check if client_id OR language_code changed - recreate instance if so
    if _config_manager_instance is not None:
        if _config_manager_instance.client_id != client_id:
            logger.info(f"ConfigManager: Client changed from '{_config_manager_instance.client_id}' to '{client_id}', recreating instance")
            _config_manager_instance = None
        elif _config_manager_instance.language_code != language_code:
            logger.info(f"ConfigManager: Language changed from '{_config_manager_instance.language_code}' to '{language_code}', recreating instance")
            _config_manager_instance = None

    if _config_manager_instance is None:
        _config_manager_instance = ConfigManager(client_id=client_id, language_code=language_code)

    return _config_manager_instance


def reset_config_manager() -> None:
    """
    Reset the singleton ConfigManager instance.

    Used for testing or when switching between clients.
    Epic 18: Multi-Tenant support helper function.
    """
    global _config_manager_instance
    _config_manager_instance = None
