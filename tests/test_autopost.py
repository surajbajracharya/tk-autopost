import datetime
import io
import json
import os
import sys

import pytest
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import autopost  # noqa: E402

FONT = os.environ.get("TEST_FONT", "C:/Windows/Fonts/arialbd.ttf")
if not os.path.exists(FONT):
    FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

RSS = """<?xml version="1.0"?>
<rss version="2.0"><channel><title>Site</title>
<item><title>Newest &amp; best</title><link>https://site.test/newest</link><guid>g3</guid></item>
<item><title>Middle</title><link>https://site.test/middle</link><guid>g2</guid></item>
<item><title>Oldest</title><link>https://site.test/oldest</link></item>
</channel></rss>"""


def png_bytes(size=(400, 300), color=(200, 30, 30, 255)):
    buf = io.BytesIO()
    Image.new("RGBA", size, color).save(buf, "PNG")
    return buf.getvalue()


def make_cfg(tmp_path):
    template = tmp_path / "template.png"
    img = Image.new("RGBA", (1080, 1080), (0, 0, 0, 0))
    for x in range(1080):
        for y in range(800, 1080):
            img.putpixel((x, y), (10, 20, 60, 255))
    img.save(template)
    return {
        "feed_url": "https://site.test/feed",
        "template": str(template),
        "template_on_top": True,
        "canvas": [1080, 1080],
        "photo_box": [0, 0, 1080, 800],
        "title_box": [60, 830, 960, 220],
        "font": FONT,
        "font_size_max": 64,
        "font_size_min": 30,
        "line_spacing": 1.2,
        "title_color": "#FFFFFF",
        "title_align": "center",
        "caption": "{title}",
        "comment": "Read more: {link}",
        "max_posts_per_run": 3,
    }


# ---------- feed ----------

def test_parse_feed_returns_items_newest_first_with_guid_fallback():
    items = autopost.parse_feed(RSS)
    assert [i["title"] for i in items] == ["Newest & best", "Middle", "Oldest"]
    assert items[0]["id"] == "g3"
    assert items[2]["id"] == "https://site.test/oldest"
    assert items[1]["link"] == "https://site.test/middle"


def test_parse_feed_handles_atom():
    atom = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
    <entry><title>A</title><id>tag:a</id><link rel="alternate" href="https://site.test/a"/></entry>
    </feed>"""
    items = autopost.parse_feed(atom)
    assert items == [{"id": "tag:a", "title": "A", "link": "https://site.test/a", "excerpt": "", "tags": []}]


def test_parse_feed_reads_categories_as_tags():
    rss = """<rss><channel><item><title>T</title><link>https://site.test/t</link>
    <category><![CDATA[AI Prototyping]]></category><category><![CDATA[Desktop Apps]]></category>
    </item></channel></rss>"""
    assert autopost.parse_feed(rss)[0]["tags"] == ["AI Prototyping", "Desktop Apps"]


# ---------- hashtags ----------

def test_make_hashtags_first_n_tags_plus_fixed():
    tags = ["AI Prototyping", "Artificial Intelligence (AI)", "no-code", "MVP"]
    assert autopost.make_hashtags(tags, 3, ["#indesignmedia"]) == \
        "#AIPrototyping #ArtificialIntelligenceAI #NoCode #indesignmedia"


def test_make_hashtags_skips_duplicates_and_empty():
    tags = ["AI", "ai", "!!!", "Indesignmedia", "CSS"]
    assert autopost.make_hashtags(tags, 3, ["#indesignmedia"]) == "#AI #CSS #indesignmedia"


def test_make_hashtags_keeps_devanagari_marks_intact():
    tags = ["मोबाइल फोन", "स्मार्ट फोन"]
    assert autopost.make_hashtags(tags, 2, ["#technologykhabar"]) ==         "#मोबाइलफोन #स्मार्टफोन #technologykhabar"


def test_make_hashtags_skips_generic_tags():
    tags = ["ताजा समाचार", "प्रविधि", "Highlight News", "जनरल मोटर्स", "सवारी साधन"]
    skip = ["ताजा समाचार", "प्रविधि", "highlight news"]
    assert autopost.make_hashtags(tags, 2, ["#technologykhabar"], skip) ==         "#जनरलमोटर्स #सवारीसाधन #technologykhabar"


def test_make_hashtags_no_tags():
    assert autopost.make_hashtags([], 3, ["#indesignmedia"]) == "#indesignmedia"


# ---------- featured image ----------

def test_find_og_image_any_attribute_order():
    html1 = '<meta property="og:image" content="https://site.test/a.jpg">'
    html2 = "<meta content='https://site.test/b.jpg' property='og:image' />"
    assert autopost.find_og_image(html1) == "https://site.test/a.jpg"
    assert autopost.find_og_image(html2) == "https://site.test/b.jpg"


def test_find_og_image_unescapes_and_falls_back_to_twitter():
    html = '<meta name="twitter:image" content="https://site.test/c.jpg?a=1&amp;b=2">'
    assert autopost.find_og_image(html) == "https://site.test/c.jpg?a=1&b=2"


def test_find_og_image_none():
    assert autopost.find_og_image("<html></html>") is None


# ---------- title fitting ----------

def test_fit_title_short_uses_max_size_single_line():
    font, lines = autopost.fit_title("Short title", FONT, 960, 220, 64, 30, 1.2)
    assert font.size == 64
    assert lines == ["Short title"]


def test_fit_title_long_shrinks_and_stays_in_box():
    text = "This is a very long headline about something important happening in the city today " * 2
    font, lines = autopost.fit_title(text, FONT, 960, 220, 64, 30, 1.2)
    assert font.size < 64
    for line in lines:
        assert font.getlength(line) <= 960
    assert len(lines) * font.size * 1.2 <= 220 + 1


def test_fit_title_too_long_truncates_with_ellipsis_at_min_size():
    text = "word " * 400
    font, lines = autopost.fit_title(text, FONT, 960, 220, 64, 30, 1.2)
    assert font.size == 30
    assert lines[-1].endswith("...")
    assert len(lines) * font.size * 1.2 <= 220 + 1


# ---------- rendering ----------

def test_render_post_size_and_layers(tmp_path):
    cfg = make_cfg(tmp_path)
    out = autopost.render_post(cfg, "Hello world", png_bytes())
    img = Image.open(io.BytesIO(out))
    assert img.format == "JPEG"
    assert img.size == (1080, 1080)
    r, g, b = img.convert("RGB").getpixel((540, 100))
    assert r > 150 and g < 80  # photo shows through the transparent area
    r, g, b = img.convert("RGB").getpixel((5, 1075))
    assert (r, g, b) == pytest.approx((10, 20, 60), abs=6)  # template on top


def test_accent_bar_spans_the_title_text_height(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg.update({"title_color": "#FFFFFF", "title_align": "left",
                "accent_bar": {"x": 30, "width": 8, "color": "#FF0000"}})
    img = Image.open(io.BytesIO(autopost.render_post(cfg, "Hello world", png_bytes()))).convert("RGB")
    col = [y for y in range(1080) if img.getpixel((33, y))[0] > 200 and img.getpixel((33, y))[1] < 60]
    assert col, "bar not drawn"
    tx, ty, tw, th = cfg["title_box"]
    assert ty <= col[0] and col[-1] <= ty + th
    assert col[-1] - col[0] < th - 40  # one short line, not the whole box


def test_no_accent_bar_by_default(tmp_path):
    cfg = make_cfg(tmp_path)
    img = Image.open(io.BytesIO(autopost.render_post(cfg, "Hello world", png_bytes()))).convert("RGB")
    assert img.getpixel((33, 900)) != (255, 0, 0)


# ---------- facebook ----------

class FakeResp:
    def __init__(self, data, status=200):
        self._data = data
        self.status_code = status
        self.text = json.dumps(data)

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.text)


class FakeSession:
    def __init__(self):
        self.calls = []

    def post(self, url, data=None, files=None, timeout=None):
        self.calls.append({"url": url, "data": data, "files": files})
        if url.endswith("/photos"):
            return FakeResp({"id": "photo1", "post_id": "page_post1"})
        if url.endswith("/media"):
            return FakeResp({"id": "container1"})
        if url.endswith("/media_publish"):
            return FakeResp({"id": "igmedia1"})
        return FakeResp({"id": "comment1"})

    def get(self, url, params=None, timeout=None):
        self.calls.append({"url": url, "params": params})
        if url.endswith("/photo1"):
            return FakeResp({"images": [{"width": 600, "source": "https://cdn.test/small.jpg"},
                                        {"width": 1200, "source": "https://cdn.test/big.jpg"}]})
        if url.endswith("/123"):
            return FakeResp({"instagram_business_account": {"id": "ig9"}, "id": "123"})
        if url.endswith("/container1"):
            self.polls = getattr(self, "polls", 0) + 1
            return FakeResp({"status_code": "IN_PROGRESS" if self.polls < 2 else "FINISHED"})
        return FakeResp({}, 404)


def test_facebook_post_photo_and_comment():
    s = FakeSession()
    fb = autopost.Facebook("123", "TOKEN", session=s, version="v23.0")
    post_id, photo_id = fb.post_photo(b"img", "Caption")
    fb.comment(post_id, "https://site.test/a")
    assert (post_id, photo_id) == ("page_post1", "photo1")
    assert s.calls[0]["url"] == "https://graph.facebook.com/v23.0/123/photos"
    assert s.calls[0]["data"] == {"caption": "Caption", "access_token": "TOKEN"}
    assert s.calls[0]["files"]["source"][1] == b"img"
    assert s.calls[1]["url"] == "https://graph.facebook.com/v23.0/page_post1/comments"
    assert s.calls[1]["data"] == {"message": "https://site.test/a", "access_token": "TOKEN"}


def test_facebook_error_raises():
    class Bad(FakeSession):
        def post(self, url, data=None, files=None, timeout=None):
            return FakeResp({"error": {"message": "bad token"}}, 400)

    fb = autopost.Facebook("123", "TOKEN", session=Bad())
    with pytest.raises(RuntimeError, match="bad token"):
        fb.post_photo(b"img", "c")


def test_instagram_publish_uses_largest_fb_image_and_waits_for_container():
    s = FakeSession()
    waits = []
    fb = autopost.Facebook("123", "TOKEN", session=s, version="v27.0")
    media_id = fb.post_instagram("photo1", "Caption #tag", wait=waits.append)
    assert media_id == "igmedia1"
    create = next(c for c in s.calls if c["url"].endswith("/ig9/media"))
    assert create["data"] == {"image_url": "https://cdn.test/big.jpg", "caption": "Caption #tag",
                              "access_token": "TOKEN"}
    publish = next(c for c in s.calls if c["url"].endswith("/ig9/media_publish"))
    assert publish["data"]["creation_id"] == "container1"
    assert len(waits) == 1


def test_instagram_without_linked_account_raises():
    class NoIG(FakeSession):
        def get(self, url, params=None, timeout=None):
            if url.endswith("/123"):
                return FakeResp({"id": "123"})
            return super().get(url, params, timeout)

    fb = autopost.Facebook("123", "TOKEN", session=NoIG())
    with pytest.raises(RuntimeError, match="Instagram"):
        fb.post_instagram("photo1", "c", wait=lambda s: None)


def test_instagram_container_error_raises():
    class Err(FakeSession):
        def get(self, url, params=None, timeout=None):
            if url.endswith("/container1"):
                return FakeResp({"status_code": "ERROR"})
            return super().get(url, params, timeout)

    fb = autopost.Facebook("123", "TOKEN", session=Err())
    with pytest.raises(RuntimeError, match="ERROR"):
        fb.post_instagram("photo1", "c", wait=lambda s: None)


# ---------- full run ----------

class FakeFB:
    def __init__(self, fail_on=None):
        self.posts, self.comments, self.ig = [], [], []
        self.fail_on = fail_on
        self.ig_fail = False

    def post_photo(self, image, caption):
        if caption == self.fail_on:
            raise RuntimeError("boom")
        self.posts.append(caption)
        return f"post-{len(self.posts)}", f"photo-{len(self.posts)}"

    def post_instagram(self, photo_id, caption):
        if self.ig_fail:
            raise RuntimeError("ig down")
        self.ig.append((photo_id, caption))

    def comment(self, post_id, message):
        self.comments.append((post_id, message))

    def photo_url(self, photo_id):
        return f"https://site.test/{photo_id}.jpg"


def fake_get(feed_xml):
    def get(url):
        if url.endswith("/feed"):
            return feed_xml.encode()
        if url.endswith(".jpg"):
            return png_bytes()
        return b'<meta property="og:image" content="https://site.test/img.jpg">'
    return get


def test_first_run_only_seeds_state(tmp_path):
    cfg = make_cfg(tmp_path)
    state = tmp_path / "posted.json"
    fb = FakeFB()
    n = autopost.run(cfg, fake_get(RSS), fb, str(state))
    assert n == 0 and fb.posts == []
    assert set(json.loads(state.read_text())) == {"g3", "g2", "https://site.test/oldest"}


def test_new_items_posted_oldest_first_with_comment(tmp_path):
    cfg = make_cfg(tmp_path)
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["https://site.test/oldest"]))
    fb = FakeFB()
    n = autopost.run(cfg, fake_get(RSS), fb, str(state))
    assert n == 2
    assert fb.posts == ["Middle", "Newest & best"]
    assert fb.comments == [("post-1", "Read more: https://site.test/middle"),
                           ("post-2", "Read more: https://site.test/newest")]
    assert set(json.loads(state.read_text())) == {"g3", "g2", "https://site.test/oldest"}
    assert autopost.run(cfg, fake_get(RSS), fb, str(state)) == 0


def test_failure_keeps_earlier_successes_and_retries_later(tmp_path):
    cfg = make_cfg(tmp_path)
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["https://site.test/oldest"]))
    fb = FakeFB(fail_on="Newest & best")
    with pytest.raises(RuntimeError):
        autopost.run(cfg, fake_get(RSS), fb, str(state))
    assert set(json.loads(state.read_text())) == {"g2", "https://site.test/oldest"}


def test_run_all_sites_uses_each_sites_secrets_and_continues_after_error(tmp_path, monkeypatch):
    sites = tmp_path / "sites"
    for name in ("one", "two"):
        d = sites / name
        d.mkdir(parents=True)
        cfg = make_cfg(tmp_path)
        cfg["page_id_env"] = f"PAGE_{name.upper()}"
        cfg["token_env"] = f"TOKEN_{name.upper()}"
        (d / "config.json").write_text(json.dumps(cfg))
        (d / "posted.json").write_text(json.dumps(["x"]))
    monkeypatch.setenv("PAGE_ONE", "p1")
    monkeypatch.setenv("TOKEN_ONE", "t1")
    monkeypatch.setenv("PAGE_TWO", "p2")
    monkeypatch.setenv("TOKEN_TWO", "t2")
    made = []

    def make_fb(page_id, token):
        fb = FakeFB(fail_on="Oldest" if page_id == "p1" else None)
        made.append((page_id, token, fb))
        return fb

    failures = autopost.run_all(str(sites), fake_get(RSS), make_fb)
    assert failures == ["one"]
    assert [(p, t) for p, t, _ in made] == [("p1", "t1"), ("p2", "t2")]
    assert made[1][2].posts == ["Oldest", "Middle", "Newest & best"]


def test_relative_paths_resolve_from_site_folder(tmp_path):
    d = tmp_path / "site"
    d.mkdir()
    cfg = autopost.load_config(str(_write(d / "config.json", {"template": "template.png", "font": "../fonts/f.ttf"})))
    assert cfg["template"] == os.path.join(str(d), "template.png")
    assert cfg["font"] == os.path.normpath(os.path.join(str(d), "../fonts/f.ttf"))


def _write(path, data):
    path.write_text(json.dumps(data))
    return path


def test_caption_uses_title_and_hashtags(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg["caption"] = "{title}\n\nFixed text\n\n{hashtags}"
    cfg["hashtag_count"] = 2
    cfg["fixed_hashtags"] = ["#indesignmedia"]
    rss = RSS.replace("<guid>g3</guid>", "<guid>g3</guid><category>Web Design</category><category>SEO</category>")
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["g2", "https://site.test/oldest"]))
    fb = FakeFB()
    autopost.run(cfg, fake_get(rss), fb, str(state))
    assert fb.posts == ["Newest & best\n\nFixed text\n\n#WebDesign #SEO #indesignmedia"]


def test_instagram_posted_when_enabled(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg["instagram"] = True
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["g2", "https://site.test/oldest"]))
    fb = FakeFB()
    autopost.run(cfg, fake_get(RSS), fb, str(state))
    assert fb.ig == [("photo-1", "Newest & best")]


def test_instagram_not_posted_when_disabled(tmp_path):
    cfg = make_cfg(tmp_path)
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["g2", "https://site.test/oldest"]))
    fb = FakeFB()
    autopost.run(cfg, fake_get(RSS), fb, str(state))
    assert fb.ig == []


def test_instagram_failure_keeps_facebook_post_done_and_reports(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg["instagram"] = True
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["https://site.test/oldest"]))
    fb = FakeFB()
    fb.ig_fail = True
    with pytest.raises(RuntimeError, match="Instagram"):
        autopost.run(cfg, fake_get(RSS), fb, str(state))
    assert fb.posts == ["Middle", "Newest & best"]
    assert set(json.loads(state.read_text())) == {"g3", "g2", "https://site.test/oldest"}


def _read_log(path):
    import csv
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.reader(f))


def test_log_rows_in_nepal_time_with_status(tmp_path, monkeypatch):
    import datetime as dt
    monkeypatch.setattr(autopost, "_utcnow", lambda: dt.datetime(2026, 12, 11, 9, 18, tzinfo=dt.timezone.utc))
    cfg = make_cfg(tmp_path)
    cfg["log_file"] = "log.csv"
    cfg["instagram"] = True
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["https://site.test/oldest"]))
    log = tmp_path / "log.csv"
    fb = FakeFB()
    autopost.run(cfg, fake_get(RSS), fb, str(state), log_path=str(log))
    rows = _read_log(log)
    assert rows[0] == ["Date", "Time (Nepal)", "Title", "Article URL", "Facebook Post", "Instagram"]
    assert rows[1] == ["2026-12-11", "15:03", "Middle", "https://site.test/middle",
                       "https://www.facebook.com/post-1", "Posted"]
    assert rows[2][2] == "Newest & best"
    assert len(rows) == 3


def test_log_appends_without_repeating_header_and_marks_ig_failure(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg["instagram"] = True
    state = tmp_path / "posted.json"
    log = tmp_path / "log.csv"
    log.write_text("Date,Time (Nepal),Title,Article URL,Facebook Post,Instagram\n2026-12-01,10:00,Old,u,f,Off\n",
                   encoding="utf-8")
    state.write_text(json.dumps(["g2", "https://site.test/oldest"]))
    fb = FakeFB()
    fb.ig_fail = True
    with pytest.raises(RuntimeError):
        autopost.run(cfg, fake_get(RSS), fb, str(state), log_path=str(log))
    rows = _read_log(log)
    assert [r[2] for r in rows] == ["Title", "Old", "Newest & best"]
    assert rows[2][5] == "Failed"


def test_log_instagram_off(tmp_path):
    cfg = make_cfg(tmp_path)
    state = tmp_path / "posted.json"
    log = tmp_path / "log.csv"
    state.write_text(json.dumps(["g2", "https://site.test/oldest"]))
    autopost.run(cfg, fake_get(RSS), FakeFB(), str(state), log_path=str(log))
    assert _read_log(log)[1][5] == "Off"


def test_max_posts_per_run(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg["max_posts_per_run"] = 1
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["x"]))
    fb = FakeFB()
    assert autopost.run(cfg, fake_get(RSS), fb, str(state)) == 1
    assert fb.posts == ["Oldest"]


def test_render_post_refuses_devanagari_without_raqm(tmp_path, monkeypatch):
    monkeypatch.setattr(autopost.features, "check", lambda name: False)
    with pytest.raises(RuntimeError, match="libraqm"):
        autopost.render_post(make_cfg(tmp_path), "मोबाइल", png_bytes())


def test_comment_failure_does_not_repost_and_still_posts_instagram(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg["instagram"] = True
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["https://site.test/oldest", "g2"]))

    class NoComment(FakeFB):
        def comment(self, post_id, message):
            raise RuntimeError("no permission")

    fb = NoComment()
    with pytest.raises(RuntimeError, match="no permission"):
        autopost.run(cfg, fake_get(RSS), fb, str(state))
    assert fb.posts == ["Newest & best"] and len(fb.ig) == 1
    assert "g3" in json.loads(state.read_text())
    again = NoComment()
    with pytest.raises(RuntimeError, match="no permission"):
        autopost.run(cfg, fake_get(RSS), again, str(state))
    assert again.posts == [] and again.ig == []


def _state_with_two_old(tmp_path):
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["https://site.test/oldest", "g2"]))
    return state


def test_failed_comment_is_retried_next_run_without_reposting(tmp_path):
    cfg = make_cfg(tmp_path)
    state = _state_with_two_old(tmp_path)

    class NoComment(FakeFB):
        def comment(self, post_id, message):
            raise RuntimeError("no permission")

    with pytest.raises(RuntimeError):
        autopost.run(cfg, fake_get(RSS), NoComment(), str(state))
    fb = FakeFB()
    autopost.run(cfg, fake_get(RSS), fb, str(state))
    assert fb.posts == []
    assert len(fb.comments) == 1 and fb.comments[0][1] == "Read more: https://site.test/newest"
    autopost.run(cfg, fake_get(RSS), fb, str(state))
    assert len(fb.comments) == 1


def test_failed_instagram_is_retried_next_run_without_reposting(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg["instagram"] = True
    state = _state_with_two_old(tmp_path)
    bad = FakeFB()
    bad.ig_fail = True
    with pytest.raises(RuntimeError, match="Instagram"):
        autopost.run(cfg, fake_get(RSS), bad, str(state))
    fb = FakeFB()
    autopost.run(cfg, fake_get(RSS), fb, str(state))
    assert fb.posts == [] and fb.comments == []
    assert len(fb.ig) == 1
    autopost.run(cfg, fake_get(RSS), fb, str(state))
    assert len(fb.ig) == 1


def test_one_failing_article_does_not_block_the_next_and_is_retried(tmp_path):
    cfg = make_cfg(tmp_path)
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["https://site.test/oldest"]))
    flaky = FakeFB(fail_on="Middle")
    with pytest.raises(RuntimeError):
        autopost.run(cfg, fake_get(RSS), flaky, str(state))
    assert flaky.posts == ["Newest & best"]
    fb = FakeFB()
    autopost.run(cfg, fake_get(RSS), fb, str(state))
    assert fb.posts == ["Middle"]


def test_caption_picks_one_cta_line_from_the_list(tmp_path, monkeypatch):
    cfg = make_cfg(tmp_path)
    cfg["caption"] = "{title}\n\n{cta}"
    cfg["cta_lines"] = ["first", "second", "third"]
    monkeypatch.setattr(autopost.random, "choice", lambda seq: seq[1])
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["https://site.test/oldest", "g2"]))
    fb = FakeFB()
    autopost.run(cfg, fake_get(RSS), fb, str(state))
    assert fb.posts == ["Newest & best\n\nsecond"]


def test_caption_without_cta_lines_leaves_cta_empty(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg["caption"] = "{title}|{cta}"
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["https://site.test/oldest", "g2"]))
    fb = FakeFB()
    autopost.run(cfg, fake_get(RSS), fb, str(state))
    assert fb.posts == ["Newest & best|"]


def test_instagram_uses_its_own_caption_when_configured(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg["instagram"] = True
    cfg["caption"] = "{title}\n\n{cta}"
    cfg["cta_lines"] = ["see first comment"]
    cfg["instagram_caption"] = "{title}"
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["https://site.test/oldest", "g2"]))
    fb = FakeFB()
    autopost.run(cfg, fake_get(RSS), fb, str(state))
    assert fb.posts == ["Newest & best\n\nsee first comment"]
    assert fb.ig == [("photo-1", "Newest & best")]


def test_instagram_caption_defaults_to_facebook_caption(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg["instagram"] = True
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["https://site.test/oldest", "g2"]))
    fb = FakeFB()
    autopost.run(cfg, fake_get(RSS), fb, str(state))
    assert fb.ig == [("photo-1", "Newest & best")]


DEV_FONT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts", "NotoSansDevanagari-Bold.ttf")
LATIN_FONT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts", "Roboto-Bold.ttf")


def test_mixed_font_sends_latin_letters_to_the_fallback_font():
    font = autopost.MixedFont(DEV_FONT, LATIN_FONT, 40)
    runs = font.runs("AI नेपाल & Co")
    kinds = [(text, f is font.latin) for f, text in runs]
    assert kinds[0] == ("AI ", True)
    assert ("नेपाल ", False) in kinds
    assert kinds[-1][1] is True and "&" in kinds[-1][0]


def test_mixed_font_without_fallback_uses_one_font():
    font = autopost.MixedFont(DEV_FONT, None, 40)
    assert [t for _, t in font.runs("AI नेपाल")] == ["AI नेपाल"]


def test_english_title_renders_visible_text_not_empty_boxes(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg["font"] = DEV_FONT
    cfg["font_latin"] = LATIN_FONT
    cfg["title_color"] = "#FFFFFF"
    cfg["title_align"] = "left"
    with_fb = Image.open(io.BytesIO(autopost.render_post(cfg, "AI", png_bytes()))).convert("RGB")
    cfg2 = dict(cfg)
    cfg2.pop("font_latin")
    no_fb = Image.open(io.BytesIO(autopost.render_post(cfg2, "AI", png_bytes()))).convert("RGB")
    tx, ty, tw, th = cfg["title_box"]
    box = (tx, ty, tx + 200, ty + th)
    assert with_fb.crop(box).tobytes() != no_fb.crop(box).tobytes()


# ---------- brand logos ----------

BRANDS = [
    {"name": "Apple", "aliases": ["Apple", "एप्पल"], "logo": "apple.png"},
    {"name": "Techno", "aliases": ["Techno", "टेक्नो"], "logo": "techno.png"},
    {"name": "NASA", "aliases": ["NASA", "नासा"], "logo": "nasa.png"},
    {"name": "NASA Securities", "aliases": ["NASA Securities"], "logo": "nasasec.png"},
    {"name": "EE", "aliases": ["EE"], "logo": "ee.png", "case_sensitive": True},
]


def _name(title):
    brand = autopost.match_brand(title, BRANDS)
    return brand["name"] if brand else None


def test_brand_matches_english_name_even_with_nepali_suffix():
    assert _name("Apple launches new phone") == "Apple"
    assert _name("Appleले नयाँ फोन ल्यायो") == "Apple"


def test_brand_matches_nepali_name_with_suffix():
    assert _name("एप्पलले नयाँ फोन ल्यायो") == "Apple"
    assert _name("नासाले रकेट पठायो") == "NASA"


def test_brand_does_not_match_inside_longer_words():
    assert _name("Technology news today") is None
    assert _name("We see more") is None
    assert _name("Pineapple prices") is None


def test_brand_case_sensitive_alias():
    assert _name("EE network expands") == "EE"
    assert _name("ee network expands") is None


def test_brand_earliest_match_wins_and_longest_on_tie():
    assert _name("Techno vs Apple") == "Techno"
    assert _name("Apple and Techno") == "Apple"
    assert _name("NASA Securities IPO") == "NASA Securities"


def test_brand_none_when_no_match_or_no_brands():
    assert _name("Some other news") is None
    assert autopost.match_brand("Apple", []) is None


def _logo_cfg(tmp_path, brand_title):
    cfg = make_cfg(tmp_path)
    logo = tmp_path / "logo.png"
    Image.new("RGBA", (200, 100), (0, 200, 0, 255)).save(logo)
    cfg["brands"] = [{"name": "Apple", "aliases": ["Apple"], "logo": str(logo)}]
    cfg["logo_corner"] = [1000, 780]
    cfg["logo_box"] = [120, 120]
    return cfg


def test_logo_drawn_bottom_right_when_brand_in_title(tmp_path):
    cfg = _logo_cfg(tmp_path, "Apple")
    img = Image.open(io.BytesIO(autopost.render_post(cfg, "Apple news", png_bytes()))).convert("RGB")
    r, g, b = img.getpixel((940, 740))
    assert g > 150 and r < 80  # green logo near the corner
    assert img.getpixel((100, 100))[0] > 150  # photo untouched elsewhere


def test_no_logo_when_no_brand_in_title(tmp_path):
    cfg = _logo_cfg(tmp_path, "Apple")
    img = Image.open(io.BytesIO(autopost.render_post(cfg, "Other news", png_bytes()))).convert("RGB")
    r, g, b = img.getpixel((940, 740))
    assert not (g > 150 and r < 80)


def test_missing_logo_file_is_skipped(tmp_path):
    cfg = _logo_cfg(tmp_path, "Apple")
    cfg["brands"][0]["logo"] = str(tmp_path / "nope.png")
    out = autopost.render_post(cfg, "Apple news", png_bytes())
    assert Image.open(io.BytesIO(out)).size == (1080, 1080)


def test_load_config_reads_brands_file(tmp_path):
    site = tmp_path / "site"
    (site / "logos").mkdir(parents=True)
    (site / "brands.json").write_text(json.dumps([{"name": "A", "aliases": ["A"], "logo": "a.png"}]))
    cfg = make_cfg(tmp_path)
    cfg["brands_file"] = "brands.json"
    cfg["template"] = "template.png"
    cfg["font"] = FONT
    (site / "config.json").write_text(json.dumps(cfg))
    loaded = autopost.load_config(str(site / "config.json"))
    assert loaded["brands"][0]["logo"] == os.path.normpath(str(site / "logos" / "a.png"))


def test_logo_circle_badge_is_round(tmp_path):
    cfg = _logo_cfg(tmp_path, "Apple")
    cfg["logo_circle"] = 200
    img = Image.open(io.BytesIO(autopost.render_post(cfg, "Apple news", png_bytes()))).convert("RGB")
    assert min(img.getpixel((900, 584))) > 240  # top middle of circle
    assert img.getpixel((803, 583))[1] < 100  # square corner stays photo
    assert img.getpixel((900, 680))[1] > 150  # logo centered


def test_instagram_every_second_post_starting_with_the_first(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg["instagram"] = True
    cfg["instagram_every"] = 2
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["https://site.test/oldest"]))
    fb = FakeFB()
    autopost.run(cfg, fake_get(RSS), fb, str(state))
    assert fb.posts == ["Middle", "Newest & best"]
    assert fb.ig == [("photo-1", "Middle")]


def test_instagram_alternation_continues_across_runs(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg["instagram"] = True
    cfg["instagram_every"] = 2
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["g2", "https://site.test/oldest"]))
    fb = FakeFB()
    autopost.run(cfg, fake_get(RSS), fb, str(state))
    assert len(fb.ig) == 1
    state.write_text(json.dumps(["g3", "https://site.test/oldest"]))
    fb2 = FakeFB()
    autopost.run(cfg, fake_get(RSS), fb2, str(state))
    assert fb2.posts == ["Middle"] and fb2.ig == []


def test_skipped_instagram_post_is_not_retried_and_logged_skipped(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg["instagram"] = True
    cfg["instagram_every"] = 2
    cfg["log_file"] = "log.csv"
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["g2", "https://site.test/oldest"]))
    (tmp_path / "post_counter.json").write_text(json.dumps({"count": 1}))
    fb = FakeFB()
    log = tmp_path / "log.csv"
    autopost.run(cfg, fake_get(RSS), fb, str(state), log_path=str(log))
    assert fb.ig == []
    assert not (tmp_path / "retry.json").read_text().strip().strip("{}").strip()
    assert "Skipped" in log.read_text(encoding="utf-8")


# ---------- linkedin ----------

class LIResp:
    def __init__(self, data=None, status=200, headers=None):
        self._data, self.status_code, self.headers = data or {}, status, headers or {}
        self.text = json.dumps(self._data)

    def json(self):
        return self._data


class LISession:
    def __init__(self, fail_posts=False):
        self.calls, self.fail_posts = [], fail_posts

    def post(self, url, json=None, headers=None, timeout=None):
        self.calls.append(("POST", url, json, headers))
        if "initializeUpload" in url:
            return LIResp({"value": {"uploadUrl": "https://upload.test/u1", "image": "urn:li:image:img1"}})
        if url.endswith("/rest/posts"):
            if self.fail_posts:
                return LIResp({"message": "forbidden"}, 403)
            return LIResp({}, 201, {"x-restli-id": "urn:li:share:77"})
        return LIResp({"id": "c1"}, 201)

    def put(self, url, data=None, headers=None, timeout=None):
        self.calls.append(("PUT", url, data, headers))
        return LIResp({}, 201)


def test_linkedin_publish_uploads_image_then_posts_and_returns_urn():
    s = LISession()
    li = autopost.LinkedIn("145579329", "TOK", session=s, version="202511")
    urn = li.publish(b"img", "Title (x) #tag")
    assert urn == "urn:li:share:77"
    init, put, post = s.calls
    assert init[2] == {"initializeUploadRequest": {"owner": "urn:li:organization:145579329"}}
    assert init[3]["Authorization"] == "Bearer TOK" and init[3]["LinkedIn-Version"] == "202511"
    assert put[1] == "https://upload.test/u1" and put[2] == b"img"
    body = post[2]
    assert body["author"] == "urn:li:organization:145579329"
    assert body["content"]["media"]["id"] == "urn:li:image:img1"
    assert body["commentary"] == "Title \(x\) \#tag"
    assert body["lifecycleState"] == "PUBLISHED" and body["visibility"] == "PUBLIC"


def test_linkedin_comment_targets_the_post_urn():
    s = LISession()
    li = autopost.LinkedIn("145579329", "TOK", session=s)
    li.comment("urn:li:share:77", "Read: https://a.test")
    method, url, body, _ = s.calls[0]
    assert url == "https://api.linkedin.com/rest/socialActions/urn%3Ali%3Ashare%3A77/comments"
    assert body == {"actor": "urn:li:organization:145579329", "object": "urn:li:share:77",
                    "message": {"text": "Read: https://a.test"}}


def test_linkedin_error_raises():
    li = autopost.LinkedIn("1", "TOK", session=LISession(fail_posts=True))
    with pytest.raises(RuntimeError, match="forbidden"):
        li.publish(b"img", "t")


class FakeLI:
    def __init__(self, fail_comment=False, fail_publish=False):
        self.published, self.comments = [], []
        self.fail_comment, self.fail_publish = fail_comment, fail_publish

    def publish(self, image, text):
        if self.fail_publish:
            raise RuntimeError("li down")
        self.published.append(text)
        return f"urn:li:share:{len(self.published)}"

    def comment(self, urn, message):
        if self.fail_comment:
            raise RuntimeError("comment down")
        self.comments.append((urn, message))


def _li_cfg(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg.update({"instagram": True, "instagram_every": 2, "linkedin": True, "linkedin_every": 2,
                "linkedin_offset": 1, "linkedin_text": "{title}", "linkedin_comment": "Read: {link}"})
    return cfg


def test_linkedin_gets_the_posts_instagram_skips(tmp_path):
    cfg = _li_cfg(tmp_path)
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["https://site.test/oldest"]))
    fb, li = FakeFB(), FakeLI()
    autopost.run(cfg, fake_get(RSS), fb, str(state), li=li)
    assert fb.posts == ["Middle", "Newest & best"]
    assert [c for _, c in fb.ig] == ["Middle"]
    assert li.published == ["Newest & best"]
    assert li.comments == [("urn:li:share:1", "Read: https://site.test/newest")]


def test_linkedin_comment_failure_does_not_republish(tmp_path):
    cfg = _li_cfg(tmp_path)
    cfg["linkedin_offset"] = 0
    cfg["linkedin_every"] = 1
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["g2", "https://site.test/oldest"]))
    fb, li = FakeFB(), FakeLI(fail_comment=True)
    with pytest.raises(RuntimeError):
        autopost.run(cfg, fake_get(RSS), fb, str(state), li=li)
    li.fail_comment = False
    autopost.run(cfg, fake_get(RSS), fb, str(state), li=li)
    assert li.published == ["Newest & best"]
    assert li.comments == [("urn:li:share:1", "Read: https://site.test/newest")]


def test_linkedin_publish_failure_is_retried(tmp_path):
    cfg = _li_cfg(tmp_path)
    cfg["linkedin_offset"] = 0
    cfg["linkedin_every"] = 1
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["g2", "https://site.test/oldest"]))
    fb, li = FakeFB(), FakeLI(fail_publish=True)
    with pytest.raises(RuntimeError):
        autopost.run(cfg, fake_get(RSS), fb, str(state), li=li)
    li.fail_publish = False
    autopost.run(cfg, fake_get(RSS), fb, str(state), li=li)
    assert len(fb.posts) == 1 and li.published == ["Newest & best"]


def test_no_linkedin_object_means_nothing_posted_there(tmp_path):
    cfg = _li_cfg(tmp_path)
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["g2", "https://site.test/oldest"]))
    autopost.run(cfg, fake_get(RSS), FakeFB(), str(state))


def test_run_all_passes_linkedin_only_when_enabled(tmp_path, monkeypatch):
    sites = tmp_path / "sites"
    d = sites / "one"
    d.mkdir(parents=True)
    cfg = make_cfg(tmp_path)
    cfg.update({"linkedin": True, "linkedin_every": 1, "linkedin_offset": 0,
                "page_id_env": "PG_LI", "token_env": "TK_LI", "feed_url": "https://site.test/feed"})
    (d / "config.json").write_text(json.dumps(cfg))
    (d / "posted.json").write_text(json.dumps(["g2", "https://site.test/oldest"]))
    monkeypatch.setenv(cfg["page_id_env"], "p")
    monkeypatch.setenv(cfg["token_env"], "t")
    li = FakeLI()
    seen = []
    assert autopost.run_all(str(sites), fake_get(RSS), lambda p, t: FakeFB(), lambda c: seen.append(c) or li) == []
    assert li.published == ["Newest & best"] and len(seen) == 1


def test_make_linkedin_skips_without_token(monkeypatch):
    monkeypatch.delenv("LINKEDIN_ACCESS_TOKEN", raising=False)
    assert autopost.make_linkedin({"linkedin_org_id": "1"}) is None
    monkeypatch.setenv("LINKEDIN_ACCESS_TOKEN", "x")
    assert isinstance(autopost.make_linkedin({"linkedin_org_id": "1"}), autopost.LinkedIn)


def test_excerpt_strips_html_and_footer_and_trims_on_word_boundary():
    raw = ("<p>First sentence here &amp; more words that keep going on and on.&#8230;</p>\n"
           '<p>The post <a rel="nofollow" href="https://x.test/a">Title</a> appeared first on '
           '<a rel="nofollow" href="https://x.test">Site</a>.</p>')
    assert autopost.make_excerpt(raw, 500) == "First sentence here & more words that keep going on and on.…"
    short = autopost.make_excerpt(raw, 30)
    assert short == "First sentence here & more…" and len(short) <= 30


def test_parse_feed_includes_excerpt():
    xml = ("<rss><channel><item><title>T</title><link>https://a.test/1</link><guid>g</guid>"
           "<description><![CDATA[<p>Body text.</p><p>The post T appeared first on Site.</p>]]></description>"
           "</item></channel></rss>")
    assert autopost.parse_feed(xml)[0]["excerpt"] == "Body text."


def test_linkedin_text_uses_title_and_excerpt(tmp_path):
    cfg = _li_cfg(tmp_path)
    cfg.update({"linkedin_offset": 0, "linkedin_every": 1, "linkedin_text": "{title}\n\n{excerpt}"})
    rss = RSS.replace("<guid>g3</guid>", "<guid>g3</guid><description>Short summary.</description>")
    state = tmp_path / "posted.json"
    state.write_text(json.dumps(["g2", "https://site.test/oldest"]))
    li = FakeLI()
    autopost.run(cfg, fake_get(rss), FakeFB(), str(state), li=li)
    assert li.published == ["Newest & best\n\nShort summary."]


def test_linkedin_draft_publish_sets_draft_state():
    s = LISession()
    li = autopost.LinkedIn("1", "TOK", session=s)
    li.publish(b"img", "t", state="DRAFT")
    assert s.calls[-1][2]["lifecycleState"] == "DRAFT"


def test_default_banner_is_drawn_smaller_and_centered(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg["default_image_scale"] = 0.5
    full = Image.open(io.BytesIO(autopost.render_post(cfg, "News", png_bytes()))).convert("RGB")
    banner = Image.new("RGBA", (400, 300), (230, 230, 230, 255))
    banner.paste((200, 30, 30, 255), (100, 100, 300, 200))
    buf = io.BytesIO()
    banner.save(buf, "PNG")
    small = Image.open(io.BytesIO(autopost.render_post(cfg, "News", buf.getvalue(), contain=True))).convert("RGB")
    assert full.getpixel((10, 10))[0] > 150 and full.getpixel((10, 10))[1] < 80  # photo fills the box
    assert small.getpixel((10, 10))[1] > 200  # corner is plain background
    r, g, b = small.getpixel((540, 419))
    assert r > 150 and g < 80  # banner sits in the middle


def test_run_uses_small_banner_only_for_default_image(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg["default_images"] = ["img.jpg"]
    calls = []
    real = autopost.render_post
    autopost.render_post = lambda c, t, p, contain=False: calls.append(contain) or real(c, t, p, contain=contain)
    try:
        state = tmp_path / "posted.json"
        state.write_text(json.dumps(["g2", "https://site.test/oldest"]))
        autopost.run(cfg, fake_get(RSS), FakeFB(), str(state))
        cfg["default_images"] = ["other.png"]
        state.write_text(json.dumps(["g3", "https://site.test/oldest"]))
        autopost.run(cfg, fake_get(RSS), FakeFB(), str(state))
    finally:
        autopost.render_post = real
    assert calls == [True, False]


class VersionedLISession(LISession):
    def __init__(self, active):
        super().__init__()
        self.active = active

    def post(self, url, json=None, headers=None, timeout=None):
        if headers["LinkedIn-Version"] != self.active:
            self.calls.append(("POST", url, json, headers))
            return LIResp({"status": 426, "code": "NONEXISTENT_VERSION"}, 426)
        return super().post(url, json=json, headers=headers, timeout=timeout)


def test_linkedin_falls_back_to_an_active_api_version(monkeypatch):
    monkeypatch.setattr(autopost, "_utcnow", lambda: datetime.datetime(2026, 12, 27, tzinfo=datetime.timezone.utc))
    s = VersionedLISession(active="202609")
    li = autopost.LinkedIn("1", "TOK", session=s, version="202511")
    assert li.publish(b"img", "t") == "urn:li:share:77"
    assert li.headers["LinkedIn-Version"] == "202609"
    li.comment("urn:li:share:77", "x")
    assert s.calls[-1][3]["LinkedIn-Version"] == "202609"


def test_linkedin_gives_up_when_no_version_is_active(monkeypatch):
    monkeypatch.setattr(autopost, "_utcnow", lambda: datetime.datetime(2026, 12, 27, tzinfo=datetime.timezone.utc))
    li = autopost.LinkedIn("1", "TOK", session=VersionedLISession(active="199001"))
    with pytest.raises(RuntimeError, match="NONEXISTENT_VERSION"):
        li.publish(b"img", "t")
