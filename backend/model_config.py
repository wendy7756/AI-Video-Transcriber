"""One model selection policy for browser requests, CLI and MCP."""
import os
from dataclasses import dataclass, field
from urllib.parse import urlsplit
from ipaddress import ip_address

import openai

LOCAL_PORTS = {"ollama": 11434, "lmstudio": 1234, "vllm": 8001}
CLOUD = {"openai": "https://api.openai.com/v1", "openrouter": "https://openrouter.ai/api/v1"}
PROVIDERS = (*LOCAL_PORTS, *CLOUD, "custom")
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "host.docker.internal"}


@dataclass(frozen=True)
class ModelConfig:
    provider: str = "server"
    url: str = ""
    model: str = ""
    key: str = field(default="", repr=False)
    local: bool = False

    def client(self, timeout=300):
        if not self.key:
            return None
        options = {}
        if self.local:
            # Never forward a local transcript via an HTTP proxy or redirect.
            options.update(http_client=openai.DefaultHttpxClient(
                trust_env=False, follow_redirects=False), max_retries=0)
        return openai.OpenAI(api_key=self.key, base_url=self.url, timeout=timeout, **options)


def resolve(provider="", base_url="", api_key="", model="", *, discovery=False):
    """Explicit endpoints never inherit credentials or model IDs from another server."""
    provider = (provider or "").strip().lower()
    url = (base_url or "").strip().rstrip("/")
    key = (api_key or "").strip()
    model = (model or "").strip()
    use_env = not (provider or url or key)
    if use_env:
        provider = os.getenv("LLM_PROVIDER", "").strip().lower()
        url = os.getenv("OPENAI_BASE_URL", "").strip().rstrip("/")
        model = model or os.getenv("OPENAI_MODEL", "").strip()
    if provider and provider not in PROVIDERS:
        raise ValueError("Unknown model provider")
    if not url:
        if provider in LOCAL_PORTS:
            host = os.getenv("LLM_LOCAL_HOST", "127.0.0.1")
            url = f"http://{host}:{LOCAL_PORTS[provider]}/v1"
        elif provider == "custom":
            raise ValueError("Enter a model server URL")
        else:
            url = CLOUD[provider or "openai"]
    parsed = urlsplit(url)
    if (parsed.scheme not in ("https", "http") or not parsed.hostname or parsed.username is not None
            or parsed.query or parsed.fragment or "\\" in url or any(c.isspace() for c in url)):
        raise ValueError("Use an HTTP(S) base URL without credentials or query parameters")
    local_host = parsed.hostname in LOCAL_HOSTS
    local = provider in LOCAL_PORTS or local_host
    if provider in LOCAL_PORTS and not local_host:
        # Only an operator can opt into a LAN endpoint, never a browser form.
        try:
            address = ip_address(parsed.hostname)
            private = address.is_private and not (address.is_link_local or address.is_unspecified)
        except ValueError:
            private = False
        if not use_env or not private:
            raise ValueError("Use localhost or set a private IP in the server environment")
    if local:
        if parsed.port == 0:
            raise ValueError("Invalid port")
        if not parsed.path.strip("/"):
            url += "/v1"
        if parsed.hostname in ("localhost", "127.0.0.1") and os.getenv("LLM_LOCAL_HOST") == "host.docker.internal":
            url = parsed._replace(netloc=f"host.docker.internal:{parsed.port}" if parsed.port else "host.docker.internal",
                                  path=urlsplit(url).path).geturl()
        if not model and not discovery:
            raise ValueError("Choose a local model or set OPENAI_MODEL")
        if model.lower().endswith((":cloud", "-cloud")):
            raise ValueError("Choose a downloaded model, not a cloud model")
        key = key or (os.getenv("LLM_API_KEY") if use_env else "") or "local"
    else:
        if use_env:
            key = os.getenv("OPENAI_API_KEY", "").strip()
        if not key and (not use_env or provider or discovery):
            raise ValueError("Provide an API key for this endpoint")
    return ModelConfig(provider or ("custom" if base_url else "server"), url, model, key, local)
