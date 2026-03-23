from __future__ import annotations

import atexit
import copy
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional

import yaml

JsonDict = Dict[str, Any]


class ConfigError(RuntimeError):
    pass


def _deep_merge(base: JsonDict, override: JsonDict) -> JsonDict:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _nested_get(data: JsonDict, path: str, default: Any = None) -> Any:
    current: Any = data
    for part in path.split('.'):
        if not isinstance(current, dict) or part not in current:
            return default
        current = current[part]
    return current


def _nested_set(data: JsonDict, path: str, value: Any) -> None:
    parts = path.split('.')
    current = data
    for part in parts[:-1]:
        if part not in current or not isinstance(current[part], dict):
            current[part] = {}
        current = current[part]
    current[parts[-1]] = value


def _nested_delete(data: JsonDict, path: str) -> None:
    parts = path.split('.')
    current = data
    parents: list[tuple[JsonDict, str]] = []
    for part in parts[:-1]:
        child = current.get(part)
        if not isinstance(child, dict):
            return
        parents.append((current, part))
        current = child
    current.pop(parts[-1], None)
    for parent, key in reversed(parents):
        child = parent.get(key)
        if isinstance(child, dict) and not child:
            parent.pop(key, None)
        else:
            break


@dataclass
class ConfigPaths:
    root: Path
    config_dir: Path = field(init=False)
    state_dir: Path = field(init=False)
    prompts_file: Path = field(init=False)
    modes_file: Path = field(init=False)
    tools_file: Path = field(init=False)
    runtime_overrides_file: Path = field(init=False)

    def __post_init__(self) -> None:
        self.root = self.root.resolve()
        self.config_dir = self.root / 'config'
        self.state_dir = self.root / 'state'
        self.prompts_file = self.config_dir / 'prompts.yaml'
        self.modes_file = self.config_dir / 'modes.yaml'
        self.tools_file = self.config_dir / 'tools.yaml'
        self.runtime_overrides_file = self.state_dir / 'runtime_overrides.yaml'


class ConfigManager:
    def __init__(self, root: str | Path, autosave_runtime_on_exit: bool = True) -> None:
        self.paths = ConfigPaths(Path(root))
        self._lock = threading.RLock()
        self.base_config: JsonDict = {}
        self.runtime_overrides: JsonDict = {}
        self.effective_config: JsonDict = {}
        if autosave_runtime_on_exit:
            atexit.register(self._safe_atexit_save)

    def load(self) -> None:
        with self._lock:
            self.paths.config_dir.mkdir(parents=True, exist_ok=True)
            self.paths.state_dir.mkdir(parents=True, exist_ok=True)
            self.base_config = {
                'prompts': self._read_yaml(self.paths.prompts_file),
                'modes': self._read_yaml(self.paths.modes_file),
                'tools': self._read_yaml(self.paths.tools_file),
            }
            self.runtime_overrides = self._read_yaml(self.paths.runtime_overrides_file)
            self.effective_config = _deep_merge(self.base_config, self.runtime_overrides)
            self._normalize_effective_config()

    def reload(self) -> None:
        self.load()

    def get(self, path: str, default: Any = None) -> Any:
        with self._lock:
            return copy.deepcopy(_nested_get(self.effective_config, path, default))

    def set_runtime(self, path: str, value: Any, persist: bool = True) -> None:
        with self._lock:
            _nested_set(self.runtime_overrides, path, value)
            self.effective_config = _deep_merge(self.base_config, self.runtime_overrides)
            self._normalize_effective_config()
            if persist:
                self.save_runtime_overrides()

    def clear_runtime(self, path: Optional[str] = None, persist: bool = True) -> None:
        with self._lock:
            if path is None:
                self.runtime_overrides = {}
            else:
                _nested_delete(self.runtime_overrides, path)
            self.effective_config = _deep_merge(self.base_config, self.runtime_overrides)
            self._normalize_effective_config()
            if persist:
                self.save_runtime_overrides()

    def save_runtime_overrides(self) -> None:
        with self._lock:
            self.paths.state_dir.mkdir(parents=True, exist_ok=True)
            self._write_yaml(self.paths.runtime_overrides_file, self.runtime_overrides)

    def get_assistant_name(self) -> str:
        return self.get('prompts.system.name', 'Aster')

    def get_intro_message(self) -> str:
        intro = self.get('prompts.intro.startup_message', '')
        if isinstance(intro, str) and intro.strip():
            return intro
        return f"Hello, I'm {self.get_assistant_name()}. How can I help?"

    def get_identity_prompt(self) -> str:
        return self.get(
            'prompts.system.identity',
            'You are Aster, a calm and capable GNOME desktop AI assistant.',
        )

    def get_style_prompt(self) -> str:
        style = self.get('prompts.system.style', {})
        if not isinstance(style, dict):
            return ''
        parts: list[str] = []
        if style.get('tone'):
            parts.append(f"Tone: {style['tone']}.")
        if style.get('verbosity'):
            parts.append(f"Verbosity: {style['verbosity']}.")
        if style.get('brevity_hint'):
            parts.append(str(style['brevity_hint']).strip())
        return ' '.join(x for x in parts if x).strip()

    def get_routing_flags(self) -> JsonDict:
        routing = self.get('prompts.system.routing', {})
        if not isinstance(routing, dict):
            routing = {}
        return {
            'use_doc_prefix': bool(routing.get('use_doc_prefix', True)),
            'use_system_prefix': bool(routing.get('use_system_prefix', True)),
            'doc_prefixes': routing.get('doc_prefixes', ['DOC:', 'DOC ']),
            'system_prefixes': routing.get('system_prefixes', ['SYSTEM:', 'SYS:']),
        }

    def get_mode(self, mode_name: Optional[str] = None) -> JsonDict:
        selected = mode_name or self.get('modes.default_mode', 'general')
        return self.get(f'modes.modes.{selected}', {}) or {}

    def build_system_prompt(self, mode_name: Optional[str] = None) -> str:
        identity = str(self.get_identity_prompt()).strip()
        style = str(self.get_style_prompt()).strip()
        mode = self.get_mode(mode_name)
        parts: list[str] = []
        if identity:
            parts.append(identity)
        if style:
            parts.append(style)
        if isinstance(mode, dict) and mode:
            if mode.get('label'):
                parts.append(f"Current mode: {mode['label']}.")
            if mode.get('description'):
                parts.append(str(mode['description']).strip())
            if mode.get('use_system_context'):
                parts.append('System context is allowed in this mode when requested by routing.')
            if mode.get('use_document_context'):
                parts.append('Document context is allowed in this mode when requested by routing.')
        return '\n\n'.join(x for x in parts if x).strip()

    def _normalize_effective_config(self) -> None:
        prompts = self.effective_config.setdefault('prompts', {})
        if not isinstance(prompts, dict):
            self.effective_config['prompts'] = {}
            prompts = self.effective_config['prompts']
        system = prompts.setdefault('system', {})
        if not isinstance(system, dict):
            prompts['system'] = {}
            system = prompts['system']
        intro = prompts.setdefault('intro', {})
        if not isinstance(intro, dict):
            prompts['intro'] = {}
            intro = prompts['intro']
        modes = self.effective_config.setdefault('modes', {})
        if not isinstance(modes, dict):
            self.effective_config['modes'] = {}
            modes = self.effective_config['modes']
        modes.setdefault('default_mode', 'general')
        modes.setdefault('modes', {})
        tools = self.effective_config.setdefault('tools', {})
        if not isinstance(tools, dict):
            self.effective_config['tools'] = {}
            tools = self.effective_config['tools']
        nested_tools = tools.get('tools')
        if isinstance(nested_tools, dict):
            for key, value in nested_tools.items():
                tools.setdefault(key, value)
        system.setdefault('name', 'Aster')
        system.setdefault('identity', 'You are Aster, a calm and capable GNOME desktop AI assistant.')
        system.setdefault('routing', {
            'use_doc_prefix': True,
            'use_system_prefix': True,
            'doc_prefixes': ['DOC:', 'DOC '],
            'system_prefixes': ['SYSTEM:', 'SYS:'],
        })
        intro.setdefault('startup_message', f"Hello, I'm {system['name']}. How can I help?")

    def _safe_atexit_save(self) -> None:
        try:
            self.save_runtime_overrides()
        except Exception:
            pass

    @staticmethod
    def _read_yaml(path: Path) -> JsonDict:
        if not path.exists():
            return {}
        raw = path.read_text(encoding='utf-8').strip()
        if not raw:
            return {}
        data = yaml.safe_load(raw)
        if data is None:
            return {}
        if not isinstance(data, dict):
            raise ConfigError(f'Expected mapping at {path}, got {type(data).__name__}')
        return data

    @staticmethod
    def _write_yaml(path: Path, data: JsonDict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            yaml.safe_dump(data, sort_keys=False, default_flow_style=False, allow_unicode=True),
            encoding='utf-8',
        )
