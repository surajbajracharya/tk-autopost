# Facebook Autoposter

Every 2 hours cron-job.org starts the GitHub workflow, which checks each website's feed. For every new article it:

1. takes the featured image and title
2. puts them on your template
3. posts the image to your Facebook Page with the title as caption
4. comments the article link on that post

Free. Runs on GitHub Actions, nothing to host.

---

## Step 1: Get your Facebook Page token (once per page)

1. Go to **developers.facebook.com**, log in with the account that is admin of the page.
2. **My Apps > Create App**. Name: `TK Autoposter`. Use case: **Other**, type **Business**.
3. Open **Tools > Graph API Explorer**.
   - Meta App: `TK Autoposter`
   - User or Page: **Get User Access Token**
   - Add permissions: `pages_show_list`, `pages_manage_posts`, `pages_read_engagement`, `pages_manage_engagement`
   - Click **Generate Access Token**, approve your page in the popup.
4. Open **Tools > Access Token Debugger**, paste the token, click **Debug**, then **Extend Access Token**. Copy the new token.
5. Back in Graph API Explorer, paste the extended token, run `GET me/accounts`.
6. From the result copy your page's `id` and `access_token`. This page token does not expire.

Keep the token private. Never paste it in chat or in any file.

## Step 2: Create the GitHub repo

1. Sign up / log in at **github.com**.
2. Top right **+ > New repository**.
   - Name: `tk-autopost`
   - **Public** (unlimited free minutes). Your token stays secret either way.
     If you choose Private, change `*/15` to `*/30` in `.github/workflows/autopost.yml`, private repos get 2,000 free minutes per month.
3. Click **Create repository**, then **uploading an existing file**.
4. Drag in everything from this folder **including the `.github` folder** and click **Commit changes**.
   (If the browser skips `.github`, create the file manually: **Add file > Create new file**, name it `.github/workflows/autopost.yml`, paste its content.)

## Step 3: Add the secrets

Repo **Settings > Secrets and variables > Actions > New repository secret**. Add:

| Name | Value |
|---|---|
| `FB_PAGE_ID_TECHNOLOGYKHABAR` | page `id` from Step 1 |
| `FB_PAGE_TOKEN_TECHNOLOGYKHABAR` | page `access_token` from Step 1 |

## Step 4: First run

1. Repo **Actions** tab. If asked, click **I understand my workflows, go ahead and enable them**.
2. Click **Facebook autopost > Run workflow**.
3. First run posts **nothing**: it only records the articles already on the site, so old posts are never shared.
   A file `sites/technologykhabar/posted.json` appears in the repo.
4. From now on, any new article is posted within about 2 hours.

To test right away: open `posted.json`, delete the line with your newest article, commit, and run the workflow again.

## Step 5: Use your real Canva template

1. In Canva, open your template, **hide the photo and the title text**, and download as **PNG** with **Transparent background** ticked (needs Canva Pro; otherwise leave the photo area as one flat color).
2. Upload it to `sites/technologykhabar/` as `template.png` (replace the placeholder).
3. Put your title font file (`.ttf`) in the `fonts/` folder and set in `sites/technologykhabar/config.json`:
   `"font": "../../fonts/YourFont-Bold.ttf"`
4. Set the box positions in `config.json` (pixels, `[left, top, width, height]` on a 1080x1080 canvas):
   - `photo_box`: where the featured image goes
   - `title_box`: where the title goes
   - `title_color`, `title_align` (`left` / `center` / `right`), `font_size_max`, `font_size_min`
   Long titles shrink automatically; if still too long they end with `...`.

Preview locally (optional, needs Python):
```
pip install -r requirements.txt
python autopost.py preview sites/technologykhabar "Some test title" https://example.com/photo.jpg preview.jpg
```

## Good to know

- **Feed** is the normal WordPress feed `https://www.technologykhabar.com/feed/` (the bare domain redirects to www).
- **Nepali titles** use `fonts/NotoSansDevanagari-Bold.ttf`. Correct letter shaping needs Pillow with libraqm, which the workflow installs (`libraqm0`). Local previews on Windows show broken letters, and the script refuses to post a Devanagari title without libraqm.
- Instagram is off (`"instagram": false`). Set it to `true` once an Instagram business account is linked to the page.
- GitHub may run the schedule a few minutes late at busy times.
- GitHub pauses scheduled workflows in a repo with no activity for 60 days. Every post commits `posted.json`, so this only happens if nothing is published for 60 days. Re-enable in the Actions tab.
- If a post fails (for example an expired token), the run shows red in the Actions tab and GitHub emails you. The article is retried next run.
- Caption and comment text are set by `caption` and `comment` in `config.json`. `{title}` and `{link}` are replaced.
