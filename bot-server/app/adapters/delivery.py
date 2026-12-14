"""Outbound relay delivery only. The simulator never constructs this transport."""
import httpx

from ..config import Settings


class PrivateDelivery:
    def __init__(self, settings: Settings):
        self.settings = settings

    async def __call__(self, platform: str, address: str, text: str) -> bool:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                if platform == "line" and self.settings.line_channel_access_token.strip():
                    res = await client.post(
                        "https://api.line.me/v2/bot/message/push",
                        headers={"Authorization": f"Bearer {self.settings.line_channel_access_token.strip()}"},
                        json={"to": address, "messages": [{"type": "text", "text": text}]},
                    )
                    return res.is_success
                if platform == "slack" and self.settings.slack_bot_token.strip():
                    headers = {"Authorization": f"Bearer {self.settings.slack_bot_token.strip()}"}
                    dm = await client.post("https://slack.com/api/conversations.open",
                                           headers=headers, json={"users": address})
                    if not dm.is_success or not dm.json().get("ok"):
                        return False
                    channel = dm.json()["channel"]["id"]
                    if not channel.startswith("D"):
                        return False
                    res = await client.post(
                        "https://slack.com/api/chat.postMessage", headers=headers,
                        json={"channel": channel, "text": text, "mrkdwn": False,
                              "unfurl_links": False, "unfurl_media": False, "parse": "none"},
                    )
                    return res.is_success and res.json().get("ok") is True
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            return False
        return False
