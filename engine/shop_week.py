"""Seven organic HSW365 posts for the business Instagram account only."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

# Product, headline, second line, narration, action, highlighted feature.
POSTS = [
    ("calltwin", "Furnace repair.", "Phone ringing?", "CallTwin can take the next caller’s details while you finish the job.", "See Managed pricing", "Call intake"),
    ("calltwin", "A pipe bursts.", "Who gets the call?", "Collect the address and issue, then route urgent requests to your team.", "See Managed pricing", "Urgent routing"),
    ("klipit", "Two hours live.", "Which 20 seconds?", "Use Klipit to turn a stream highlight into a clip for your audience.", "Explore Klipit", "Stream clips"),
    ("calltwin", "What does", "$500 cover?", "That covers setup. Ongoing management, changes and support cost 199 dollars per month.", "Review both fees", "Managed support"),
    ("studio", "Record a take.", "Hear the mix.", "Record your vocal in Studio365, then compare the raw take with your mix.", "Explore Studio365", "Browser studio"),
    ("survivor", "The journey", "continues.", "Some days the win is getting up and trying again. Wear the story with the Survivor Collection.", "Shop the collection", "Survivor Collection"),
    ("calltwin", "What’s one", "extra job worth?", "Compare your profit per extra job with the setup and monthly cost of CallTwin Managed.", "See Managed pricing", "Job economics"),
]
PATHS = {
    "calltwin": "products/calltwin-managed-business",
    "studio": "products/studio365-record-tune-mix-and-master-in-your-browser",
    "klipit": "products/klipit-streamer-clipping-subscription",
    "survivor": "collections/survivor-collection",
}


def scheduled_post(state, now=None):
    now = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("America/New_York"))
    day = (now.date() - datetime(2026, 12, 18).date()).days
    if not 0 <= day < len(POSTS):
        return None
    marker = f"shop_week1_day{day + 1}"
    if any(row.get("cap") == marker and row.get("posted") for row in state.get("log", [])):
        return None
    product, first, second, voice, action, feature = POSTS[day]
    url = "https://hsw365.net/" + PATHS[product]
    target = url + f"?utm_source=instagram&utm_medium=organic_social&utm_campaign=hsw365_week1&utm_content=day{day + 1}"
    price = "$500 setup plus $199/month billed separately." if product == "calltwin" else ""
    name = {"studio": "Studio365", "survivor": "HSW365", "calltwin": "CallTwin Managed", "klipit": "Klipit"}[product]
    spec = dict(name=name, accent=["#64edd0", "#3b82f6"], layout="phone", url=url, signup=target,
                h1=first, h2=second, sub=price or voice, stat="HSW365", statLabel=feature,
                features=[[feature, name], [action, "Scan the QR code"], ["HSW365.net", "The journey continues"]],
                cta=action, vo=[first + " " + second, voice, "Scan the code to learn more at H S W 365 dot net."])
    caption = "\n\n".join(filter(None, [first + " " + second, voice, price, action + " → " + target, "#HSW365 #" + product]))
    return marker, spec, caption
