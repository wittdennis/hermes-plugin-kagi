from hermes_sdk import Plugin

from .provider import KagiWebSearchProvider

plugin = Plugin()
plugin.provider(KagiWebSearchProvider)
