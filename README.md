# GramDrive

A self-hosted, Drive-like file manager where **Telegram stores the file
bytes**. Uploads are sent as documents to a Telegram bot you own (your own
chat, or a private channel the bot administers); this server keeps only a
small index — folder tree, names, and Telegram file ids — in SQLite.

No third-party packages: Python 3.9+ standard library only.

## Local Server

To run the project locally, follow the steps below.

1. Clone the repository.

```sh
git clone https://github.com/The-DivyamAgarwal/gramdrive.git
cd gramdrive
```

2. There is nothing to install and no `.env` file to create: GramDrive
   is Python 3.9+ standard library only, with no third-party
   dependencies. Your Telegram bot token is entered in the setup wizard
   in your browser, not in a config file.

3. Start the server.

```sh
python3 app.py          # http://localhost:8080
```

You can use any web hosting tool or run the server locally. The same
works from the release zip: unzip it and run `python3 app.py` in the
folder. To verify your copy, run the test suite (real server against
local mocks, no network or Telegram account needed):

```sh
python3 -m unittest discover -s tests -v
```

## Project layout

```
app.py                  Python backend (stdlib only): API, Telegram
                        storage, backup/restore, addons, auto-update
templates/index.html    main app shell
templates/opener.html    bundled File openers shell
templates/share.html    public share-link page
static/style.css        main app styles
static/app.js           main app logic
static/opener.css/.js    File openers styles/logic
static/share.css/.js    share page styles/logic
tests/test_app.py       end-to-end tests (mock Telegram)
sheets-sync.txt         paste your Google Sheets sync link here
                        (see below); read on every startup
```

Environment variables: `PORT` (default `8080`), `DATA_DIR` (default
`./data`), `TELEGRAM_API_BASE` (default `https://api.telegram.org`),
`MAX_UPLOAD_BYTES` (default 2 GB), `CHUNK_BYTES` (default 19 MB),
`BACKUP_DEBOUNCE_SECONDS` (default 15), `TRASH_RETENTION_DAYS`
(default 30), `SHEETS_SYNC_FILE` (default `./sheets-sync.txt`).

Put it behind HTTPS (any reverse proxy) before exposing it beyond your
own machine.

## First-run setup

1. Open the site and create a username and password, and enter your
   numeric Telegram user id (message `@userinfobot` to see it).
2. In Telegram, message `@BotFather`, send `/newbot`, and follow the
   prompts to create a new bot.
3. Open your new bot and press **Start** so it can message you.
4. Paste the bot token into the setup form. Optionally add a private
   channel id (`-100...`) where the bot is an admin, to store files
   there instead of your own chat.

Setup verifies the token with Telegram before finishing.

> **Keep your bot token and user id secret.** Anyone with your bot
> token can control your bot and reach your files. Never share them,
> commit them to GitHub, or paste them into websites you do not run.

The user is solely responsible for all content stored, shared, or
transmitted through their own GramDrive instance, including ensuring
they hold the necessary rights to that content and that their use
complies with applicable law and Telegram's Terms of Service.

## Features

- Folders: create, navigate with breadcrumbs, rename, move, delete
  (recursive).
- Files: upload (multiple at once), folder upload via picker or
  drag-and-drop with structure preserved and progress shown, download
  (streamed back from Telegram), rename, move, delete to a 30-day
  trash bin. Files above the Bot API caps are chunked automatically
  (see below).
- Search across all folders, with optional OCR/content search inside
  text, PDFs and (with `tesseract` installed) photos.
- Inline preview for images, video/audio with seeking, PDF and
  text/code; sidecar `.srt`/`.vtt` subtitles in the video player.
- Share links with expiry, optional password, view or edit
  permission; duplicate finder; storage dashboard by file type;
  zip extract; audit log.
- Addons: WebDAV for rclone/Nextcloud/Kodi/GNOME Files, Jellyfin
  STRM pack, Plex/Kodi library, Immich photos route, Google Drive /
  OneDrive import, and Document Opener/Video Opener/PDF Opener/Spreadsheet Opener/
  PPT Opener web integration with presence, comments and version
  history — see [Addon setup guides](#addon-setup-guides).
- Dark/light mode toggle in the header; preference persisted, OS preference used by default.
- Settings: change username, user id, channel id, bot token or password.
  Editing requires re-entering your current password; the bot token is
  stored server-side only and is never sent to the browser.
- Passwords are hashed with PBKDF2-HMAC-SHA256; sessions are signed,
  HttpOnly cookies.

## Limits

Telegram Bot API limits apply per message: bots can upload up to
50 MB and download up to 20 MB through the standard Bot API.
GramDrive chunks larger files into pieces under those caps and joins
them on open/download, so big files work without extra setup (the
server holds the file in memory while splitting/joining). A
self-hosted Bot API server also works; point `TELEGRAM_API_BASE`
at it.

## Tests

```sh
python3 -m unittest discover -s tests -v
```

Tests run the real server against local mocks of the Telegram Bot
API and the Google Drive / OneDrive APIs, covering setup, auth, OTP,
folder upload, sharing (including no-id-leak checks), backup/restore,
preview/range, chunking, trash, duplicates, WebDAV, addons, import,
Opener open/save-back, comments, presence and version restore.

## Legal and fair use

GramDrive is an independent, self-hosted project. It is not affiliated
with, endorsed by, or sponsored by Telegram, Google, or any other
service it can connect to; those names and trademarks belong to their
owners and are used here only to describe compatibility.

You run GramDrive on your own server, with your own bot and your own
accounts, and you are responsible for what you store and share with it.
Only store and share files you have the right to use, and respect the
terms of service of Telegram and any other provider you connect —
including their limits on file size, storage, and automated use.
Using GramDrive to infringe copyright, distribute unlawful content, or
abuse a provider's service is not a supported use, and the authors are
not liable for how a self-hosted copy is operated. GramDrive is
provided "as is", without warranty, as stated in the licence below.

## Credits and trademarks

GramDrive mentions and interoperates with other projects so your files
can reach the apps you already use. Full credit to their authors —
GramDrive bundles none of their code, and each one is installed and run
separately under its own licence:

- [Telegram](https://telegram.org) — stores the file bytes, via the
  Bot API.
- [Jellyfin](https://jellyfin.org) — media server; GramDrive can export
  a STRM library for it.
- [Plex](https://www.plex.tv) — media server, reached through an
  rclone mount.
- [Kodi](https://kodi.tv) — media centre; can browse the WebDAV route
  and playlist.
- [Immich](https://immich.app) — photo server; GramDrive can embed and
  query your own Immich instance.
- [Nextcloud](https://nextcloud.com) — can mount GramDrive as external
  storage over WebDAV.
- [rclone](https://rclone.org) — mounts GramDrive's WebDAV route as a
  local drive.
- [GNOME Files](https://apps.gnome.org/Nautilus/) — can browse
  GramDrive over WebDAV.

All product names, logos and trademarks above belong to their
respective owners. GramDrive is an independent project and is not
affiliated with, endorsed by, or sponsored by any of them; the names
are used only to describe compatibility.

## Licence

© 2026–2027 Divyam Agarwal. Licensed under AGPL-3.0 — see [LICENSE](LICENSE). If you run a modified version over a network, AGPL-3.0 requires offering its source to users of that service. Versions up to 1.0.1 were released under MIT and stay MIT.

## Index backup

No schedule to wait for: whenever a file or folder is uploaded, renamed,
moved or deleted, and whenever the password or settings change, a fresh backup of the folder structure - with each file's
Telegram message link/address (chat id, message id, file id) - is
automatically sent to Telegram as a JSON document and pinned there. It is
debounced (15 seconds after the last change, `BACKUP_DEBOUNCE_SECONDS`), so
uploading a whole folder produces one backup, not one per file. Automatic
backup can be turned off in Settings, which also has "Back up index now"
and a manual restore option: pick a backup file, enter your password, and
the index is rebuilt from it.

On server restart and on every login, the server checks the last backup
message the bot sent (the pinned message; the Bot API cannot read chat
history, so pinning is how it is found again even if the database is lost).
If the index is missing, or the backup is newer than every local change,
the index is restored from it automatically. If local changes are newer
than the last backup, a fresh backup is sent instead. Note: pinning needs
the bot to be allowed to pin in that chat (admin in a channel); if pinning
is unavailable, the server falls back to the last backup file id recorded
in its database, and manual restore from the backup document still works. Backups carry the hashed
password (PBKDF2-HMAC-SHA256, 200k rounds, salted - never the plain
password, never the bot token) so a rebuilt server keeps the same login;
restoring a backup restores that login too. Because the hash is in the
backup, keep backups private and use a strong password.

Forgot your password? The sign-in page has a "Forgot password?" button: a
6-digit code is sent to your Telegram account via your bot (extra
verification - only the account holder can reset), valid 10 minutes, max 5
attempts, one code per minute. Resetting signs out every existing session.

## Sharing

Any file or folder can be shared with a public link (Share button): an
opaque token URL with optional expiry (days, 0 = never) and optional
password. Recipients need no account; links are view/download by default, or
edit if you choose that when creating the share. The server
proxy-streams downloads itself - the shared page and responses contain no
chat id, user id, bot token, Telegram file/message ids or Telegram URLs, so
inspecting the page reveals nothing about the underlying bot or chats.
Shared links can be reviewed and revoked in Settings.

## Preview

Files open in the browser instead of only downloading: click a file (or its
Preview button) for images, video and audio (with seeking via HTTP range
streaming), PDF, and text/code. Share pages get a Preview button beside
Download, with the same no-ids-exposed proxying as shared downloads. HTML
and other text/code previews are served as plain text with a sandboxed
content-security policy, so a previewed file cannot run script in the
GramDrive origin. Note the Bot API itself has no range support: the server
fetches the file from Telegram once, caches it briefly in memory (64 MB
cap), and serves ranges from there.

## Telegram OTP

Wherever the password is required, a Telegram one-time code works instead:
log in with "Login with Telegram OTP", or use the OTP field in Settings to
save settings or restore a backup. The 6-digit code is sent by your own bot
to your configured user id, is hashed server-side, expires in 10 minutes,
allows 5 attempts, can be requested once a minute, works once, and is
scoped to one purpose — a login code cannot be replayed for a settings
change. The password option always remains.

## Big files, trash, thumbnails, storage, zip, audit log

- **Chunked upload**: files above 19 MB are split into chunks under the
  Bot API caps and saved to Telegram in the background after upload,
  with an uploading progress bar. Opening, previewing (with range
  seeking), downloading and shared downloads join the chunks back
  together server-side; no Telegram ids are exposed. Honest bound: the
  server holds the file in memory while splitting/joining, so very
  large files need server RAM to match (default upload cap 2 GB,
  `MAX_UPLOAD_BYTES`; chunk size `CHUNK_BYTES`).
- **Trash**: Delete moves items to Trash. Restore them, delete forever
  (also removes the Telegram messages/chunks), or empty the trash.
- **Thumbnails**: image and video thumbnails in list and grid views,
  rendered in the browser from the preview stream (video first frame).
  No server transcoding.
- **Storage dashboard**: total used plus counts/sizes for video,
  photos, documents, music and other, in Settings and on the drive.
- **Zip extract**: Extract button on .zip files unpacks into a folder,
  preserving structure. Zip-slip paths are rejected; limits are 500
  files / 500 MB expanded.
- **Audit log**: login (and failures), upload, download, share
  create/revoke/download, trash/restore/permanent delete, extract,
  settings and restore events, viewable in Settings. No passwords,
  codes, tokens or Telegram ids are logged.
- **Shared folders** open in a Drive-style interface: breadcrumbs into
  subfolders, list/grid toggle, thumbnails, preview/download. Expiry
  and password shares work as before.

## Duplicate finder and 30-day trash

The Duplicates button scans by content hash (SHA-256 stored on upload;
older same-size files are hashed on demand and the hash kept). Groups
show every copy with its path, size and wasted space; the oldest copy
is kept and extras are pre-selected for deletion to trash. Trash is a
30-day bin (`TRASH_RETENTION_DAYS`): items show days left and are
permanently purged after that, checked on login and when trash opens.

## Addons

rclone, Nextcloud, Kodi, Plex, Immich and OCR search connect through
addon routes — see [Addon setup guides](#addon-setup-guides). In short: WebDAV at `/dav/`
(username + password) for rclone/Nextcloud external storage/Kodi,
`/addons/library` + `/addons/playlist.m3u` for Plex/Kodi,
`/addons/photos` for Immich, and OCR/content search beside the search
box (image OCR needs `tesseract` on the server).

The sidebar has Home, My Drive, Immich (all photos/videos), My
Devices (logins + per-device uploads), Shared with me, Recents,
Starred, Trash, Addons and Backup; folders carry an Immich sync
toggle and a Make MCP server button (folder MCP link for
AI clients). Jellyfin setup creates Movies and Shows folders.
Jellyfin connects via addon token + STRM pack or mount, sidecar
`.srt`/`.vtt` subtitles play in the preview player, and Google
Drive / OneDrive / Dropbox import uses your own OAuth token (never stored) —
see [Addon setup guides](#addon-setup-guides).

## Addon setup guides

Core stays light: one WebDAV surface plus small addon routes connect
GramDrive to the usual self-hosted apps. All addon routes use your
GramDrive username + password (HTTP Basic auth) or a logged-in session.

### rclone (WebDAV)

```
rclone config create gramdrive webdav \
  url=http://YOUR-SERVER:8080/dav/ vendor=other \
  user=YOUR-USERNAME pass=YOUR-PASSWORD
rclone ls gramdrive:
rclone mount gramdrive: ~/gramdrive-mount
```

WebDAV supports PROPFIND/GET/PUT/MKCOL/DELETE/MOVE. Deletes go to the
30-day trash. Chunked big files stream joined, with range support.

### Nextcloud

Settings -> Administration -> External storage -> add **WebDAV**:
URL `http://YOUR-SERVER:8080/dav/`, your GramDrive username/password.
GramDrive folders then appear inside Nextcloud Files and sync through
Nextcloud clients. (Nextcloud itself must be installed separately.)

### Kodi

Add a video/music source: protocol **WebDAV**, server
`YOUR-SERVER`, port `8080`, path `dav/`, your username/password.
Or open `http://YOUR-SERVER:8080/addons/playlist.m3u` as a playlist.
Range streaming works, including joined chunks.

### Plex

Plex has no WebDAV client, so mount GramDrive first and point a Plex
library at the mount:

```
rclone mount gramdrive: ~/gramdrive-mount --vfs-cache-mode full
```

Then add `~/gramdrive-mount` as a Movies/TV/Music library folder in
Plex. `GET /addons/library` lists media with stream paths.
(Plex Media Server must be installed separately.)

### Immich

Immich has no WebDAV client either; use an external library over a
mount:

```
rclone mount gramdrive: ~/gramdrive-mount --vfs-cache-mode full
```

In Immich: Administration -> External Libraries -> add
`~/gramdrive-mount` (or a photos subfolder). `GET /addons/photos`
lists photos with stream paths for import scripts. (Immich must be
installed separately.)

### OCR search

Tick **OCR / content search** beside the search box (or
`GET /api/search?q=...&ocr=1`). Text/code files and PDF text are
indexed on upload and zip extract. Photos and scanned PDFs are OCR'd
when `tesseract` is installed on the server
(`apt install tesseract-ocr`); without it, image OCR is skipped and
`/addons` reports `tesseract_installed: false`.

### Addon index

`GET /addons` (logged in) returns the machine-readable addon list.

### Jellyfin

Settings -> **Generate addon token** (password/OTP gated, shown once,
stored hashed; a new one revokes the old). Use it as the password with
your username on `/dav/`, or as a Bearer token. Two ways in:

1. **STRM pack (simplest):** download `/addons/jellyfin.zip`, unzip
   into a folder, add that folder as a Jellyfin Movies/TV library.
   Each video is a `.strm` file pointing at its `/dav/` stream URL
   (range streaming, joined chunks), with sidecar `.srt`/`.vtt`
   subtitles included beside it. Edit the host in the .strm files if
   Jellyfin reaches GramDrive at a different address, and give
   Jellyfin the username + addon token if it asks for credentials.
2. **Mount:** `rclone mount` the WebDAV (read-only flag if you like)
   and point a Jellyfin library at the mount.

Jellyfin itself must be installed separately.

### Subtitles

Put `movie.srt` or `movie.vtt` beside `movie.mp4` (same folder, same
base name). The web preview player loads it automatically (SRT is
converted to WebVTT on the fly), and the Jellyfin STRM pack includes
it. Embedded subtitle tracks inside MKV files are not extracted.

### Import from Google Drive / OneDrive

Settings -> **Import from Google Drive / OneDrive**. Paste your own
OAuth access token; it is used for that import only and never stored.

- Google Drive: open the OAuth 2.0 Playground, authorize the
  `drive.readonly` scope with your account, exchange for an access
  token, paste it, list files, tick, import. (For regular use, create
  your own Google Cloud OAuth client so tokens are yours alone.)
- OneDrive: open Microsoft Graph Explorer, sign in, copy the access
  token, paste it, list, import.

Imported files land in an `Imported/` folder, chunked above limits
like normal uploads. Access tokens expire in about an hour; paste a
fresh one per import session. Google-native Docs/Sheets export is not
supported yet — download those as files first, or export them in Drive.

### Opener web apps + realtime collaboration

Settings -> **Opener web apps**: paste the web URLs for Document Opener
(docs), Video Opener (video), PDF Opener (PDF), Spreadsheet Opener (sheets) and
PPT Opener (presentations). Matching files get an **Open in …**
button that launches the web app with signed, expiring links:
`?file=` (stream, range, joined chunks, CORS enabled), `?save=`
(PUT/POST the edited bytes back — chunked above limits, previous
content kept as a version), `?name=`, `?comments=` and `?presence=`.
No Telegram ids are exposed.

Collaboration endpoints the File openers call with those links:
presence heartbeat with live cursor (`POST ?presence=` link,
`GET` returns who is active), comments (`GET`/`POST ?comments=`
link, resolve via GramDrive), version history (last 20 saves kept,
list/restore in GramDrive), and share links can be view-only or
edit (chosen when creating the share). Honest bound: GramDrive
provides presence/comments/versions/permissions and save-back; the
live co-editing itself (operational transform / CRDT) must be
implemented in the Opener web apps using these endpoints — a Opener
app that ignores `file`/`save`/`comments`/`presence` params will
just open normally without the document.

### Sidebar, Immich sync, folder MCP servers, devices

The drive has a sidebar: big **New** button, Home, My Drive, Immich
(all photos and videos), My Devices (where you are logged in and what
each device uploaded), Shared with me, Recents, Starred, Trash,
Addons, and Backup (import from Google Drive, OneDrive or Dropbox
with your own access token, never stored). Theme and pill buttons
follow divyam-agarwal.vercel.app (near-black, emerald accent).

Each folder row has an **Immich sync** toggle (both / photos /
videos / off) controlling what the Immich addon route exposes for
that folder, and a **Make MCP server** button: choose **Readable** (the default) or
**Writeable**, and it creates a shareable link (`/mcp/<token>`, copy
button included) to give to an AI client. The link is an MCP server
over HTTP JSON-RPC scoped to that folder. Read tools: `list_files`,
`list_tree`, `read_file` (text, 512 KB cap), `search_files`.
Writeable links also get write tools, paths relative to
the folder with no escape outside it: `create_folder`,
`upload_file` (small files, 1 MB cap, text or base64; replacing
keeps the old content as a version), `rename`, `move`, `trash`
(recoverable from Trash — there is no permanent delete over MCP),
`create_share` and `revoke_share`; readable links reject every
write tool server-side. Every MCP write is audit-logged. Anyone with
the link gets the access you chose inside that folder — treat it like
a share link and revoke it when done. Links created before this
choice existed stay readable.

Jellyfin setup (Addons page) creates **Movies** and **Shows**
folders for your library.

Bundled File openers need no setup; external Opener URLs are optional.

## Automatic updates

On by default (Settings toggle to turn off). On startup GramDrive
checks the latest GitHub release of `The-DivyamAgarwal/gramdrive`
(`UPDATE_REPO` / `UPDATE_API_BASE` env to override). When a newer
version exists it backs up the database and current `app.py`,
`templates/` and `static/` to `data/backups/<timestamp>/`,
syntax-checks and installs the new tree, then restarts; database migrations run on the next start
and files/settings/login stay intact. A failed update rolls back to
the backed-up code. Releases should attach a `gramdrive.zip` asset
(or the source zipball is used). Settings also has a manual
"Check for updates now" button.

## Immich section

Timeline (grouped by month, EXIF date/GPS read from JPEGs on upload),
Albums (folders with media), Favourites, People, Pets and Places tabs,
with search across people, pets, places and filenames. People/pets are
tagged manually — automatic face/pet recognition needs an ML model and
is not bundled. GPS locations link to OpenStreetMap. Log out lives in
Settings; the top search bar is centred and broad.

All dialogs are in-site styled modals (no browser prompt/alert/confirm).
Hovering + New shows Add file / Add folder / New folder.

Import also supports Box and pCloud with your own access token; the
import pages explain how to get a token for each provider. MEGA and
iCloud have no simple access-token API (see Addons for rclone route).

Setup ends with a guided overlay tour (spotlight + arrows + Skip tour).

File openers are bundled: Document Opener/Video Opener/PDF Opener/Spreadsheet Opener/
PPT Opener open inside GramDrive with no URL setup. Document Opener edits docx
paragraph text and saves a fresh .docx; Spreadsheet Opener edits CSV (add/delete
rows and columns); Video Opener is a player with speed/loop/volume controls
and PDF Opener a zoomable viewer, both with comments/presence; PPT Opener
shows editable slide cards and saves edited text beside the presentation.
Other binary formats (xlsx, ppt, pdf, media) are view-only in the bundled
editors: saving text over them would corrupt the original, so GramDrive
refuses and says so.

## Google Sheets index backup (optional, recommended)

Skip the pinned-message restore hassle: mirror the index backup to your
own Google Sheet. GramDrive writes it there on every change, and a fresh
signup (or Settings → Restore from Google Sheet) reads it straight back.

1. Create a Google Sheet. Open **Extensions → Apps Script**, replace the
   code with:

   ```js
   const CHUNK = 45000;
   function doPost(e) {
     const data = JSON.parse(e.postData.contents);
     const sheet = SpreadsheetApp.getActiveSpreadsheet().getSheets()[0];
     sheet.clear();
     const text = data.backup;
     const rows = [];
     for (let i = 0; i < text.length; i += CHUNK)
       rows.push([text.slice(i, i + CHUNK)]);
     sheet.getRange(1, 1, rows.length, 1).setValues(rows);
     return ContentService.createTextOutput('{"ok":true}')
       .setMimeType(ContentService.MimeType.JSON);
   }
   function doGet() {
     const sheet = SpreadsheetApp.getActiveSpreadsheet().getSheets()[0];
     const values = sheet.getDataRange().getValues();
     const text = values.map(r => r[0]).join('');
     return ContentService.createTextOutput(
       JSON.stringify({backup: text}))
       .setMimeType(ContentService.MimeType.JSON);
   }
   ```

2. **Deploy → New deployment → Web app**: execute as *you*, access
   *Anyone with the link*. Copy the `/exec` URL.
3. Paste that URL during GramDrive signup (or later in
   Settings → Backup & updates). Only the URL is stored — no Google
   password or credentials. Anyone with the URL can read/write that
   sheet's backup, so keep it private; the backup contains the hashed
   password (never the plain password or bot token).

### The link lives in `sheets-sync.txt`

So a restart or a move to a new server never loses sync, the link is
kept in a plain text file, **`sheets-sync.txt`**, next to `app.py`:

- Paste the `/exec` URL on its own line in that file and restart
  GramDrive — it reads the file on startup and starts syncing. Lines
  starting with `#` are ignored, and `sheets_url=<url>` works too.
- Moving servers? Carry the GramDrive folder (or just
  `sheets-sync.txt`) over. On a fresh install the signup form already
  shows the link loaded from the file, and finishing signup restores
  your index from the Sheet — no re-typing, no trouble.
- Saving or clearing the link in signup or Settings writes the same
  change back to `sheets-sync.txt`, so the file and Settings never
  disagree. If both are set, the file wins.
- Auto-update never touches `sheets-sync.txt`.
- Keep the filled-in file private, like the link itself. It is listed
  in `.gitignore` so it is not committed by accident; GramDrive
  recreates the blank template on startup if the file is missing.
