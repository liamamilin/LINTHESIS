# Maintaining LINTHESIS

Pure Python 3, no dependencies. Content lives in `data/`, strings in `data/ui.json`, layout in `build.py`, styles in `css/site.css`. Generated pages (`index.html`, `works/`, `en/`, …) are committed; CI rebuilds and fails if they are stale.

## Two languages
`data/content.json` is Chinese, `data/content.en.json` is English. Both must have the same slugs, the same links and the same link kinds; `check.py` fails otherwise. Interface text (nav, headings and button titles) is in `data/ui.json` under `zh` and `en`.

## Add a software project (`projects`)
Add one entry to each content file:
`slug`, `title`, `sub`, `kind`, `one_liner`, `status`, `platform`, `tech`, `stage`, `cover`, `gallery`, `intro`, `features`, `links`.
Optional: `video` + `poster`, `note`, `feature` (long-form page, see Lookbook), `related`.

- **stage**, **status**: retained as maintenance metadata only. Do not render lifecycle badges, stage-based groups, status rows or development-stage notes on public pages. The Works index follows the order of `projects`; project and book pages focus on their content and access links. `maintenance_note` is also not rendered.
- **links**: a list of `{"kind", "label", "url"}`. Kinds: `demo` (try online), `download` (installer or release), `source` (code), `external` (anything else). The page shows the buttons in that order, and the closing call to action follows the kinds present: demo → "try", download → "download", otherwise "follow". Add a link only if it really exists; never infer one from a status. Set `"cta": "explore"` to override.
- A showcase without a verified public access link can use `"links": []`. Its page keeps the description, real media and related works, while omitting access buttons and the closing access section. Do not publish a local filesystem or localhost address as a visitor link.
- **related**: `[kind, url, reason]` with kind `works`, `books`, `writing` or `lab`; works and books must exist in the data. Keep it to a few hand-picked entries, each with a reason.

## Add a book, article series or experiment
- Printed book: `print_books` (`slug`, `title`, `year`, `publisher`, `isbn`, `cover`, `intro`, `link`).
- Online book: `ebooks` (adds `sub`, `status`, optional `video`, `poster`).
- Article series entry: append `[title, url]` to an item list in `series`.
- Featured reading on Writing (6–8 items): `writing_featured` (`url` matching a series item, `theme`, `desc`).
- Experiment: append `[name, url, description]` to `lab`. `home.lab_count` and `home.writing_count` set how many show on the home page.
- A usable public website can have its own project page with a verified `demo` link and real screenshots. Remove its duplicate Lab entry when promoting it. GitHub experiment links display “View source”; website links display “Visit website”.
- Home lead and secondary works: `home.lead` and `home.secondary` (slugs).
- A lead project can add `home_feature` (`headline`, `desc`, `steps`, `image`, `caption`, `cta`) for a text-and-screenshot spotlight. Use real product media and describe supported actions; keep lifecycle status hidden.

## Update a project's status
Edit `stage`, `status`, `links` and, if needed, `note` in both languages. Check facts at the source (repo README, GitHub Releases) before writing them. Do not claim a release that has no release link.
Check that a release actually matches the app described: Aide's public v1.4.0 installer is the historical PyQt5 app, while the current source uses SwiftUI/AppKit. Keep that legacy release link `external` until a matching native installer is available. Explain which version an access link opens without exposing development-stage labels.

## Update screenshots and demos
Put images in `img/projects/` (JPEG or PNG; width and height are read at build time so layout does not jump) `cover` is the card image; `gallery` lists the page images, and the first one is the main media when there is no video. Use real captures of the real product. A demo video goes in `video/` with a `poster` image.

## Build and publish
```bash
python3 build.py && python3 check.py
git add -A && git commit -m "..." && git push
```
Pushing to `main` runs `.github/workflows/pages.yml`: build, fail on stale generated files, run `check.py`, deploy to Pages. Preview locally with `python3 -m http.server` (the 404 page uses the deployed `/LINTHESIS/` path).

## One-click GitHub sync

Run `python3 sync_github.py --publish --wait`, or double-click `同步个人主页.command` on macOS. The launcher adds Homebrew to PATH and runs from this repository, so it works independently of the terminal's current folder. Requirements: Python 3.9+, Git and existing GitHub push access. `gh` is optional for discovery; when installed it uses its existing sign-in, otherwise public REST requests need no token. No model API, secrets file or recurring schedule is needed.

- `--dry-run`: fetch and show the automatic entries without changing files.
- No flags: refresh `data/github-projects.json`, build both languages and check links locally.
- `--publish --wait`: require a clean `main` with the configured GitHub origin, fast-forward from the remote, synchronize, build, check, commit only the generated snapshot/home/Lab files, push and wait for the matching Pages run. Local unpublished commits or unrelated edits stop publication. If push or deployment fails, the command exits with an error instead of claiming the site is live.
- Configure `data/github-sync.json`: `owner`, `publish_repository`, `since` (creation date cutoff, currently 2026-11-22), `exclude` (repository names), and optional `overrides` keyed by lowercase repository name. Each override can supply `name`, `zh`, `en` for bilingual display. Repositories are fetched in creation order with pagination; there is no permanent 'seen' cursor, so an empty repository can be picked up later when it gains content.
- Only public, owned, non-fork, non-archived repositories with content are eligible. Failures fetching GitHub abort before writing. Managed entries no longer in the eligible public list disappear on the next successful sync.
- Existing Works, Books, Writing and Lab links are recognized by repository or GitHub Pages URL, ignoring case and trailing slashes. Already represented projects are skipped. The build repeats deduplication so promoting an automatic entry to a full project immediately takes precedence.
- New entries appear first in Lab, with the first `home.lab_count` also shown on the homepage. Curated project order, screenshots, and handwritten bilingual content are preserved. Automatic entries use the public GitHub description in its original language; without a description, use a neutral localized link description. Add a description in GitHub's About box, or override both languages here. Automatic discovery does not invent feature lists, translate with a model, capture screenshots or promote entries to Selected work; full project pages still follow the editorial workflow above.
- `data/github-projects.json` is generated; edit the config or curated content instead. It has no run timestamp, so repeating an unchanged sync produces no extra commit. Build/check failure restores the previous snapshot and rebuilds it; nothing is pushed.

Example bilingual override:

```json
"overrides": {
  "my-new-app": {"name": "My New App", "zh": "简短的中文介绍。", "en": "A short English description."}
}
```

Run synchronization regression tests with `python3 -m unittest discover -s tests -v`. The Pages workflow runs them before build verification.
