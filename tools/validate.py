"""Check ads.json and show which ads every game will be allowed to show.

Run before every push:  python tools/validate.py
Exit code 0 = OK, 1 = errors (do not push).
The selection rule here MUST match the one in the games (see docs/INTEGRATION.md, "Selection rule").
"""
import datetime
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AUDIENCES = {"kids", "teen"}
ORIENTATIONS = {"portrait", "landscape"}
MAX_IMAGE_BYTES = 400_000
PORTRAIT_SIZE = (1080, 1920)
CROSS_PROMO_SIZE = (1080, 860)
MAX_PLAYABLE_BYTES = 2_000_000
MAX_VIDEO_BYTES = 3_000_000  # HouseAdsService.MaxVideoBytes

errors, warnings = [], []


def err(msg):
    errors.append(msg)


def check_image(ad_id, field, rel, want_size=None, exact=False):
    if not rel:
        err(f"{ad_id}: '{field}' is empty")
        return
    path = os.path.join(ROOT, rel)
    if not os.path.isfile(path):
        err(f"{ad_id}: file not found: {rel}")
        return
    size = os.path.getsize(path)
    if size > MAX_IMAGE_BYTES:
        warnings.append(f"{ad_id}: {rel} is {size // 1024} KB (> {MAX_IMAGE_BYTES // 1024} KB, slow on mobile data)")
    try:
        from PIL import Image
        w, h = Image.open(path).size
        if want_size and (w, h) != want_size:
            msg = f"{ad_id}: {rel} is {w}x{h}, {'must be' if exact else 'recommended'} {want_size[0]}x{want_size[1]}"
            (err if exact else warnings.append)(msg)
    except ImportError:
        pass


def check_cross_promo(ad_id, rel):
    """Art of the cross-promo window: JPG 1080x860; without it the window cuts a strip out of 'banner_portrait'."""
    check_image(ad_id, "cross_promo", rel, CROSS_PROMO_SIZE, exact=True)
    path = os.path.join(ROOT, rel or "")
    if not rel or not os.path.isfile(path):
        return
    with open(path, "rb") as f:
        if not rel.endswith(".jpg") or f.read(3) != b"\xff\xd8\xff":
            err(f"{ad_id}: {rel} must be a JPG")


def check_logo(ad_id, rel):
    """Logo of the splash before a portrait ad: PNG with a transparent background."""
    check_image(ad_id, "logo", rel)
    path = os.path.join(ROOT, rel or "")
    if not rel or not os.path.isfile(path):
        return
    with open(path, "rb") as f:
        if not rel.endswith(".png") or f.read(8) != b"\x89PNG\r\n\x1a\n":
            err(f"{ad_id}: {rel} must be a PNG")


def check_playable(ad_id, rel):
    """One HTML page without outside files: the game opens it with the network closed."""
    if not rel:
        err(f"{ad_id}: 'playable' is empty, remove the field")
        return
    path = os.path.join(ROOT, rel)
    if not os.path.isfile(path):
        err(f"{ad_id}: file not found: {rel}")
        return
    size = os.path.getsize(path)
    if not rel.endswith(".html"):
        err(f"{ad_id}: {rel} must be .html")
    if size > MAX_PLAYABLE_BYTES:
        err(f"{ad_id}: {rel} is {size // 1024} KB, must be at most {MAX_PLAYABLE_BYTES // 1000} KB")
    with open(path, encoding="utf-8") as f:
        html = f.read()
    outside = re.findall(r"""<(?:script|img|audio|video|source|iframe)\b[^>]*\bsrc\s*=\s*["']?(?!data:|blob:)[^"'\s>]+"""
                         r"""|<link\b[^>]*\bhref\s*=\s*["']?(?!data:)[^"'\s>]+""", html, re.I)
    for tag in outside:
        err(f"{ad_id}: {rel} loads an outside file: {tag[:80]}")


def check_texts(ad_id, texts):
    """Optional translations of 'text' by language, for the "try another game" window: {"pl": "..."}."""
    if not isinstance(texts, dict):
        err(f"{ad_id}: 'texts' must be an object like {{\"pl\": \"...\"}}")
        return
    for lang, text in texts.items():
        if not re.fullmatch("[a-z]{2}", lang):
            err(f"{ad_id}: texts: '{lang}' must be a two-letter language code")
        if not isinstance(text, str) or not text.strip():
            err(f"{ad_id}: texts.{lang} is empty")


def text_for(ad, language):
    """Text in the game's language (same as HouseAdsSelector.TextFor)."""
    code = re.split("[-_]", language or "")[0].strip().lower()
    return (ad.get("texts") or {}).get(code, "").strip() and ad["texts"][code] or ad.get("text", "")


def check_video(ad_id, rel):
    """Vertical MP4 (H.264): the game shows it only when it is already on the phone."""
    path = os.path.join(ROOT, rel or "")
    if not rel or not os.path.isfile(path):
        err(f"{ad_id}: 'video' file not found: {rel}")
        return
    size = os.path.getsize(path)
    if not rel.endswith(".mp4"):
        err(f"{ad_id}: {rel} must be .mp4")
    if size > MAX_VIDEO_BYTES:
        err(f"{ad_id}: {rel} is {size // 1024} KB, must be at most {MAX_VIDEO_BYTES // 1000} KB")
    with open(path, "rb") as f:
        data = f.read()
    if b"avc1" not in data:
        err(f"{ad_id}: {rel} is not H.264")
    if b"mp4a" not in data:
        warnings.append(f"{ad_id}: {rel} has no AAC sound")


def parse_date(ad_id, field, value):
    if not value:
        return None
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        err(f"{ad_id}: '{field}' must be YYYY-MM-DD or empty, got '{value}'")
        return None


def image_for(ad, orientation):
    """Picture a game of this orientation shows (same as HouseAdsSelector.ImageFor): portrait game - banner_portrait or banner,
    landscape game - banner only. None - the ad has no picture for this game."""
    if orientation == "portrait" and ad.get("banner_portrait"):
        return ad["banner_portrait"]
    return ad.get("banner") or None


def allowed(ad, project_pkg, project, today):
    """Selection rule (same as in the games)."""
    if not ad.get("active", False):
        return False
    if not image_for(ad, project.get("orientation", "landscape")):
        return False
    if ad["game"] == project_pkg:
        return False
    if project["audience"] not in ad.get("audiences", []):
        return False
    if ad.get("only_projects") and project_pkg not in ad["only_projects"]:
        return False
    if project_pkg in ad.get("exclude_projects", []):
        return False
    start, end = ad.get("_start"), ad.get("_end")
    if start and today < start:
        return False
    if end and today > end:
        return False
    return ad.get("weight", 1) > 0


def main():
    with open(os.path.join(ROOT, "ads.json"), encoding="utf-8") as f:
        data = json.load(f)

    if data.get("format") != 1:
        err("format must be 1")
    settings = data.get("settings", {})
    for k in ("interstitial_close_after_sec", "rewarded_close_after_sec"):
        v = settings.get(k)
        if not isinstance(v, int) or isinstance(v, bool) or v < 0:
            err(f"settings.{k} must be an integer >= 0")
        elif v > 5:
            warnings.append(f"settings.{k} is {v}: kids games will still use 5 s")
    projects = data.get("projects", {})
    for pkg, p in projects.items():
        if p.get("audience") not in AUDIENCES:
            err(f"project {pkg}: audience must be one of {sorted(AUDIENCES)}")
        if p.get("orientation", "landscape") not in ORIENTATIONS:
            err(f"project {pkg}: orientation must be one of {sorted(ORIENTATIONS)}")

    ids = set()
    for ad in data.get("ads", []):
        ad_id = ad.get("id", "?")
        if ad_id in ids:
            err(f"duplicate id: {ad_id}")
        ids.add(ad_id)
        window_only = bool(ad.get("cross_promo")) and not ad.get("banner") and not ad.get("banner_portrait")
        for k in ("game", "title", "audiences") + (() if window_only else ("icon",)):
            if not ad.get(k):
                err(f"{ad_id}: missing '{k}'")
        if window_only:
            if not ad.get("text"):
                err(f"{ad_id}: missing 'text'")
        elif not ad.get("banner") and not ad.get("banner_portrait"):
            err(f"{ad_id}: needs 'banner' (1024x500) and/or 'banner_portrait' (1080x1920)")
        bad = set(ad.get("audiences", [])) - AUDIENCES
        if bad:
            err(f"{ad_id}: unknown audiences {sorted(bad)}")
        for k in ("only_projects", "exclude_projects"):
            for pkg in ad.get(k, []):
                if pkg not in projects:
                    err(f"{ad_id}: {k} has unknown project {pkg}")
        bad = set(ad.get("placements", [])) - {"interstitial", "rewarded", "banner"}
        if bad:
            err(f"{ad_id}: unknown placements {sorted(bad)}")
        if not isinstance(ad.get("weight", 1), int) or ad.get("weight", 1) < 0:
            err(f"{ad_id}: weight must be an integer >= 0")
        ad["_start"] = parse_date(ad_id, "start", ad.get("start", ""))
        ad["_end"] = parse_date(ad_id, "end", ad.get("end", ""))
        if ad.get("banner"):
            check_image(ad_id, "banner", ad.get("banner"), (1024, 500))
        if "banner_portrait" in ad:
            check_image(ad_id, "banner_portrait", ad.get("banner_portrait"), PORTRAIT_SIZE, exact=True)
        if not window_only or ad.get("icon"):
            check_image(ad_id, "icon", ad.get("icon"), (512, 512))
        if "logo" in ad:
            check_logo(ad_id, ad.get("logo"))
        for color in ad["logo_bg"].split(",") if "logo_bg" in ad else ():
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", color.strip()):
                err(f"{ad_id}: 'logo_bg' must be #RRGGBB or several of them with commas")
        if "texts" in ad:
            check_texts(ad_id, ad["texts"])
        if "cross_promo" in ad:
            check_cross_promo(ad_id, ad.get("cross_promo"))
            if "teen" not in ad.get("audiences", []):
                warnings.append(f"{ad_id}: 'cross_promo' works only in teen games")
        if "playable" in ad:
            check_playable(ad_id, ad.get("playable"))
            if "teen" not in ad.get("audiences", []):
                warnings.append(f"{ad_id}: 'playable' works only in teen games")
        if "video" in ad:
            check_video(ad_id, ad.get("video"))
            if "playable" in ad:
                err(f"{ad_id}: use 'video' or 'playable', not both")
            if "teen" not in ad.get("audiences", []):
                warnings.append(f"{ad_id}: 'video' works only in teen games")

    today = datetime.date.today()
    print(f"Which ads each game can show today ({today}):")
    for pkg, p in projects.items():
        names = [a["id"] for a in data.get("ads", []) if allowed(a, pkg, p, today)]
        short = pkg.replace("com.dino.logic.games.", "")
        state = "" if p.get("house_ads", True) else "  (house ads OFF)"
        orientation = p.get("orientation", "landscape")
        print(f"  {short:17} [{p['audience']}, {orientation}] -> {', '.join(names) or 'NOTHING'}{state}")

    for w in warnings:
        print("WARNING:", w)
    for e in errors:
        print("ERROR:", e)
    print("OK" if not errors else f"{len(errors)} error(s) - fix before pushing")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
