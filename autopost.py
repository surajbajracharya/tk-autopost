"""Watch each site's RSS feed, render new posts onto a template, post to Facebook, comment the link."""
import csv
import datetime
import html
import io
import json
import math
import os
import random
import re
import sys
import time
import urllib.parse
import unicodedata
import xml.etree.ElementTree as ET

import requests
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps, features

ATOM = "{http://www.w3.org/2005/Atom}"
USER_AGENT = "Mozilla/5.0 (compatible; tk-autopost/1.0)"


# ---------- feed ----------

def _text(el, tag):
    found = el.find(tag)
    return (found.text or "").strip() if found is not None else ""


def make_excerpt(raw, limit=300):
    text = re.sub(r"<p>\s*The post.*?</p>", "", raw or "", flags=re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    text = " ".join(html.unescape(text).split())
    if len(text) <= limit:
        return text
    cut = text[:limit - 1].rsplit(" ", 1)[0].rstrip(" ,.;:-")
    return cut + "…"


def parse_feed(xml_text):
    root = ET.fromstring(xml_text)
    items = []
    for item in root.iter("item"):
        link = _text(item, "link")
        items.append({
            "id": _text(item, "guid") or link,
            "title": html.unescape(_text(item, "title")),
            "link": link,
            "excerpt": make_excerpt(_text(item, "description")),
            "tags": [html.unescape(c.text.strip()) for c in item.findall("category") if c.text and c.text.strip()],
        })
    for entry in root.iter(f"{ATOM}entry"):
        link = ""
        for l in entry.findall(f"{ATOM}link"):
            if l.get("rel", "alternate") == "alternate":
                link = l.get("href", "")
                break
        items.append({
            "id": _text(entry, f"{ATOM}id") or link,
            "title": html.unescape(_text(entry, f"{ATOM}title")),
            "link": link,
            "excerpt": make_excerpt(_text(entry, f"{ATOM}summary")),
            "tags": [c.get("term") for c in entry.findall(f"{ATOM}category") if c.get("term")],
        })
    return items


class _WordSplit:
    # re's \w drops Devanagari vowel signs (category M), which would shred Nepali tags.
    def split(self, text):
        out, cur = [], ""
        for ch in text:
            if unicodedata.category(ch)[0] in "LMN":
                cur += ch
            else:
                out.append(cur)
                cur = ""
        out.append(cur)
        return out


_WORD_SPLIT = _WordSplit()


def make_hashtags(tags, count, fixed, skip=()):
    used = {f.lstrip("#").lower() for f in fixed}
    skip = {t.strip().lower() for t in skip}
    out = []
    for tag in tags:
        if tag.strip().lower() in skip:
            continue
        if len(out) >= count:
            break
        words = [w for w in _WORD_SPLIT.split(tag) if w]
        word = "".join(w[0].upper() + w[1:] for w in words)
        if word and word.lower() not in used:
            used.add(word.lower())
            out.append("#" + word)
    return " ".join(out + list(fixed))


# ---------- featured image ----------

_META = re.compile(r"<meta\b[^>]*>", re.I)
_ATTR = re.compile(r"""([a-zA-Z:-]+)\s*=\s*(["'])(.*?)\2""", re.S)


def find_og_image(page_html):
    found = {}
    for tag in _META.findall(page_html):
        attrs = {k.lower(): v for k, _, v in _ATTR.findall(tag)}
        key = (attrs.get("property") or attrs.get("name") or "").lower()
        if key in ("og:image", "twitter:image") and attrs.get("content"):
            found.setdefault(key, html.unescape(attrs["content"]))
    return found.get("og:image") or found.get("twitter:image")


# ---------- image ----------

def _wrap(text, font, width):
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if font.getlength(trial) <= width or not line:
            line = trial
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


class MixedFont:
    """Main font plus an optional fallback for characters the main font lacks (e.g. English in a Devanagari font)."""

    def __init__(self, path, latin_path, size):
        self.size = size
        self.main = ImageFont.truetype(path, size)
        self.latin = ImageFont.truetype(latin_path, size) if latin_path else None
        self._missing = bytes(self.main.getmask(chr(0xE000)))
        self._covered = {}

    def _in_main(self, ch):
        if "ऀ" <= ch <= "ॿ":
            return True
        if ch not in self._covered:
            self._covered[ch] = bytes(self.main.getmask(ch)) != self._missing
        return self._covered[ch]

    def runs(self, text):
        out = []
        for ch in text:
            if self.latin is None:
                font = self.main
            elif (ch.isspace() or ch in "‌‍") and out:
                font = out[-1][0]
            else:
                font = self.main if self._in_main(ch) else self.latin
            if out and out[-1][0] is font:
                out[-1][1] += ch
            else:
                out.append([font, ch])
        return [(f, t) for f, t in out]

    def getlength(self, text):
        return sum(f.getlength(t) for f, t in self.runs(text))

    def draw(self, draw, x, y, text, fill):
        baseline = y + self.main.getmetrics()[0]
        top = bottom = None
        for f, t in self.runs(text):
            draw.text((x, baseline), t, font=f, fill=fill, anchor="ls")
            _, t0, _, b0 = draw.textbbox((x, baseline), t, font=f, anchor="ls")
            top = t0 if top is None else min(top, t0)
            bottom = b0 if bottom is None else max(bottom, b0)
            x += f.getlength(t)
        return top, bottom


def fit_title(text, font_path, box_w, box_h, size_max, size_min, spacing, latin_path=None):
    for size in range(size_max, size_min - 1, -2):
        font = MixedFont(font_path, latin_path, size)
        lines = _wrap(text, font, box_w)
        if len(lines) * size * spacing <= box_h:
            return font, lines

    font = MixedFont(font_path, latin_path, size_min)
    max_lines = max(1, int(box_h // (size_min * spacing)))
    lines = _wrap(text, font, box_w)[:max_lines]
    last = lines[-1]
    while last and font.getlength(last + "...") > box_w:
        last = last.rsplit(" ", 1)[0] if " " in last else last[:-1]
    lines[-1] = last.rstrip(" ,.;:-") + "..."
    return font, lines


def _alias_regex(alias, case_sensitive):
    flags = 0 if case_sensitive else re.I
    esc = re.escape(alias)
    if alias.isascii():
        return re.compile(rf"(?<![A-Za-z0-9]){esc}(?![A-Za-z0-9])", flags)
    # Nepali words take suffixes (एप्पलले), so only the start of the word is checked
    return re.compile(rf"(?<![ऀ-ॿA-Za-z0-9]){esc}")


def match_brand(title, brands):
    best, best_key = None, None
    for brand in brands:
        for alias in brand["aliases"]:
            m = _alias_regex(alias, brand.get("case_sensitive", False)).search(title)
            if m and (best_key is None or (m.start(), -len(alias)) < best_key):
                best, best_key = brand, (m.start(), -len(alias))
    return best


def _paste_logo(canvas, brand, cfg):
    if not os.path.exists(brand["logo"]):
        return
    logo = Image.open(brand["logo"]).convert("RGBA")
    on_white = Image.new("RGBA", logo.size, (255, 255, 255, 255))
    on_white.alpha_composite(logo)
    ink = ImageChops.difference(on_white.convert("RGB"), Image.new("RGB", logo.size, (255, 255, 255)))
    bbox = ink.convert("L").point(lambda v: 255 if v > 12 else 0).getbbox()
    if bbox:
        logo = logo.crop(bbox)
    pad = cfg.get("logo_pad", 14)
    circle = cfg.get("logo_circle")
    if circle:
        scale = (circle - 2 * pad) / math.hypot(*logo.size)
        logo = logo.resize((max(1, round(logo.width * scale)), max(1, round(logo.height * scale))), Image.LANCZOS)
        bw = bh = circle
    else:
        logo.thumbnail(tuple(cfg.get("logo_box", [130, 130])), Image.LANCZOS)
        bw, bh = logo.width + 2 * pad, logo.height + 2 * pad
    right, bottom = cfg["logo_corner"]
    left, top = right - bw, bottom - bh
    if cfg.get("logo_badge", True):
        draw = ImageDraw.Draw(canvas)
        if circle:
            draw.ellipse([left, top, right, bottom], fill=(255, 255, 255, 255))
        else:
            draw.rounded_rectangle([left, top, right, bottom], radius=16, fill=(255, 255, 255, 255))
    canvas.alpha_composite(logo, (left + (bw - logo.width) // 2, top + (bh - logo.height) // 2))


def _banner_photo(src, size, scale):
    """Draw a site default banner smaller, centered, edges feathered into its own background colour."""
    pw, ph = size
    ring = Image.radial_gradient("L").resize((pw, ph)).point(lambda v: round(253 - v * 21 / 255))
    out = Image.merge("RGBA", (ring, ring, ring, Image.new("L", (pw, ph), 255)))
    tw = round(pw * scale)
    th = round(src.height * tw / src.width)
    small = src.resize((tw, th), Image.LANCZOS)
    feather = 24
    mask = Image.new("L", (tw, th), 0)
    ImageDraw.Draw(mask).rectangle([feather, feather, tw - feather, th - feather], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(feather / 2))
    out.paste(small, ((pw - tw) // 2, (ph - th) // 2), mask)
    return out


def render_post(cfg, title, photo_bytes, contain=False):
    if re.search("[ऀ-ॿ]", title) and not features.check("raqm"):
        raise RuntimeError("Devanagari title needs Pillow with libraqm, otherwise letters render broken")
    w, h = cfg["canvas"]
    canvas = Image.new("RGBA", (w, h), (255, 255, 255, 255))
    template = Image.open(cfg["template"]).convert("RGBA").resize((w, h))

    px, py, pw, ph = cfg["photo_box"]
    src = Image.open(io.BytesIO(photo_bytes)).convert("RGBA")
    if contain:
        photo = _banner_photo(src, (pw, ph), cfg.get("default_image_scale", 0.6))
    else:
        photo = ImageOps.fit(src, (pw, ph), Image.LANCZOS)

    if cfg.get("template_on_top", True):
        canvas.paste(photo, (px, py))
        canvas.alpha_composite(template)
    else:
        canvas.alpha_composite(template)
        canvas.paste(photo, (px, py))

    brand = match_brand(title, cfg.get("brands", []))
    if brand:
        _paste_logo(canvas, brand, cfg)

    tx, ty, tw, th = cfg["title_box"]
    spacing = cfg.get("line_spacing", 1.2)
    font, lines = fit_title(title, cfg["font"], tw, th,
                            cfg["font_size_max"], cfg["font_size_min"], spacing, cfg.get("font_latin"))
    draw = ImageDraw.Draw(canvas)
    line_h = font.size * spacing
    y = ty + (th - line_h * len(lines)) / 2
    align = cfg.get("title_align", "center")
    top, bottom = None, None
    for line in lines:
        lw = font.getlength(line)
        x = tx if align == "left" else tx + tw - lw if align == "right" else tx + (tw - lw) / 2
        t, b = font.draw(draw, x, y, line, cfg.get("title_color", "#FFFFFF"))
        top = t if top is None else min(top, t)
        bottom = b if bottom is None else max(bottom, b)
        y += line_h
    bar = cfg.get("accent_bar")
    if bar:
        draw.rectangle([bar["x"], top, bar["x"] + bar["width"] - 1, bottom], fill=bar["color"])

    out = io.BytesIO()
    canvas.convert("RGB").save(out, "JPEG", quality=92)
    return out.getvalue()


# ---------- facebook ----------

class Facebook:
    def __init__(self, page_id, token, session=None, version="v27.0"):
        self.page_id = page_id
        self.token = token
        self.session = session or requests.Session()
        self.base = f"https://graph.facebook.com/{version}"

    def _post(self, path, data, files=None):
        resp = self.session.post(f"{self.base}/{path}", data={**data, "access_token": self.token},
                                 files=files, timeout=60)
        if resp.status_code >= 400:
            raise RuntimeError(f"Facebook error on {path}: {resp.text}")
        return resp.json()

    def _get(self, path, params):
        resp = self.session.get(f"{self.base}/{path}", params={**params, "access_token": self.token},
                                timeout=60)
        if resp.status_code >= 400:
            raise RuntimeError(f"Facebook error on {path}: {resp.text}")
        return resp.json()

    def post_photo(self, image_bytes, caption):
        res = self._post(f"{self.page_id}/photos", {"caption": caption},
                         files={"source": ("post.jpg", image_bytes, "image/jpeg")})
        return res.get("post_id") or res["id"], res["id"]

    def comment(self, post_id, message):
        return self._post(f"{post_id}/comments", {"message": message})

    def photo_url(self, photo_id):
        images = self._get(photo_id, {"fields": "images"})["images"]
        return max(images, key=lambda i: i.get("width", 0))["source"]

    def post_instagram(self, photo_id, caption, wait=time.sleep):
        ig = self._get(self.page_id, {"fields": "instagram_business_account"}).get("instagram_business_account")
        if not ig:
            raise RuntimeError("No Instagram business account is linked to this Facebook Page")
        image_url = self.photo_url(photo_id)

        container = self._post(f"{ig['id']}/media", {"image_url": image_url, "caption": caption})["id"]
        for _ in range(20):
            status = self._get(container, {"fields": "status_code"}).get("status_code")
            if status == "FINISHED":
                break
            if status in ("ERROR", "EXPIRED"):
                raise RuntimeError(f"Instagram media container {status}")
            wait(3)
        else:
            raise RuntimeError("Instagram media container not ready after 60s")
        return self._post(f"{ig['id']}/media_publish", {"creation_id": container})["id"]


# ---------- linkedin ----------

_LI_RESERVED = re.compile(r"([\|{}@\[\]()<>#*_~])")


class LinkedIn:
    def __init__(self, org_id, token, session=None, version="202511"):
        self.author = f"urn:li:organization:{org_id}"
        self.session = session or requests.Session()
        self.base = "https://api.linkedin.com/rest"
        self.headers = {"Authorization": f"Bearer {token}", "LinkedIn-Version": version,
                        "X-Restli-Protocol-Version": "2.0.0"}

    @staticmethod
    def _check(resp, what):
        if resp.status_code >= 400:
            raise RuntimeError(f"LinkedIn error on {what}: {resp.text}")
        return resp

    def _versions(self):
        now = _utcnow()
        months = [f"{(now.year * 12 + now.month - 1 - i) // 12}{(now.month - 1 - i) % 12 + 1:02d}" for i in range(13)]
        return [self.headers["LinkedIn-Version"]] + months

    def _post(self, url, body, what):
        for version in self._versions():
            self.headers["LinkedIn-Version"] = version
            resp = self.session.post(url, json=body, headers=self.headers, timeout=60)
            if resp.status_code != 426:
                return self._check(resp, what)
        raise RuntimeError(f"LinkedIn error on {what}: {resp.text}")

    def upload_image(self, image_bytes):
        init = self._post(f"{self.base}/images?action=initializeUpload",
                          {"initializeUploadRequest": {"owner": self.author}}, "image upload init").json()["value"]
        self._check(self.session.put(init["uploadUrl"], data=image_bytes,
                                     headers={"Authorization": self.headers["Authorization"]}, timeout=120),
                    "image upload")
        return init["image"]

    def publish(self, image_bytes, text, state="PUBLISHED"):
        image = self.upload_image(image_bytes)
        body = {"author": self.author, "commentary": _LI_RESERVED.sub(lambda m: "\\" + m.group(1), text),
                "visibility": "PUBLIC",
                "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [],
                                 "thirdPartyDistributionChannels": []},
                "content": {"media": {"id": image}}, "lifecycleState": state,
                "isReshareDisabledByAuthor": False}
        return self._post(f"{self.base}/posts", body, "post").headers["x-restli-id"]

    def comment(self, post_urn, message):
        url = f"{self.base}/socialActions/{urllib.parse.quote(post_urn, safe='')}/comments"
        body = {"actor": self.author, "object": post_urn, "message": {"text": message}}
        self._post(url, body, "comment")


# ---------- state / run ----------

def _load_state(path):
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return set(json.load(f))


def _save_state(path, ids):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(sorted(ids), f, indent=1)


LOG_HEADER = ["Date", "Time (Nepal)", "Title", "Article URL", "Facebook Post", "Instagram"]
NEPAL = datetime.timezone(datetime.timedelta(hours=5, minutes=45))


def _utcnow():
    return datetime.datetime.now(datetime.timezone.utc)


def _log_post(path, item, post_id, ig_status):
    new_file = not os.path.exists(path) or os.path.getsize(path) == 0
    now = _utcnow().astimezone(NEPAL)
    with open(path, "a", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(LOG_HEADER)
        w.writerow([now.strftime("%Y-%m-%d"), now.strftime("%H:%M"), item["title"], item["link"],
                    f"https://www.facebook.com/{post_id}", ig_status])


def _load_retry(path):
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _save_retry(path, jobs):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(jobs, f, indent=1, ensure_ascii=False)


def _finish(fb, cfg, job, errors, li=None, http_get=None):
    """Do the comment and Instagram steps still missing for one posted article."""
    if not job["comment_done"]:
        try:
            fb.comment(job["post_id"], job["comment"])
            job["comment_done"] = True
        except Exception as e:
            errors.append(f"comment on {job['title']}: {e}")
    if cfg.get("instagram") and not job["ig_done"] and not job.get("ig_skipped"):
        try:
            fb.post_instagram(job["photo_id"], job.get("ig_caption", job["caption"]))
            job["ig_done"] = True
            print(f"  Instagram: posted {job['title']}")
        except Exception as e:
            errors.append(f"Instagram for {job['title']}: {e}")
    if li and not job.get("li_skipped") and not job.get("li_done"):
        try:
            if not job.get("li_urn"):
                job["li_urn"] = li.publish(http_get(fb.photo_url(job["photo_id"])), job["li_text"])
                print(f"  LinkedIn: posted {job['title']}")
            li.comment(job["li_urn"], job["li_comment"])
            job["li_done"] = True
        except Exception as e:
            errors.append(f"LinkedIn for {job['title']}: {e}")
    li_ok = not li or job.get("li_skipped") or job.get("li_done")
    return (job["comment_done"] and li_ok
            and (job["ig_done"] or job.get("ig_skipped") or not cfg.get("instagram")))


def run(cfg, http_get, fb, state_path, log_path=None, li=None):
    items = parse_feed(http_get(cfg["feed_url"]).decode("utf-8", "replace"))
    seen = _load_state(state_path)
    if seen is None:
        _save_state(state_path, {i["id"] for i in items})
        print(f"First run: marked {len(items)} existing posts as done, nothing posted.")
        return 0

    retry_path = os.path.join(os.path.dirname(state_path), "retry.json")
    counter_path = os.path.join(os.path.dirname(state_path), "post_counter.json")
    retry = _load_retry(retry_path)
    errors = []
    for key in list(retry):
        if _finish(fb, cfg, retry[key], errors, li, http_get):
            del retry[key]
    _save_retry(retry_path, retry)

    new = [i for i in reversed(items) if i["id"] not in seen][: cfg.get("max_posts_per_run", 3)]
    done = 0
    for item in new:
        try:
            page = http_get(item["link"]).decode("utf-8", "replace")
            img_url = find_og_image(page)
            if not img_url:
                raise RuntimeError(f"No featured image (og:image) found on {item['link']}")
            image = render_post(cfg, item["title"], http_get(img_url),
                                contain=any(k in img_url for k in cfg.get("default_images", [])))
            fields = {**item, "cta": random.choice(cfg["cta_lines"]) if cfg.get("cta_lines") else "",
                      "hashtags": make_hashtags(item.get("tags", []), cfg.get("hashtag_count", 3),
                                                        cfg.get("fixed_hashtags", []),
                                                            cfg.get("skip_tags", []))}
            caption = cfg.get("caption", "{title}").format(**fields)
            ig_caption = cfg.get("instagram_caption", cfg.get("caption", "{title}")).format(**fields)
            post_id, photo_id = fb.post_photo(image, caption)
        except Exception as e:
            errors.append(f"post {item['title']}: {e}")
            continue
        done += 1
        seen.add(item["id"])
        _save_state(state_path, seen)
        print(f"Posted: {item['title']} -> {post_id}")
        job = {"title": item["title"], "post_id": post_id, "photo_id": photo_id, "caption": caption, "ig_caption": ig_caption,
               "comment": cfg.get("comment", "{link}").format(**fields),
               "comment_done": False, "ig_done": False}
        count = _load_retry(counter_path).get("count", 0) + 1
        _save_retry(counter_path, {"count": count})
        job["ig_skipped"] = (count - 1) % cfg.get("instagram_every", 1) != 0
        job["li_skipped"] = (count - 1) % cfg.get("linkedin_every", 1) != cfg.get("linkedin_offset", 0)
        job["li_text"] = cfg.get("linkedin_text", "{title}").format(**fields)
        job["li_comment"] = cfg.get("linkedin_comment", cfg.get("comment", "{link}")).format(**fields)
        if not _finish(fb, cfg, job, errors, li, http_get):
            retry[item["id"]] = job
        _save_retry(retry_path, retry)
        if log_path:
            ig_status = ("Off" if not cfg.get("instagram") else "Skipped" if job.get("ig_skipped")
                         else "Posted" if job["ig_done"] else "Failed")
            _log_post(log_path, item, post_id, ig_status)
    if errors:
        raise RuntimeError("Failed: " + "; ".join(errors))
    return done


def load_config(path):
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    base = os.path.dirname(os.path.abspath(path))
    for key in ("template", "font", "font_latin"):
        if key in cfg and not os.path.isabs(cfg[key]):
            cfg[key] = os.path.normpath(os.path.join(base, cfg[key]))
    if cfg.get("brands_file"):
        with open(os.path.join(base, cfg["brands_file"]), encoding="utf-8") as f:
            cfg["brands"] = json.load(f)
        for brand in cfg["brands"]:
            if not os.path.isabs(brand["logo"]):
                brand["logo"] = os.path.normpath(os.path.join(base, "logos", brand["logo"]))
    return cfg


def run_all(sites_dir, http_get, make_fb, make_li=None):
    failures = []
    for name in sorted(os.listdir(sites_dir)):
        cfg_path = os.path.join(sites_dir, name, "config.json")
        if not os.path.exists(cfg_path):
            continue
        print(f"== {name}")
        try:
            cfg = load_config(cfg_path)
            fb = make_fb(os.environ[cfg["page_id_env"]], os.environ[cfg["token_env"]])
            log = os.path.join(sites_dir, name, cfg["log_file"]) if cfg.get("log_file") else None
            li = make_li(cfg) if make_li and cfg.get("linkedin") else None
            run(cfg, http_get, fb, os.path.join(sites_dir, name, "posted.json"), log_path=log, li=li)
        except Exception as e:
            print(f"FAILED {name}: {e}", file=sys.stderr)
            failures.append(name)
    return failures


def make_linkedin(cfg):
    token = os.environ.get(cfg.get("linkedin_token_env", "LINKEDIN_ACCESS_TOKEN"))
    if not token:
        print("LinkedIn token not set, skipping LinkedIn.")
        return None
    return LinkedIn(cfg["linkedin_org_id"], token)


def linkedin_test(site_dir):
    """Check the LinkedIn token end to end with a draft post that is never published."""
    cfg = load_config(os.path.join(site_dir, "config.json"))
    li = make_linkedin(cfg)
    if not li:
        sys.exit("Set LINKEDIN_ACCESS_TOKEN first.")
    image = render_post(cfg, "LinkedIn connection test", http_get("https://picsum.photos/1600/1000"))
    print("Draft created:", li.publish(image, "LinkedIn connection test", state="DRAFT"))


def http_get(url):
    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=60)
    resp.raise_for_status()
    return resp.content


def preview(site_dir, title, image_url, out_path):
    cfg = load_config(os.path.join(site_dir, "config.json"))
    with open(out_path, "wb") as f:
        f.write(render_post(cfg, title, http_get(image_url)))
    print(f"Saved {out_path}")


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "preview":
        preview(*sys.argv[2:6])
        sys.exit(0)
    if len(sys.argv) >= 3 and sys.argv[1] == "linkedin-test":
        linkedin_test(sys.argv[2])
        sys.exit(0)
    sites = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sites")
    failed = run_all(sites, http_get, lambda pid, tok: Facebook(pid, tok), make_linkedin)
    sys.exit(1 if failed else 0)
