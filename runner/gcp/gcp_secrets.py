"""GCP Secret Manager access.

Deliberately not behind a provider-agnostic seam: this repo resists adding
extension points beyond Harness and EventSink until a second provider
actually shows up (see docs/concept.md §3.6). Named `gcp_secrets`, not
`secrets`, so that non-portability is honest rather than implied away.
"""

import os
import threading

from google.cloud import secretmanager

class SecretManager:
    """Process-wide singleton: every `SecretManager()` returns the same instance,
    so the secret cache is shared across callers."""

    _instance: "SecretManager | None" = None
    _lock = threading.Lock()
    cached_secrets: dict[str, str]

    def __new__(cls) -> "SecretManager":
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    instance = super().__new__(cls)
                    # Initialise state here, not in __init__, which Python would
                    # re-run on every SecretManager() call and wipe the cache.
                    instance.cached_secrets = {}
                    cls._instance = instance
        return cls._instance

    def get_secret(self, project_id: str, secret_id: str, version_id: str = "latest") -> str:
        """Fetch and decode one secret version from GCP Secret Manager."""

        # Check if the secret is already cached
        cache_key = f"{project_id}/{secret_id}/{version_id}"
        
        if cache_key in self.cached_secrets:
            return self.cached_secrets[cache_key]

        # Fetch the secret from GCP Secret Manager 
        client = secretmanager.SecretManagerServiceClient()
        
        name = f"projects/{project_id}/secrets/{secret_id}/versions/{version_id}"

        response = client.access_secret_version(request={"name": name})

        secret_value = response.payload.data.decode("UTF-8")

        # Cache the secret for future use
        self.cached_secrets[cache_key] = secret_value

        return secret_value

    def loaded_values(self) -> list[str]:
        """The values of every secret loaded so far, so that they can be kept out of what the run publishes."""

        return list(self.cached_secrets.values())
