"""30-adapter messaging ChannelRegistry, ChannelGateway, and `/more` pagination (F038)."""

from jarvis.channels.gateway import (
    CHANNEL_SPECS,
    BaseChannel,
    ChannelGateway,
    ChannelMessage,
    ChannelSpec,
    ChannelStatus,
    DiscordChannel,
    EmailChannel,
    SlackChannel,
    TelegramChannel,
    WebChatChannel,
    WebhookChannel,
    ensure_builtin_channels,
    get_channel_catalog,
    split_paginated_reply,
)

__all__ = [
    "CHANNEL_SPECS",
    "BaseChannel",
    "ChannelGateway",
    "ChannelMessage",
    "ChannelSpec",
    "ChannelStatus",
    "DiscordChannel",
    "EmailChannel",
    "SlackChannel",
    "TelegramChannel",
    "WebChatChannel",
    "WebhookChannel",
    "ensure_builtin_channels",
    "get_channel_catalog",
    "split_paginated_reply",
]
