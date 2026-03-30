# publer/constants.py

PUBLER_PROVIDER_LABELS = {
    "facebook": "Facebook",
    "instagram": "Instagram",
    "twitter": "Twitter/X",
    "linkedin": "LinkedIn",
    "pinterest": "Pinterest",
    "google": "Google Business",
    "youtube": "YouTube",
    "tiktok": "TikTok",
    "wordpress": "WordPress",
    "telegram": "Telegram",
    "mastodon": "Mastodon",
    "threads": "Threads",
    "bluesky": "Bluesky",
}

PUBLER_SUPPORTED_CONTENT_TYPES = {
    "facebook": ["status", "photo", "video", "link", "carousel", "story", "reel", "gif"],
    "instagram": ["photo", "video", "carousel", "story", "reel"],
    "twitter": ["status", "photo", "video", "link", "gif", "poll"],
    "linkedin": ["status", "photo", "video", "link", "document", "poll", "gif"],
    "pinterest": ["photo", "video", "carousel"],
    "google": ["status", "photo", "event", "offer"],
    "youtube": ["video", "short"],
    "tiktok": ["video", "photo", "carousel"],
    "wordpress": ["article"],
    "telegram": ["status", "photo", "video", "link", "gif"],
    "mastodon": ["status", "photo", "video", "link", "gif", "poll"],
    "threads": ["status", "photo", "video", "link"],
    "bluesky": ["status", "photo", "video", "link"],
}
