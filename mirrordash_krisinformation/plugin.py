from datetime import date, datetime, timedelta

URL = "https://api.krisinformation.se/v3/news"


def when(published: str, today: date, translate) -> str:
    """Today's messages show their time, older ones how many days ago (calendar days, in the mirror's time zone)."""
    try:
        moment = datetime.fromisoformat(published).astimezone()
    except ValueError:
        return ""
    days = (today - moment.date()).days
    if days <= 0:
        return moment.strftime("%H:%M")
    if days == 1:
        return translate("yesterday", "Yesterday")
    return translate("days_ago", "{n} days ago").format(n=days)


def current(items, days: int, now: datetime) -> list:
    """The items updated (else published) within the last days; 0 keeps them all. The API has no field for an
    event that is over, so age is the only sign. A pinned one, or one without a readable time, always stays."""
    items = items if isinstance(items, list) else []
    if days <= 0:
        return items

    def stays(item):
        try:
            changed = datetime.fromisoformat(item.get("updated") or item.get("published") or "").astimezone()
        except ValueError:
            return True
        return item.get("isPinned") is True or now - changed < timedelta(days=days)
    return [item for item in items if stays(item)]


def parse(items, max_items: int, today: date, translate) -> list[dict]:
    """The API's news items -> what the template shows (the API names its fields in camelCase).
    The API answers only the messages Krisinformation still counts as current (it ignores its days parameter);
    current() drops the old ones first, if the owner wants that."""
    alerts = []
    for item in (items if isinstance(items, list) else [])[:max_items]:
        time = when(item.get("published", ""), today, translate)
        alerts.append({
            "id": item.get("identifier"),
            "headline": item.get("headline", ""),
            "preamble": item.get("preamble", ""),
            "time": time,
            "web_url": item.get("web", ""),
        })
    return alerts


class KrisinformationModule:
    # Keeps pytest from collecting this class as a test
    __test__ = False

    def __init__(self, config):
        # The mirror adds self.render_template, self.translate and self.fetch_json after __init__.
        self.config = config
        self.name = "mirrordash_krisinformation"
        self.interval = config.get("interval", 300)
        global_cfg = config.get("globals", {})
        self.language = config.get("language", global_cfg.get("language", "sv"))
        self.county = config.get("county", "")
        self.max_items = config.get("max_items", 3)
        self.show_preamble = config.get("show_preamble", True)
        align = config.get("align", "left")
        self.align = align if align in ("left", "center", "right") else "left"
        self.hide_when_empty = config.get("hide_when_empty", False)
        self.hide_after_days = config.get("hide_after_days", 0)

    async def render(self) -> str:
        params = {"format": "json", "language": self.language}
        if self.county:
            params["counties"] = self.county
        # On a failure, data is the last good answer (also after a restart); one younger than interval is reused
        data, error = await self.fetch_json(URL, params=params)
        data = data if data is None else current(data, self.hide_after_days, datetime.now().astimezone())
        alerts = parse(data, self.max_items, date.today(), self.translate)
        # Nothing to show and nothing wrong: render nothing, and the card takes no space (a failed fetch still shows)
        if self.hide_when_empty and data is not None and not alerts:
            return ""
        return self.render_template(
            "widget.html",
            alerts=alerts,
            show_preamble=self.show_preamble,
            align=self.align,
            error=self.translate("error_fetching", "Error loading crisis alerts") if data is None else None,
        )
