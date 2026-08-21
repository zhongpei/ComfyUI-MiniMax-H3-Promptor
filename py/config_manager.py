"""
ComfyUI-Minimax-H3-Promptor configuration management.

The v1.2+ configuration format stores providers under stable ``prov_*`` IDs.
This module also accepts the pre-v1.2 provider-name format so existing local
installations can migrate without losing their selected provider or model.
"""

from __future__ import annotations

import copy
import json
import random
import shutil
import time
from pathlib import Path


_ROOT_DIR = Path(__file__).parent.parent

DEFAULT_CONFIG = {
    "version": "1.3.0",
    "providers": {
        "prov_1720000001": {
            "name": "openai",
            "type": "openai",
            "api_base": "https://api.openai.com/v1",
            "api_key": "",
            "model": "gpt-5",
            "enabled": True,
            "batch_vision": True,
        },
        "prov_1720000002": {
            "name": "anthropic",
            "type": "anthropic",
            "api_base": "https://api.anthropic.com/v1",
            "api_key": "",
            "model": "claude-3-5-sonnet-latest",
            "enabled": False,
            "batch_vision": True,
        },
        "prov_1720000003": {
            "name": "gemini",
            "type": "gemini",
            "api_base": "https://generativelanguage.googleapis.com/v1beta",
            "api_key": "",
            "model": "gemini-2.5-flash",
            "enabled": False,
            "batch_vision": True,
        },
        "prov_1720000004": {
            "name": "ollama",
            "type": "ollama",
            "api_base": "http://localhost:11434",
            "model": "llama3.2",
            "enabled": True,
            "batch_vision": False,
        },
        "prov_1720000005": {
            "name": "llamacpp",
            "type": "openai",
            "api_base": "http://127.0.0.1:8001/v1",
            "api_key": "",
            "model": "local-model",
            "enabled": True,
            "batch_vision": False,
            "batch_size": 1,
            "reasoning_budget": 2048,
        },
        "prov_1720000006": {
            "name": "lmstudio",
            "type": "openai",
            "api_base": "http://localhost:1234/v1",
            "api_key": "",
            "model": "local-model",
            "enabled": True,
            "batch_vision": False,
        },
    },
    "defaults": {
        "vision_provider": "prov_1720000001",
        "vision_model": "gpt-5",
        "vision_temperature": 0.2,
        "vision_max_tokens": 4096,
        "promptor_provider": "prov_1720000001",
        "promptor_model": "gpt-5",
        "promptor_temperature": 0.7,
        "promptor_max_tokens": 4096,
    },
}


class ConfigManager:
    """Load, migrate, and persist the H3 Promptor configuration."""

    def __init__(self, root_dir: str | Path | None = None):
        self.root_dir = Path(root_dir) if root_dir else _ROOT_DIR
        self.config_path = self.root_dir / "config.json"
        self.example_path = self.root_dir / "config.example.json"
        self._config: dict | None = None

    def load(self) -> dict:
        """Load configuration, migrating the legacy format once if needed."""
        if self._config is not None:
            return self._config

        if not self.config_path.exists():
            self._create_default_config()

        try:
            with open(self.config_path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
        except (json.JSONDecodeError, OSError) as exc:
            from .utils import log_error

            log_error(f"Failed to load config.json: {exc}. Using defaults.")
            loaded = copy.deepcopy(DEFAULT_CONFIG)

        normalized, migrated = self._migrate_and_normalize(loaded)
        self._config = self._merge_defaults(normalized, DEFAULT_CONFIG)

        if migrated:
            self._config["version"] = "1.3.0"
            self._backup_before_migration()
            if self.save(self._config):
                from .utils import log_info

                log_info("Migrated config.json to the v1.3 provider format.")

        return self._config

    @staticmethod
    def _provider_type(provider: dict, key: str = "") -> str:
        name = str(provider.get("name", key)).strip().lower()
        provider_type = str(provider.get("type", "")).strip().lower()
        if not provider_type:
            provider_type = "claude" if name == "claude" else name or "openai"
        return provider_type

    @classmethod
    def _normalize_provider(cls, key: str, raw_provider: object) -> dict:
        provider = dict(raw_provider) if isinstance(raw_provider, dict) else {}
        name = str(provider.get("name") or key).strip()
        provider_type = cls._provider_type({**provider, "name": name}, key)

        provider["name"] = name
        provider["type"] = provider_type
        if not provider.get("model") and provider.get("default_model"):
            provider["model"] = provider["default_model"]

        name_lower = name.lower()
        local_provider = name_lower in {"ollama", "llamacpp", "lmstudio"} or provider_type in {
            "ollama",
            "llamacpp",
        }
        provider.setdefault("enabled", True)
        provider.setdefault("batch_vision", not local_provider)

        if name_lower == "llamacpp" or provider_type == "llamacpp":
            provider.setdefault("reasoning_budget", 2048)
            provider.setdefault("batch_size", 1)

        return provider

    def _migrate_and_normalize(self, loaded: object) -> tuple[dict, bool]:
        """Return a normalized config and whether it needs to be persisted."""
        config = dict(loaded) if isinstance(loaded, dict) else copy.deepcopy(DEFAULT_CONFIG)
        raw_providers = config.get("providers")
        if not isinstance(raw_providers, dict):
            raw_providers = {}

        migrated = False
        providers: dict[str, dict] = {}
        old_to_new: dict[str, str] = {}

        for key, raw_provider in raw_providers.items():
            key_str = str(key)
            if key_str.lower().startswith("prov_"):
                new_key = key_str
            else:
                new_key = f"prov_{int(time.time() * 1000)}_{random.randint(1000, 9999)}"
                migrated = True
            providers[new_key] = self._normalize_provider(key_str, raw_provider)
            old_to_new[key_str.lower()] = new_key

        if not providers:
            providers = copy.deepcopy(DEFAULT_CONFIG["providers"])

        defaults = dict(config.get("defaults") or {})
        legacy_default = defaults.get("provider")
        preferred_default = (
            legacy_default
            or defaults.get("promptor_provider")
            or defaults.get("vision_provider")
        )

        def resolve_default(value: object) -> str | None:
            if value is None:
                return None
            value_str = str(value)
            if value_str in providers:
                return value_str
            if value_str.lower() in old_to_new:
                return old_to_new[value_str.lower()]
            for provider_key, provider in providers.items():
                if str(provider.get("name", "")).lower() == value_str.lower():
                    return provider_key
            return None

        preferred_key = resolve_default(preferred_default)
        for default_key in ("promptor_provider", "vision_provider"):
            resolved = resolve_default(defaults.get(default_key))
            if resolved:
                defaults[default_key] = resolved
            elif preferred_key:
                defaults[default_key] = preferred_key
                migrated = True

        if preferred_key and legacy_default:
            defaults["provider"] = legacy_default

        if "temperature" in defaults:
            defaults.setdefault("promptor_temperature", defaults["temperature"])
            defaults.setdefault("vision_temperature", defaults["temperature"])
        if "max_tokens" in defaults:
            defaults.setdefault("promptor_max_tokens", defaults["max_tokens"])
            defaults.setdefault("vision_max_tokens", defaults["max_tokens"])

        if config.get("version") != "1.3.0" or providers != raw_providers:
            migrated = True

        config["providers"] = providers
        config["defaults"] = defaults
        config["version"] = "1.3.0"
        return config, migrated

    def get_provider_config(self, provider_name: str) -> dict:
        """Get a provider by UUID, legacy name, or display name."""
        config = self.load()
        providers = config.get("providers", {})
        requested = str(provider_name or "").strip()
        requested_lower = requested.lower()

        if requested in providers:
            return providers[requested]

        for key, provider in providers.items():
            name = str(provider.get("name", key))
            model = str(provider.get("model", ""))
            expected = f"{name} ({model})" if model else name
            if requested_lower in {str(key).lower(), name.lower(), expected.lower()}:
                return provider

        from .utils import log_error

        log_error(
            f"Provider '{provider_name}' not found in config. "
            f"Available: {list(providers.keys())}"
        )
        return {}

    def find_provider_by_display_name(self, display_name: str) -> str:
        """Resolve a UI label or legacy provider name to its config UUID."""
        requested = str(display_name or "").strip()
        if not requested:
            defaults = self.get_defaults()
            return str(defaults.get("promptor_provider", ""))

        config = self.load()
        providers = config.get("providers", {})
        requested_lower = requested.lower()

        for key, provider in providers.items():
            name = str(provider.get("name", key))
            model = str(provider.get("model", ""))
            expected = f"{name} ({model})" if model else name
            if requested_lower in {
                str(key).lower(),
                name.lower(),
                expected.lower(),
            }:
                return key

        return requested

    def get_defaults(self) -> dict:
        return self.load().get("defaults", copy.deepcopy(DEFAULT_CONFIG["defaults"]))

    def get_available_providers(self) -> list[str]:
        return list(self.load().get("providers", {}).keys())

    def _create_default_config(self):
        from .utils import log_info

        if self.example_path.exists():
            shutil.copy2(self.example_path, self.config_path)
            log_info("Created config.json from config.example.json")
        else:
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(DEFAULT_CONFIG, f, indent=2, ensure_ascii=False)
            log_info("Created config.json with default settings")

        log_info(f"Please edit {self.config_path} to set your API keys.")

    def _backup_before_migration(self):
        """Keep the original config beside the migrated file."""
        if not self.config_path.exists():
            return
        backup = self.config_path.with_name("config.json.v1-backup")
        if backup.exists():
            backup = self.config_path.with_name(
                f"config.json.v1-backup-{int(time.time())}"
            )
        try:
            shutil.copy2(self.config_path, backup)
        except OSError:
            from .utils import log_warning

            log_warning(f"Could not create configuration backup at {backup}")

    @staticmethod
    def _merge_defaults(user_config: dict, defaults: dict) -> dict:
        """Recursively merge defaults without injecting duplicate providers."""
        merged = copy.deepcopy(defaults)
        if user_config.get("providers"):
            merged["providers"] = {}

        for key, value in user_config.items():
            if (
                key in merged
                and isinstance(merged[key], dict)
                and isinstance(value, dict)
            ):
                merged[key] = ConfigManager._merge_defaults(value, merged[key])
            else:
                merged[key] = value
        return merged

    def reload(self):
        self._config = None
        return self.load()

    def save(self, new_config: dict) -> bool:
        """Persist a configuration supplied by the Settings UI."""
        try:
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(new_config, f, indent=2, ensure_ascii=False)
            self._config = new_config
            return True
        except Exception as exc:
            from .utils import log_error

            log_error(f"Failed to save config.json: {exc}")
            return False


_config_manager: ConfigManager | None = None


def get_config_manager() -> ConfigManager:
    global _config_manager
    if _config_manager is None:
        _config_manager = ConfigManager()
    return _config_manager
