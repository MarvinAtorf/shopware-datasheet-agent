"""Settings the Shopware App reads from the environment."""

from dataclasses import dataclass


@dataclass(frozen=True)
class AppConfig:
    """Identity and the two base URLs for one running app process.

    shopware_url is the Admin API host. The shop URL stored at registration
    is not this value.
    """

    app_name: str
    app_secret: str
    url_internal: str
    url_public: str
    shopware_url: str
