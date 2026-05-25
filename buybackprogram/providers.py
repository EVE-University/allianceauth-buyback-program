from esi.openapi_clients import ESIClientProvider

from . import __version__

# ESIClientProvider in v9 uses ua_appname and ua_version instead of app_info_text
# We also no longer need to pass a local spec_file, as aiopenapi3 handles it.
esi = ESIClientProvider(
    compatibility_date="2025-07-23",
    ua_appname="aa-buyback-program",
    ua_version=__version__,
)
