"""Worker-only credentials and safe processing-log events."""
import os
import re


def _entries(env):
    numbered = sorted((int(m.group(1)), name, value.strip())
                      for name, value in env.items()
                      if (m := re.fullmatch(r'GEMINI_API_KEY_(\d+)', name)) and value.strip())
    if numbered:
        candidates = [(name, value) for _, name, value in numbered]
    else:
        raw = env.get('GEMINI_API_KEYS', '').strip()
        candidates = [(f'GEMINI_API_KEYS[{i}]', value.strip()) for i, value in enumerate(raw.split(','), 1)] if raw else [('GEMINI_API_KEY', env.get('GEMINI_API_KEY', '').strip())]
    seen = set()
    result = []
    for name, value in candidates:
        if value and value not in seen:
            seen.add(value)
            result.append((name, value))
    return tuple(result)


def configured_keys(env=None):
    return tuple(value for _, value in _entries(os.environ if env is None else env))


def all_secret_keys(env=None):
    env = os.environ if env is None else env
    return tuple(v.strip() for n, value in env.items()
                 if n in ('GEMINI_API_KEY', 'GEMINI_API_KEYS') or re.fullmatch(r'GEMINI_API_KEY_\d+', n)
                 for v in value.split(',') if v.strip())


def redact(text, keys=None):
    for key in sorted(all_secret_keys() if keys is None else keys, key=len, reverse=True):
        if key:
            text = text.replace(key, '[redacted]')
    return re.sub(r'(?<![A-Za-z0-9_])(?:AIza[A-Za-z0-9_-]+|AQ\.[A-Za-z0-9_-]+)', '[redacted]', text)


def status_code(value):
    code = getattr(value, 'code', None) or getattr(value, 'status_code', None)
    try:
        return int(code)
    except (ValueError, TypeError):
        return None


def is_invalid_credential(value):
    code = status_code(value)
    if code == 401:
        return True
    if code != 400:
        return False
    try:
        msg = str(value.json()).lower() if callable(getattr(value, 'json', None)) else str(value).lower()
    except Exception:
        return False
    return any(s in msg for s in ('api_key_invalid', 'api key not valid', 'api key is invalid', 'invalid api key'))


class KeyPool:
    def __init__(self, env=None):
        env = os.environ if env is None else env
        entries = _entries(env)
        self.keys = tuple(v for _, v in entries)
        self.labels = tuple(n for n, _ in entries)
        if not self.keys:
            raise RuntimeError('Configure GEMINI_API_KEY_01 (or GEMINI_API_KEY / GEMINI_API_KEYS) in .env.')
        self.authorized = env.get('GEMINI_QUOTA_FAILOVER', 'off').strip().lower() == 'authorized'
        self.skip_invalid = env.get('GEMINI_INVALID_KEY_FAILOVER', 'off').strip().lower() == 'on'
        self.index = 0
        self.confirmed = set()
        self.log(f'{len(self.keys)} credential(s) configured; quota failover: {"authorized" if self.authorized else "off"}; invalid-key fallback: {"on" if self.skip_invalid else "off"}.')
        self.log(f'Using {self.label}.')

    @staticmethod
    def log(message):
        print(f'[Gemini keys] {message}', flush=True)

    @property
    def active(self):
        return self.keys[self.index]

    @property
    def label(self):
        return self.labels[self.index]

    def advance(self, reason='quota'):
        allowed = self.authorized if reason == 'quota' else self.skip_invalid
        if not allowed:
            self.log(f'{reason.capitalize()} fallback disabled; keeping {self.label}.')
            return False
        if self.index + 1 >= len(self.keys):
            self.log(f'No remaining configured credential after {self.label}; returning error to stage.')
            return False
        old = self.label
        self.index += 1
        self.log(f'Switching {old} -> {self.label} ({"provider-authorized quota failover" if reason == "quota" else "authentication fallback"}).')
        return True

    def _handle(self, result):
        code = status_code(result)
        if is_invalid_credential(result):
            self.log(f'{self.label}: HTTP {code} — credential rejected (invalid or unsupported authentication).')
            return self.advance('authentication')
        if code == 429:
            self.log(f'{self.label}: HTTP 429 — rate limit or quota reached.')
            return self.advance('quota')
        if code == 403:
            self.log(f'{self.label}: HTTP 403 — access denied; no automatic switch.')
        return False

    def _record(self, result, model, kind, failed=False):
        if not model: return
        try:
            from studio.gemini_usage import record
            code = status_code(result)
            outcome = f'HTTP {code}' if code is not None and not 200 <= code < 300 else (type(result).__name__ if failed else 'success')
            record(self.label,self.active,model,kind,outcome,result)
        except Exception:
            self.log('Usage recording unavailable; processing continues.')

    def call(self, operation, *, model=None, kind='generation'):
        """Bounded fallback; never switch for network, general permission or model errors."""
        while True:
            try:
                result = operation(self.active)
            except Exception as exc:
                self._record(exc, model, kind, failed=True)
                if self._handle(exc):
                    continue
                raise
            self._record(result, model, kind)
            if self._handle(result):
                continue
            code = status_code(result)
            if (code is None or 200 <= code < 300) and self.index not in self.confirmed:
                self.confirmed.add(self.index)
                self.log(f'{self.label}: API request successful.')
            return result


class GeminiClients:
    def __init__(self, pool, factory):
        self.pool = pool
        self.factory = factory
        self.clients = {}

    def get(self, key):
        if key not in self.clients:
            self.clients[key] = self.factory(key)
        return self.clients[key]

    def call(self, operation, **kwargs):
        return self.pool.call(lambda key: operation(self.get(key)), **kwargs)
