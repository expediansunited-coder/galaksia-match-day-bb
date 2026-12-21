# ============================================================
# Basketball Match Day + Line Up Design Test
# Galaksia Praha 23
# DESIGN TEST ONLY - NO POSTING / NO STATUS UPDATE
# ============================================================

import io
import os
import re
import json
import time
import random
import unicodedata
import argparse
import requests
from urllib.parse import quote
from datetime import datetime

import gspread
import torch
from torchvision import transforms
from transformers import AutoModelForImageSegmentation

from oauth2client.service_account import ServiceAccountCredentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageOps

try:
    from pillow_heif import register_heif_opener, read_heif
    register_heif_opener()
except Exception as e:
    read_heif = None
    print("  [heic] pillow-heif not available: %s" % e)


# ============================================================
# CONFIG
# ============================================================

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

CREDENTIALS_FILE = os.path.join(SCRIPT_DIR, "credentials.json")

OUTPUT_DIR = os.path.join(SCRIPT_DIR, "output")
META_CONFIG_FILE = os.path.join(SCRIPT_DIR, "meta_config.json")

GITHUB_REPO_RAW_BASE = "https://raw.githubusercontent.com/expediansunited-coder/galaksia-match-day-bb/main"
GRAPH = "https://graph.facebook.com/v20.0"

# Sheets
LINEUPS_SHEET_ID = "1T_Sc_t6n5E_tKpnDEjzd4-6th1T-kHexK-bGezxnZ30"
FIXTURES_SHEET_ID = "1j6ZN3N8aXnB9vKFdWeXhY-fyo8aH1JlmhWZWHwzgu-E"
FIXTURES_LEAGUECUP_TAB = "League & Cup Fixtures"

NUMBERS_SHEET_ID = "1AOHk58LP2RV4RK5M8HdYhMPbS0Ue5QQWK2OJWwlCCig"

# Teams
OUR_TEAMS = ("BB A", "BB B")

# Lineup columns:
# A Timestamp | B Match Date | C Starters | D Subs | E Captain | F Main Coach | G Assistants | H Status | I MD Picture
COL_MATCH_DATE = 1
COL_STARTERS = 2
COL_SUBS = 3
COL_CAPTAIN = 4
COL_MAIN_COACH = 5
COL_ASSISTANTS = 6
COL_STATUS = 7
COL_MD_PICTURE = 8

# Fixture tab columns:
# Date(0) Time(1) Home Team(2) Away Team(3) Location(4) Match Type(5) Round(6) Status(7)
FIX_COL_DATE = 0
FIX_COL_TIME = 1
FIX_COL_HOME = 2
FIX_COL_AWAY = 3
FIX_COL_LOCATION = 4
FIX_COL_MTYPE = 5
FIX_COL_ROUND = 6

# Assets
MATCHDAY_ASSETS_FOLDER_ID = "1-MAJwpIAjQvzXQdsPdqmkX4NGrM8YFt5"
LINEUP_ASSETS_FOLDER_ID = "17OsMMjFXDODPgLaf3OmK8t8UEoUVrKE_"
LOGOS_FOLDER_ID = "19NNyf1trl1LoA7Tth7PFMbRAv65oXeeR"

# Same player photo source as TOTS
PLAYER_PHOTOS_ROOT_FOLDER_ID = "1xyUCnKlA_AQUU2g99y8D4jb2Yr4MOd1s"

MATCHDAY_BG_BY_TEAM = {
    "BB A": "BB A Match Day.png",
    "BB B": "BB B Match Day.png",
}
MATCHDAY_FRONT_LAYER_NAME = "BB Match Day.png"

LINEUP_BG_NAME = "Line Up.png"

FONT_HORTA = "horta.otf"
FONT_BENEDICT = "Benedict Regular.otf"
FONT_LEAGUE_SPARTAN = "LeagueSpartan-Bold.otf"

# Output size from your basketball examples
CANVAS_W = 768
CANVAS_H = 960
STORY_W = 1080
STORY_H = 1920

# Partners / labels
TEAM_SHORT = {
    "BB A": "A",
    "BB B": "B",
}

TEAM_DISPLAY = {
    "BB A": "GP23 A",
    "BB B": "GP23 B",
}

TEAM_LABEL = {
    "BB A": "A TEAM",
    "BB B": "B TEAM",
}

TEAM_PARTNER_IG = {
    "BB A": "@czechwise_official",
    "BB B": "@teflworldwideprague",
}

TEAM_PARTNER_NAME = {
    "BB A": "CZECHWISE",
    "BB B": "TEFL WORLDWIDE PRAGUE",
}

TEAM_COMPETITION_CZ = {
    "BB A": "2. TŘÍDA A",
    "BB B": "3. TŘÍDA B",
}

TEAM_COMPETITION_EN = {
    "BB A": "2nd Class A",
    "BB B": "3rd Class B",
}

TEAM_HASHTAG = {
    "BB A": "GalaksiaA",
    "BB B": "GalaksiaB",
}

# Design test date override.
# None = today.
# Or set "12/11/2026" for testing.
TEST_DATE = None

RECENT_ROWS = 6

WHITE = (255, 255, 255, 255)
BLACK = (0, 0, 0, 255)
GREEN = (58, 205, 88, 255)

def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--generate-only", action="store_true")
    p.add_argument("--post-only", action="store_true")
    return p.parse_args()


def github_raw_url(path):
    rel = os.path.relpath(path, SCRIPT_DIR).replace("\\", "/")
    return f"{GITHUB_REPO_RAW_BASE}/{quote(rel)}"


def wait_for_url(url, retries=8, delay=5):
    for attempt in range(retries):
        try:
            r = requests.get(url, timeout=20)
            if r.status_code == 200:
                return True
            print(f"    [url-wait] {url} returned {r.status_code}, retrying...")
        except Exception as e:
            print(f"    [url-wait] {url} failed: {e}")
        time.sleep(delay)
    return False

# ============================================================
# AUTH
# ============================================================

def get_creds():
    scope = [
        "https://spreadsheets.google.com/feeds",
        "https://www.googleapis.com/auth/drive",
    ]
    return ServiceAccountCredentials.from_json_keyfile_name(CREDENTIALS_FILE, scope)


def get_gspread_client():
    return gspread.authorize(get_creds())


def get_drive_service():
    return build("drive", "v3", credentials=get_creds())

def load_meta_config():
    with open(META_CONFIG_FILE, "r", encoding="utf-8") as f:
        return json.load(f)

# ============================================================
# NORMALIZATION / BASIC HELPERS
# ============================================================

def _norm(s):
    if not s:
        return ""
    s = unicodedata.normalize("NFKD", str(s))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.lower()
    return re.sub(r"[^a-z0-9]+", "", s)


def normalize_fuzzy(s):
    s = unicodedata.normalize("NFKD", str(s or ""))
    s = s.encode("ascii", "ignore").decode("ascii")
    s = s.lower()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return s.strip()


def _tokens(s):
    s = unicodedata.normalize("NFKD", str(s or ""))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.lower()
    return [t for t in re.split(r"[^a-z0-9]+", s) if t]


def strip_extension(filename):
    return os.path.splitext(filename)[0]


def clean_text(s):
    return re.sub(r"\s+", " ", str(s or "").replace("\xa0", " ")).strip()


def split_names(cell):
    if not cell:
        return []
    return [n.strip() for n in str(cell).split(",") if n.strip()]


def parse_date(value):
    s = str(value or "").strip()
    if not s:
        return None

    for fmt in ("%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue

    return None


def get_run_date():
    if TEST_DATE:
        d = parse_date(TEST_DATE)
        if not d:
            raise RuntimeError("Invalid TEST_DATE: %s" % TEST_DATE)
        return d
    return datetime.now().date()


def ordinal(n):
    if 10 <= n % 100 <= 20:
        suf = "TH"
    else:
        suf = {1: "ST", 2: "ND", 3: "RD"}.get(n % 10, "TH")
    return f"{n}{suf}"


def remove_accents_keep_text(s):
    s = unicodedata.normalize("NFKD", str(s or ""))
    return "".join(c for c in s if not unicodedata.combining(c))


def opponent_hashtag(opponent):
    text = remove_accents_keep_text(opponent)
    text = re.sub(r"[^A-Za-z0-9]+", "", text)
    return text or "Opponent"


# ============================================================
# DRIVE HELPERS
# ============================================================

def list_folder_files(drive, folder_id):
    out = []
    page_token = None

    while True:
        resp = drive.files().list(
            q=f"'{folder_id}' in parents and trashed = false",
            fields="nextPageToken, files(id,name,mimeType)",
            pageToken=page_token,
        ).execute()

        out.extend(resp.get("files", []))
        page_token = resp.get("nextPageToken")

        if not page_token:
            break

    return out


def list_children(drive, parent_id, only_folders=False, only_files=False):
    query = f"'{parent_id}' in parents and trashed = false"

    if only_folders:
        query += " and mimeType = 'application/vnd.google-apps.folder'"
    elif only_files:
        query += " and mimeType != 'application/vnd.google-apps.folder'"

    out = []
    page_token = None

    while True:
        resp = drive.files().list(
            q=query,
            fields="nextPageToken, files(id,name,mimeType)",
            pageToken=page_token,
        ).execute()

        out.extend(resp.get("files", []))
        page_token = resp.get("nextPageToken")

        if not page_token:
            break

    return out


def download_file_bytes(drive, file_id):
    request = drive.files().get_media(fileId=file_id)
    buf = io.BytesIO()
    downloader = MediaIoBaseDownload(buf, request)

    done = False
    while not done:
        status, done = downloader.next_chunk()

    return buf.getvalue()


def find_file_by_name(drive, folder_id, file_name):
    files = list_folder_files(drive, folder_id)
    target = _norm(strip_extension(file_name))

    for f in files:
        if _norm(strip_extension(f["name"])) == target:
            return f

    return None


def load_drive_image(drive, folder_id, file_name):
    f = find_file_by_name(drive, folder_id, file_name)
    if not f:
        raise RuntimeError(f'File "{file_name}" not found in folder {folder_id}')

    raw = download_file_bytes(drive, f["id"])
    img = Image.open(io.BytesIO(raw))
    img = ImageOps.exif_transpose(img)
    img.load()

    return img.convert("RGBA")

def make_black_background_transparent(img, threshold=8):
    img = img.convert("RGBA")
    px = img.load()
    w, h = img.size

    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]

            if a == 0:
                continue

            if r <= threshold and g <= threshold and b <= threshold:
                px[x, y] = (r, g, b, 0)

    return img

def find_file_in_folders(drive, file_name, folder_ids):
    target = _norm(strip_extension(file_name))

    for folder_id in folder_ids:
        files = list_folder_files(drive, folder_id)
        for f in files:
            if _norm(strip_extension(f["name"])) == target:
                return f

    return None


def download_font_to_file(drive, font_name):
    local_candidates = [
        os.path.join(SCRIPT_DIR, font_name),
        os.path.join(SCRIPT_DIR, "fonts", font_name),
    ]

    for p in local_candidates:
        if os.path.exists(p):
            print(f'  [font] {font_name}: {p}')
            return p

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    local_path = os.path.join(OUTPUT_DIR, "_" + re.sub(r"[^A-Za-z0-9]+", "_", font_name))

    if os.path.exists(local_path):
        print(f'  [font] {font_name}: {local_path}')
        return local_path

    f = find_file_in_folders(
        drive,
        font_name,
        [
            MATCHDAY_ASSETS_FOLDER_ID,
            LINEUP_ASSETS_FOLDER_ID,
            LOGOS_FOLDER_ID,
        ],
    )

    if not f:
        raise RuntimeError(f'Font "{font_name}" not found.')

    raw = download_file_bytes(drive, f["id"])

    with open(local_path, "wb") as out:
        out.write(raw)

    print(f'  [font] {font_name}: {local_path}')
    return local_path


def load_font_file(font_path, size):
    if font_path and os.path.exists(font_path):
        try:
            return ImageFont.truetype(font_path, size)
        except Exception:
            pass
    return ImageFont.load_default()


def load_raster_image_from_bytes(data, filename=""):
    name = (filename or "").lower()

    if name.endswith((".heic", ".heif")):
        if read_heif is None:
            raise RuntimeError("pillow-heif not available")
        heif = read_heif(data)
        img = Image.frombytes(heif.mode, heif.size, heif.data, "raw")
        return img.convert("RGBA")

    img = Image.open(io.BytesIO(data))
    img = ImageOps.exif_transpose(img)
    img.load()

    return img.convert("RGBA")


# ============================================================
# LOGO HELPERS
# ============================================================

def find_logo_file(logo_files, sheet_name):
    def try_match(name):
        target = _norm(name)

        if not target:
            return None

        for f in logo_files:
            if _norm(strip_extension(f["name"])) == target:
                return f

        tset = set(_tokens(name))

        best = None
        best_overlap = 0

        for f in logo_files:
            stem = strip_extension(f["name"])
            lset = set(_tokens(stem))

            if not lset:
                continue

            if tset == lset or tset <= lset or lset <= tset:
                return f

            overlap = len(tset & lset)

            if overlap > best_overlap:
                best_overlap = overlap
                best = f

        if best_overlap >= 1:
            return best

        return None

    f = try_match(sheet_name)

    if f:
        return f

    toks = _tokens(sheet_name)

    if toks and toks[-1] in ("a", "b", "c", "d", "vet", "vets"):
        f = try_match(" ".join(toks[:-1]))

        if f:
            return f

    return None


def remove_edge_background(img, tol=40):
    img = img.convert('RGBA')
    w, h = img.size
    px = img.load()

    corners = [px[0, 0], px[w - 1, 0], px[0, h - 1], px[w - 1, h - 1]]
    br = sum(c[0] for c in corners) // 4
    bg = sum(c[1] for c in corners) // 4
    bb = sum(c[2] for c in corners) // 4

    def close(c):
        return (
            abs(c[0] - br) <= tol and
            abs(c[1] - bg) <= tol and
            abs(c[2] - bb) <= tol
        )

    from collections import deque

    visited = bytearray(w * h)
    dq = deque()

    for x in range(w):
        dq.append((x, 0))
        dq.append((x, h - 1))

    for y in range(h):
        dq.append((0, y))
        dq.append((w - 1, y))

    while dq:
        x, y = dq.popleft()
        idx = y * w + x

        if visited[idx]:
            continue

        visited[idx] = 1
        c = px[x, y]

        if c[3] == 0 or close(c):
            px[x, y] = (c[0], c[1], c[2], 0)

            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx, ny = x + dx, y + dy

                if 0 <= nx < w and 0 <= ny < h and not visited[ny * w + nx]:
                    dq.append((nx, ny))

    cb = img.getbbox()
    return img.crop(cb) if cb else img


# ============================================================
# PLAYER PHOTOS - SAME SOURCE/LOGIC AS TOTS
# ============================================================

BIR_DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
_BIR_MODEL = None

_BIR_TRANSFORM = transforms.Compose([
    transforms.Resize((1024, 1024)),
    transforms.ToTensor(),
    transforms.Normalize(
        [0.485, 0.456, 0.406],
        [0.229, 0.224, 0.225],
    ),
])


def get_birefnet_model():
    global _BIR_MODEL

    if _BIR_MODEL is None:
        print(f"Loading BiRefNet on {BIR_DEVICE}...")

        _BIR_MODEL = AutoModelForImageSegmentation.from_pretrained(
            "ZhengPeng7/BiRefNet",
            trust_remote_code=True,
        )

        _BIR_MODEL = _BIR_MODEL.to(BIR_DEVICE)
        _BIR_MODEL = _BIR_MODEL.float()
        _BIR_MODEL.eval()

    return _BIR_MODEL


def remove_bg_birefnet_from_image(image):
    image = image.convert("RGB")
    original_size = image.size

    model = get_birefnet_model()

    input_tensor = _BIR_TRANSFORM(image).unsqueeze(0)
    input_tensor = input_tensor.to(device=BIR_DEVICE, dtype=torch.float32)

    with torch.no_grad():
        pred = model(input_tensor)[-1].sigmoid().detach().cpu()[0].squeeze()

    mask = transforms.ToPILImage()(pred.float())
    mask = mask.resize(original_size, Image.LANCZOS)

    out = image.convert("RGBA")
    out.putalpha(mask)

    return out


def crop_to_content(img):
    img = img.convert("RGBA")
    bbox = img.getbbox()
    return img.crop(bbox) if bbox else img


_PLAYER_FOLDERS_CACHE = None


def get_player_folders(drive):
    global _PLAYER_FOLDERS_CACHE

    if _PLAYER_FOLDERS_CACHE is None:
        _PLAYER_FOLDERS_CACHE = list_children(
            drive,
            PLAYER_PHOTOS_ROOT_FOLDER_ID,
            only_folders=True,
        )

    return _PLAYER_FOLDERS_CACHE


def find_player_folder_id(drive, player_name):
    target = _norm(player_name)

    if not target:
        return None

    def base_norm(folder_name):
        stripped = re.sub(r"\s*\([^)]*\)\s*$", "", folder_name)
        return _norm(stripped)

    folders = get_player_folders(drive)

    for f in folders:
        if base_norm(f["name"]) == target:
            return f["id"]

    for f in folders:
        if _norm(f["name"]) == target:
            return f["id"]

    for f in folders:
        fb = base_norm(f["name"])
        if fb.startswith(target) or target.startswith(fb) or target in fb or fb in target:
            return f["id"]

    return None


def get_player_photo_by_base(drive, player_name, photo_base="front"):
    folder_id = find_player_folder_id(drive, player_name)

    if not folder_id:
        print(f'    [photo] "{player_name}": NO FOLDER matched')
        return None

    files = list_folder_files(drive, folder_id)

    matches = [
        f for f in files
        if _norm(strip_extension(f["name"])) == _norm(photo_base)
    ]

    if not matches:
        print(f'    [photo] "{player_name}": no "{photo_base}" image')
        return None

    random.shuffle(matches)

    for choice in matches:
        try:
            raw = download_file_bytes(drive, choice["id"])
            photo = load_raster_image_from_bytes(raw, filename=choice["name"])
            photo = remove_bg_birefnet_from_image(photo)
            photo = crop_to_content(photo)

            if photo_base == "front":
                w, h = photo.size
                photo = photo.crop((0, 0, w, int(h * 7 / 12)))
                photo = crop_to_content(photo)

            print(f'    [photo] "{player_name}": used {choice["name"]}')
            return photo
        except Exception as e:
            print(f'    [photo] "{player_name}": skip {choice.get("name", "?")} ({e})')

    return None


def pick_player_with_photo(drive, players, recent_names, exclude=None, photo_base="front"):
    exclude_norm = set(_norm(n) for n in (exclude or []) if n)
    recent_norm = [_norm(n) for n in recent_names if n]

    preferred = [
        p for p in players
        if _norm(p) not in recent_norm and _norm(p) not in exclude_norm
    ]

    random.shuffle(preferred)

    for p in preferred:
        photo = get_player_photo_by_base(drive, p, photo_base=photo_base)
        if photo is not None:
            return p, photo

    for rn in recent_names:
        for p in players:
            if _norm(p) == _norm(rn) and _norm(p) not in exclude_norm:
                photo = get_player_photo_by_base(drive, p, photo_base=photo_base)
                if photo is not None:
                    return p, photo

    fallback = [p for p in players if _norm(p) not in exclude_norm]
    random.shuffle(fallback)

    for p in fallback:
        photo = get_player_photo_by_base(drive, p, photo_base=photo_base)
        if photo is not None:
            return p, photo

    return None, None


# ============================================================
# NUMBERS
# ============================================================

def load_numbers_tab(client, tab_name):
    try:
        ws = client.open_by_key(NUMBERS_SHEET_ID).worksheet(tab_name)
    except Exception:
        return []

    data = ws.get_all_values()

    out = []

    for row in data[1:]:
        if len(row) < 2:
            continue

        name = clean_text(row[0])

        if not name:
            continue

        match = clean_text(row[1]) if len(row) > 1 else ""
        c2 = clean_text(row[3]) if len(row) > 3 else ""
        c3raw = clean_text(row[4]) if len(row) > 4 else ""
        c3list = [x.strip() for x in re.split(r"[/,]", c3raw) if x.strip()]

        out.append({
            "name": name,
            "match": match,
            "c2": c2,
            "c3list": c3list,
        })

    return out


def find_number_entry(entries, player_name):
    target = _norm(player_name)

    for e in entries:
        if _norm(e["name"]) == target:
            return e

    ptoks = set(_tokens(player_name))

    for e in entries:
        etoks = set(_tokens(e["name"]))

        if not etoks:
            continue

        if ptoks <= etoks or etoks <= ptoks:
            return e

    return None


def entry_number_choices(entry):
    if not entry:
        return []

    out = []

    if entry.get("match"):
        out.append(entry["match"])

    if entry.get("c2"):
        out.append(entry["c2"])

    for c in entry.get("c3list", []):
        out.append(c)

    return [str(x).strip() for x in out if str(x).strip()]


def assign_basketball_numbers(client, team, players):
    bba_entries = load_numbers_tab(client, "BBA")
    bbb_entries = load_numbers_tab(client, "BB B")

    result = {}
    used = set()

    # For BB A conflict logic: numbers already in BB A tab are protected.
    bba_reserved = set()
    for e in bba_entries:
        if e.get("match"):
            bba_reserved.add(str(e["match"]).strip())

    def take_first_available(choices, protected=None):
        protected = protected or set()

        for n in choices:
            n = str(n).strip()
            if not n:
                continue

            if n in used:
                continue

            if n in protected:
                continue

            used.add(n)
            return n

        return None

    for p in players:
        num = None

        if team == "BB A":
            entry_a = find_number_entry(bba_entries, p)

            if entry_a:
                num = take_first_available(entry_number_choices(entry_a))
                print(f'  [numbers] {p}: BB A entry -> #{num}')
            else:
                entry_b = find_number_entry(bbb_entries, p)

                if entry_b:
                    # If borrowing from BB B for BB A, avoid numbers already used by BB A tab.
                    num = take_first_available(entry_number_choices(entry_b), protected=bba_reserved)
                    print(f'  [numbers] {p}: BB B fallback for BB A -> #{num}')
        else:
            entry_b = find_number_entry(bbb_entries, p)

            if entry_b:
                num = take_first_available(entry_number_choices(entry_b))
                print(f'  [numbers] {p}: BB B entry -> #{num}')

        if not num:
            free = [str(x) for x in range(1, 100) if str(x) not in used]
            num = random.choice(free) if free else ""
            if num:
                used.add(num)
            print(f'  [numbers] {p}: random fallback -> #{num}')

        result[p] = num

    return result


# ============================================================
# FIXTURES
# ============================================================

def find_basketball_fixture(client, team, match_date):
    ss = client.open_by_key(FIXTURES_SHEET_ID)
    ws = ss.worksheet(FIXTURES_LEAGUECUP_TAB)
    rows = ws.get_all_values()

    for row in rows[1:]:
        if len(row) <= FIX_COL_ROUND:
            continue

        d = parse_date(row[FIX_COL_DATE])

        if d != match_date:
            continue

        home = clean_text(row[FIX_COL_HOME])
        away = clean_text(row[FIX_COL_AWAY])

        if home.upper() == team.upper():
            return {
                "home": home,
                "away": away,
                "opponent": away,
                "we_are_home": True,
                "time": clean_text(row[FIX_COL_TIME]),
                "location": clean_text(row[FIX_COL_LOCATION]),
                "match_type": clean_text(row[FIX_COL_MTYPE]),
                "round": clean_text(row[FIX_COL_ROUND]),
            }

        if away.upper() == team.upper():
            return {
                "home": home,
                "away": away,
                "opponent": home,
                "we_are_home": False,
                "time": clean_text(row[FIX_COL_TIME]),
                "location": clean_text(row[FIX_COL_LOCATION]),
                "match_type": clean_text(row[FIX_COL_MTYPE]),
                "round": clean_text(row[FIX_COL_ROUND]),
            }

    return None


# ============================================================
# DATE / CAPTION HELPERS
# ============================================================

CZ_DAYS = {
    0: "Pondělí",
    1: "Úterý",
    2: "Středa",
    3: "Čtvrtek",
    4: "Pátek",
    5: "Sobota",
    6: "Neděle",
}

EN_DAYS = {
    0: "Monday",
    1: "Tuesday",
    2: "Wednesday",
    3: "Thursday",
    4: "Friday",
    5: "Saturday",
    6: "Sunday",
}

EN_MONTH_ABBR = [
    "JAN", "FEB", "MAR", "APR", "MAY", "JUN",
    "JUL", "AUG", "SEP", "OCT", "NOV", "DEC",
]


def format_matchday_date_top(d):
    return f"{EN_MONTH_ABBR[d.month - 1]} {ordinal(d.day)}"


def format_time_hhmm(time_str):
    s = clean_text(time_str)
    m = re.match(r"^(\d{1,2}):(\d{2})", s)

    if not m:
        return s

    return f"{int(m.group(1)):02d}H{m.group(2)}"


def format_caption_when(d):
    cz = CZ_DAYS[d.weekday()]
    en = EN_DAYS[d.weekday()]
    return f"{cz} / {en}, {d.day}.{d.month}."


def location_for_image(location):
    l = clean_text(location)

    if "třebeš" in l.lower() or "trebes" in normalize_fuzzy(l):
        return ["NA TŘEBEŠÍNĚ 2299/69", "PRAGUE 10"]

    if not l:
        return [""]

    parts = l.upper().split(",")

    if len(parts) >= 2:
        return [parts[0].strip(), parts[1].strip()]

    return [l.upper()]


def location_for_caption(location, we_are_home):
    l = clean_text(location)

    if not l:
        l = "SPŠ Na Třebešíně"

    if we_are_home:
        return f"{l} (doma / at home)"

    return l

def is_cup_fixture(fixture):
    return clean_text(fixture.get("match_type", "")).lower() == "cup"


def is_home_fixture(fixture):
    return bool(fixture.get("we_are_home"))


def match_type_label_cz(fixture):
    return "POHÁROVÝ" if is_cup_fixture(fixture) else "LIGOVÝ"


def match_type_label_en(fixture):
    return "CUP" if is_cup_fixture(fixture) else "LEAGUE"


def venue_label_cz(fixture):
    return "DOMÁCÍ" if is_home_fixture(fixture) else "VENKOVNÍ"


def venue_label_en(fixture):
    return "HOME" if is_home_fixture(fixture) else "AWAY"


def venue_sentence_cz(fixture):
    return "domácí" if is_home_fixture(fixture) else "venkovní"


def venue_sentence_en(fixture):
    return "at home" if is_home_fixture(fixture) else "away"


def court_sentence_cz(fixture):
    return "doma na palubovce" if is_home_fixture(fixture) else "venku na palubovce"


def court_sentence_en(fixture):
    return "on our home court" if is_home_fixture(fixture) else "away from home"


def competition_image_text(team, fixture):
    if is_cup_fixture(fixture):
        return "CUP -"
    return f"{TEAM_COMPETITION_CZ[team]} -"


def competition_caption_text(team, fixture):
    round_num = fixture["round"]

    if is_cup_fixture(fixture):
        return f"Pohár – {round_num}. kolo / Cup – Round {round_num}"

    return (
        f"{TEAM_COMPETITION_CZ[team]} – {round_num}. kolo / "
        f"{TEAM_COMPETITION_EN[team]} – Round {round_num}"
    )

def build_basketball_caption(team, fixture, match_date):
    opponent = fixture["opponent"]
    round_num = fixture["round"]
    location = location_for_caption(fixture["location"], fixture["we_are_home"])
    time_txt = fixture["time"]

    team_letter = TEAM_SHORT[team]
    team_full = f"Galaksia Praha 23 {team_letter}"

    day_cz = CZ_DAYS[match_date.weekday()]
    day_en = EN_DAYS[match_date.weekday()]

    when_txt = format_caption_when(match_date)

    partner = TEAM_PARTNER_IG[team]
    opponent_tag = opponent_hashtag(opponent)

    cup_game = is_cup_fixture(fixture)

    match_type_cz = match_type_label_cz(fixture)
    match_type_en = match_type_label_en(fixture)
    venue_cz = venue_label_cz(fixture)
    venue_en = venue_label_en(fixture)
    venue_body_cz = venue_sentence_cz(fixture)
    venue_body_en = venue_sentence_en(fixture)
    court_cz = court_sentence_cz(fixture)
    court_en = court_sentence_en(fixture)
    competition_line = competition_caption_text(team, fixture)

    if team == "BB A":
        title = "🏀 MATCH DAY! ⬛️⬜️🟩"
        headline = f"{venue_cz} {match_type_cz} ZÁPAS PRO A TÝM! / {venue_en} {match_type_en} GAME FOR THE A TEAM! ⚡️"

        if cup_game:
            cz_body = (
                f"{team_full} pokračuje v pohárové cestě! "
                f"Dnes v {day_cz.lower()} nás čeká {venue_body_cz} zápas {round_num}. kola "
                f"poháru proti týmu {opponent}. "
                f"Přijďte nás podpořit a pomoct týmu zabojovat o postup! 🌌🔥"
            )

            en_body = (
                f"{team_full} continues the cup run! "
                f"This {day_en}, we face {opponent} {venue_body_en} in Round {round_num} of the Cup. "
                f"Come support the team and help us fight for qualification! 🌌🔥"
            )

            matchday_tag = "CupGame"
        else:
            cz_body = (
                f"{team_full} pokračuje v ligové sezóně! "
                f"Dnes v {day_cz.lower()} nás čeká {venue_body_cz} zápas {round_num}. kola "
                f"{TEAM_COMPETITION_CZ[team]} proti týmu {opponent}. "
                f"Přijďte nás podpořit a pomoct týmu zabojovat o další vítězství! 🌌🔥"
            )

            en_body = (
                f"{team_full} continues the league season! "
                f"This {day_en}, we face {opponent} {venue_body_en} in Round {round_num} of {TEAM_COMPETITION_EN[team]}. "
                f"Come support the team and help us fight for another win! 🌌🔥"
            )

            matchday_tag = "MatchDay"

    else:
        title = "🏀 NEXT MATCH! ⬛️⬜️🟩"
        headline = f"{venue_cz} {match_type_cz} ZÁPAS PRO B TÝM! / {venue_en} {match_type_en} GAME FOR THE B TEAM! ⚡️"

        if cup_game:
            cz_body = (
                f"{team_full} pokračuje v pohárové cestě! "
                f"Dnes v {day_cz.lower()} nás čeká {venue_body_cz} zápas {round_num}. kola "
                f"poháru proti týmu {opponent}. "
                f"Jdeme bojovat o postup {court_cz}! 🌌🔥"
            )

            en_body = (
                f"{team_full} continues the cup run! "
                f"This {day_en}, we face {opponent} {venue_body_en} in Round {round_num} of the Cup. "
                f"We go again, fighting for qualification {court_en}! 🌌🔥"
            )

            matchday_tag = "CupGame"
        else:
            cz_body = (
                f"{team_full} pokračuje v ligové sezóně! "
                f"Dnes v {day_cz.lower()} nás čeká {venue_body_cz} zápas {round_num}. kola "
                f"{TEAM_COMPETITION_CZ[team]} proti týmu {opponent}. "
                f"Jdeme bojovat o další důležité body {court_cz}! 🌌🔥"
            )

            en_body = (
                f"{team_full} continues the league season! "
                f"This {day_en}, we face {opponent} {venue_body_en} in Round {round_num} of {TEAM_COMPETITION_EN[team]}. "
                f"We go again, fighting for important points {court_en}! 🌌🔥"
            )

            matchday_tag = "NextMatch"

    caption = (
        f"{title}\n\n"
        f"{headline}\n\n"
        f"{cz_body}\n\n"
        f"{en_body}\n\n"
        f"📍 Kde / Where: {location}\n"
        f"🗓 Kdy / When: {when_txt}\n"
        f"⏰ Čas / Time: {time_txt}\n"
        f"🏆 Soutěž / Competition: {competition_line}\n"
        f"🆚 Soupeř / Opponent: {opponent}\n\n"
        f"Vyhrát jako jeden tým! / Win as one team! 🚀\n\n"
        f"Team partner {partner}\n\n"
        f"#GalaksiaPraha23 #GalaksiaBasketball #{TEAM_HASHTAG[team]} #{opponent_tag} "
        f"#{matchday_tag} #GameDay #PrazskyBasketbal #PragueBasketball "
        f"#WinAsOneTeam #{'CupGame' if cup_game else 'LeagueGame'} #GP23 #Basketball #Basketbal #Prague #Praha #TeamBasketball"
    )

    return caption


# ============================================================
# IMAGE TEXT HELPERS
# ============================================================

def fit_font_width(font_path, text, max_w, start_size, min_size=10):
    tmp = ImageDraw.Draw(Image.new("RGBA", (10, 10)))

    for size in range(start_size, min_size - 1, -1):
        f = load_font_file(font_path, size)
        b = tmp.textbbox((0, 0), str(text), font=f)
        if b[2] - b[0] <= max_w:
            return f

    return load_font_file(font_path, min_size)


def draw_text_shadow(draw, xy, text, font, fill=WHITE, shadow=(0, 0, 0, 180), offset=(2, 2), stroke_width=0):
    x, y = xy
    draw.text((x + offset[0], y + offset[1]), text, font=font, fill=shadow, stroke_width=stroke_width)
    draw.text((x, y), text, font=font, fill=fill, stroke_width=stroke_width)


def center_text(draw, center_x, center_y, text, font, fill=WHITE, stroke_width=0, stroke_fill=BLACK):
    b = draw.textbbox((0, 0), str(text), font=font, stroke_width=stroke_width)
    w = b[2] - b[0]
    h = b[3] - b[1]
    draw.text(
        (center_x - w / 2 - b[0], center_y - h / 2 - b[1]),
        str(text),
        font=font,
        fill=fill,
        stroke_width=stroke_width,
        stroke_fill=stroke_fill,
    )

def draw_gradient_text(canvas, xy, text, font, align="left",
                       left_color=(255, 255, 255, 255),
                       right_color=(65, 125, 95, 255),
                       shadow=True,
                       shadow_offset=(2, 2)):
    text = str(text)
    draw = ImageDraw.Draw(canvas)

    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]

    x, y = xy

    if align == "right":
        x = x - tw
    elif align == "center":
        x = x - tw / 2

    if shadow:
        draw.text(
            (x + shadow_offset[0] - bbox[0], y + shadow_offset[1] - bbox[1]),
            text,
            font=font,
            fill=(0, 0, 0, 190),
        )

    mask = Image.new("L", (tw, th), 0)
    mask_draw = ImageDraw.Draw(mask)
    mask_draw.text((-bbox[0], -bbox[1]), text, font=font, fill=255)

    grad = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    gp = grad.load()

    for xx in range(tw):
        t = xx / max(1, tw - 1)
        r = int(left_color[0] * (1 - t) + right_color[0] * t)
        g = int(left_color[1] * (1 - t) + right_color[1] * t)
        b = int(left_color[2] * (1 - t) + right_color[2] * t)
        a = int(left_color[3] * (1 - t) + right_color[3] * t)

        for yy in range(th):
            gp[xx, yy] = (r, g, b, a)

    grad.putalpha(mask)

    canvas.alpha_composite(grad, (int(x), int(y)))


# ============================================================
# MATCH DAY IMAGE
# ============================================================

def paste_logo_fit(canvas, logo, center_x, center_y, max_w, max_h, remove_bg=True):
    if logo is None:
        return

    img = logo.copy().convert("RGBA")

    if remove_bg:
        img = remove_edge_background(img)

    bbox = img.getbbox()

    if bbox:
        img = img.crop(bbox)

    scale = min(max_w / img.width, max_h / img.height)

    img = img.resize(
        (
            max(1, int(img.width * scale)),
            max(1, int(img.height * scale)),
        ),
        Image.LANCZOS,
    )

    x = int(center_x - img.width / 2)
    y = int(center_y - img.height / 2)

    x = max(0, min(x, canvas.width - img.width))
    y = max(0, min(y, canvas.height - img.height))

    canvas.alpha_composite(img, (x, y))
    return (x, y, x + img.width, y + img.height)


def build_basketball_matchday_image(
    team,
    fixture,
    match_date,
    player_photo,
    bg_img,
    front_layer,
    logos,
    font_spartan_path,
    font_benedict_path,
    out_path,
    galaksia_logo_slot="top",
):
    bg = bg_img.copy().convert("RGBA")

    if bg.size != (CANVAS_W, CANVAS_H):
        bg = bg.resize((CANVAS_W, CANVAS_H), Image.LANCZOS)

    W, H = bg.size

    local_spartan = os.path.join(SCRIPT_DIR, FONT_LEAGUE_SPARTAN)
    if os.path.exists(local_spartan):
        font_spartan_path = local_spartan

    if player_photo is not None:
        ph = player_photo.copy().convert("RGBA")
        ph = crop_to_content(ph)

        target_top = int(H * 0.185)
        target_h = int(H * 0.98)
        scale = target_h / ph.height

        ph = ph.resize(
            (
                max(1, int(ph.width * scale)),
                max(1, int(ph.height * scale)),
            ),
            Image.LANCZOS,
        )

        px = int(W * 0.645 - ph.width / 2)
        py = target_top

        bg.alpha_composite(ph, (px, py))

    if front_layer is not None:
        fl = front_layer.copy().convert("RGBA")

        if fl.size != (W, H):
            fl = fl.resize((W, H), Image.LANCZOS)

        bg.alpha_composite(fl, (0, 0))

    draw = ImageDraw.Draw(bg)

    font_top = load_font_file(font_spartan_path, 27)
    font_addr = load_font_file(font_spartan_path, 18)
    font_vs = load_font_file(font_spartan_path, 23)
    font_team = load_font_file(font_benedict_path, 33)

    x0 = 6
    y0 = 8

    date_line = f"{format_matchday_date_top(match_date)} | {format_time_hhmm(fixture['time'])}"
    draw_text_shadow(
        draw,
        (x0, y0),
        date_line,
        font_top,
        fill=WHITE,
        shadow=(0, 0, 0, 215),
        offset=(2, 2),
        stroke_width=1,
    )

    y = y0 + 36

    for ln in location_for_image(fixture["location"]):
        draw_text_shadow(
            draw,
            (x0, y),
            ln,
            font_addr,
            fill=WHITE,
            shadow=(0, 0, 0, 215),
            offset=(2, 2),
            stroke_width=1,
        )
        y += 24

    vs_line = f"{TEAM_DISPLAY[team]} VS {fixture['opponent'].upper()}"

    draw_text_shadow(
        draw,
        (x0, y + 5),
        vs_line,
        font_vs,
        fill=WHITE,
        shadow=(0, 0, 0, 215),
        offset=(2, 2),
        stroke_width=1,
    )

    # Dynamically stack the logos and team label so they NEVER overlap.
    logo_max_w = int(W * 0.155)
    logo_max_h = int(H * 0.155)
    label_margin = int(H * 0.005)  # Space between Team Label and Galaksia logo
    logo_margin = int(H * 0.025)   # Space between Top and Bottom logo
    center_x = int(W * 0.105)

    def process_logo(l):
        if not l: return None
        # tol=15 strictly protects black/white logos from being wiped out
        l = remove_edge_background(l.copy().convert("RGBA"), tol=15)
        b = l.getbbox()
        if b: l = l.crop(b)
        scale = min(logo_max_w / l.width, logo_max_h / l.height)
        return l.resize((max(1, int(l.width * scale)), max(1, int(l.height * scale))), Image.LANCZOS)

    top_img = process_logo(logos.get("top"))
    bot_img = process_logo(logos.get("bottom"))

    top_h = top_img.height if top_img else 0
    bot_h = bot_img.height if bot_img else 0

    label_bbox = draw.textbbox((0, 0), TEAM_LABEL[team], font=font_team)
    label_w = label_bbox[2] - label_bbox[0]
    label_h = label_bbox[3] - label_bbox[1]

    # Calculate total height to center the whole block vertically in the lower left
    total_stack_h = top_h + bot_h + label_h + logo_margin + label_margin
    available_top = int(H * 0.55)
    available_bot = int(H * 0.96)
    current_y = available_top + (available_bot - available_top - total_stack_h) // 2

    label_x = max(10, center_x - label_w // 2)

    if galaksia_logo_slot == "top":
        # HOME: Label -> Galaksia(top) -> Opponent(bottom)
        draw_text_shadow(draw, (label_x, current_y), TEAM_LABEL[team], font_team, fill=WHITE, shadow=(0,0,0,190), offset=(2,2), stroke_width=1)
        current_y += label_h + label_margin
        if top_img:
            bg.alpha_composite(top_img, (center_x - top_img.width // 2, current_y))
            current_y += top_img.height + logo_margin
        if bot_img:
            bg.alpha_composite(bot_img, (center_x - bot_img.width // 2, current_y))
    else:
        # AWAY: Opponent(top) -> Label -> Galaksia(bottom)
        if top_img:
            bg.alpha_composite(top_img, (center_x - top_img.width // 2, current_y))
            current_y += top_img.height + logo_margin
        draw_text_shadow(draw, (label_x, current_y), TEAM_LABEL[team], font_team, fill=WHITE, shadow=(0,0,0,190), offset=(2,2), stroke_width=1)
        current_y += label_h + label_margin
        if bot_img:
            bg.alpha_composite(bot_img, (center_x - bot_img.width // 2, current_y))

    comp_line = competition_image_text(team, fixture)
    round_line = f"ROUND {fixture['round']}"

    # Reduced max width to 0.27 (27% of canvas) to guarantee it fits before the right edge
    comp_font = fit_font_width(
        font_spartan_path,
        comp_line,
        int(W * 0.27),
        40,
        min_size=20,
    )

    round_font = fit_font_width(
        font_spartan_path,
        round_line,
        int(W * 0.27),
        32,
        min_size=20,
    )

    draw_text_shadow(
        draw,
        (int(W * 0.705), int(H * 0.825)),
        comp_line,
        comp_font,
        fill=WHITE,
        shadow=(0, 0, 0, 215),
        offset=(2, 2),
        stroke_width=1,
    )

    draw_text_shadow(
        draw,
        (int(W * 0.705), int(H * 0.885)),
        round_line,
        round_font,
        fill=WHITE,
        shadow=(0, 0, 0, 215),
        offset=(2, 2),
        stroke_width=1,
    )

    bg.convert("RGB").save(out_path, "PNG", quality=95)


# ============================================================
# LINEUP IMAGE
# ============================================================

def build_basketball_lineup_image(
    team,
    starters,
    subs,
    captain,
    main_coach,
    assistants,
    number_map,
    lineup_bg,
    font_horta_path,
    font_benedict_path,
    out_path,
):
    bg = lineup_bg.copy().convert("RGBA")

    if bg.size != (CANVAS_W, CANVAS_H):
        bg = bg.resize((CANVAS_W, CANVAS_H), Image.LANCZOS)

    draw = ImageDraw.Draw(bg)
    W, H = bg.size

    all_players = starters + subs

    def number_sort(name):
        raw = str(number_map.get(name, "") or "")
        m = re.search(r"\d+", raw)

        if not m:
            return 9999

        return int(m.group(0))

    all_players = sorted(all_players, key=number_sort)

    split_idx = (len(all_players) + 1) // 2
    left_players = all_players[:split_idx]
    right_players = all_players[split_idx:]

    name_font = load_font_file(font_horta_path, 30)
    name_font_small = load_font_file(font_horta_path, 25)
    number_font = load_font_file(font_benedict_path, 78)
    coach_font = load_font_file(font_horta_path, 34)
    assistant_font = load_font_file(font_horta_path, 27)
    team_font = load_font_file(font_benedict_path, 34)

    draw_gradient_text(
        bg,
        (int(W * 0.630), int(H * 0.300)),
        TEAM_LABEL[team],
        team_font,
        align="center",
    )

    coach_right_x = int(W * 0.945)
    coach_y = int(H * 0.070)

    if main_coach:
        draw_gradient_text(
            bg,
            (coach_right_x, coach_y),
            main_coach,
            coach_font,
            align="right",
        )
        coach_y += 48

    for a in assistants:
        draw_gradient_text(
            bg,
            (coach_right_x, coach_y),
            a,
            assistant_font,
            align="right",
        )
        coach_y += 38

    layout = [
        {
            "players": left_players,
            "num_x": int(W * 0.050),
            "name_x": int(W * 0.170),
        },
        {
            "players": right_players,
            "num_x": int(W * 0.530),
            "name_x": int(W * 0.650),
        },
    ]

    block_top = int(H * 0.490)
    block_bottom = int(H * 0.940)
    max_rows = max(len(left_players), len(right_players), 1)

    if max_rows > 1:
        line_gap = (block_bottom - block_top) / (max_rows - 1)
    else:
        line_gap = 0
        
    block_h = block_bottom - block_top

    number_fill = (150, 220, 175, 48)

    for col in layout:
        players_in_col = col["players"]
        col_rows = len(players_in_col)

        if col_rows == 0:
            continue

        # Automatically offsets the shorter column to vertically center it
        used_h = (col_rows - 1) * line_gap
        offset_y = (block_h - used_h) / 2

        for idx, p in enumerate(players_in_col):
            y = int(block_top + offset_y + (idx * line_gap))

            num = str(number_map.get(p, "") or "")
            name = p

            draw.text(
                (col["num_x"], y - int(H * 0.043)),
                f"#{num}",
                font=number_font,
                fill=number_fill,
            )

            f = name_font
            max_w = int(W * 0.335)
            b = draw.textbbox((0, 0), name, font=f)

            if b[2] - b[0] > max_w:
                f = name_font_small

            draw_gradient_text(
                bg,
                (col["name_x"], y),
                name,
                f,
                align="left",
            )

    bg.convert("RGB").save(out_path, "PNG", quality=95)


# ============================================================
# STORY VERSION
# ============================================================

def make_story_version(feed_img_path):
    feed = Image.open(feed_img_path).convert("RGB")

    bg = feed.copy()
    scale = max(STORY_W / bg.width, STORY_H / bg.height)
    bg = bg.resize((int(bg.width * scale), int(bg.height * scale)), Image.LANCZOS)

    left = (bg.width - STORY_W) // 2
    top = (bg.height - STORY_H) // 2

    bg = bg.crop((left, top, left + STORY_W, top + STORY_H))
    bg = bg.filter(ImageFilter.GaussianBlur(40))

    fg = feed.copy()
    fscale = min(STORY_W / fg.width, STORY_H / fg.height) * 0.92
    fg = fg.resize((int(fg.width * fscale), int(fg.height * fscale)), Image.LANCZOS)

    bg.paste(fg, ((STORY_W - fg.width) // 2, (STORY_H - fg.height) // 2))

    out = feed_img_path.replace(".png", "_story.png")
    bg.save(out, "PNG", quality=95)

    return out

# ============================================================
# META POSTING
# ============================================================

def _get_page_token(page_id, user_token):
    r = requests.get(
        f"{GRAPH}/me/accounts",
        params={"access_token": user_token, "limit": 200},
    )
    r.raise_for_status()

    for p in r.json().get("data", []):
        if str(p.get("id")) == str(page_id):
            return p["access_token"]

    raise RuntimeError(f"Page {page_id} not found in me/accounts")


def _fb_page_photo(page_id, token, image_url, caption="", published=True):
    r = requests.post(
        f"{GRAPH}/{page_id}/photos",
        data={
            "url": image_url,
            "caption": caption,
            "published": "true" if published else "false",
            "access_token": token,
        },
    )
    r.raise_for_status()
    return r.json()


def _fb_story(page_id, token, photo_id):
    r = requests.post(
        f"{GRAPH}/{page_id}/photo_stories",
        data={
            "photo_id": photo_id,
            "access_token": token,
        },
    )
    r.raise_for_status()
    return r.json()


def _fb_upload_unpublished_photo(page_id, token, image_url):
    photo = _fb_page_photo(page_id, token, image_url, "", published=False)
    return photo["id"]


def _fb_carousel_post(page_id, token, image_urls, caption=""):
    media_ids = [_fb_upload_unpublished_photo(page_id, token, url) for url in image_urls]
    attached_media = [{"media_fbid": mid} for mid in media_ids]

    r = requests.post(
        f"{GRAPH}/{page_id}/feed",
        data={
            "message": caption,
            "attached_media": json.dumps(attached_media),
            "access_token": token,
        },
    )
    r.raise_for_status()
    return r.json()


def _ig_carousel_child(ig_id, token, image_url):
    r = requests.post(
        f"{GRAPH}/{ig_id}/media",
        data={
            "image_url": image_url,
            "is_carousel_item": "true",
            "access_token": token,
        },
    )
    r.raise_for_status()
    return r.json()["id"]


def _ig_carousel_post(ig_id, token, image_urls, caption=""):
    child_ids = [_ig_carousel_child(ig_id, token, url) for url in image_urls]

    c = requests.post(
        f"{GRAPH}/{ig_id}/media",
        data={
            "media_type": "CAROUSEL",
            "children": ",".join(child_ids),
            "caption": caption,
            "access_token": token,
        },
    )
    c.raise_for_status()
    creation_id = c.json()["id"]

    for _ in range(20):
        st = requests.get(
            f"{GRAPH}/{creation_id}",
            params={"fields": "status_code", "access_token": token},
        )
        st.raise_for_status()
        code = st.json().get("status_code")

        if code == "FINISHED":
            break
        if code == "ERROR":
            raise RuntimeError(f"IG carousel container error: {st.text}")

        time.sleep(3)

    p = requests.post(
        f"{GRAPH}/{ig_id}/media_publish",
        data={
            "creation_id": creation_id,
            "access_token": token,
        },
    )
    p.raise_for_status()
    return p.json()


def _ig_story_post(ig_id, token, image_url):
    c = requests.post(
        f"{GRAPH}/{ig_id}/media",
        data={
            "image_url": image_url,
            "media_type": "STORIES",
            "access_token": token,
        },
    )
    c.raise_for_status()
    creation_id = c.json()["id"]

    for _ in range(20):
        st = requests.get(
            f"{GRAPH}/{creation_id}",
            params={"fields": "status_code", "access_token": token},
        )
        st.raise_for_status()
        code = st.json().get("status_code")

        if code == "FINISHED":
            break
        if code == "ERROR":
            raise RuntimeError(f"IG story container error: {st.text}")

        time.sleep(3)

    p = requests.post(
        f"{GRAPH}/{ig_id}/media_publish",
        data={
            "creation_id": creation_id,
            "access_token": token,
        },
    )
    p.raise_for_status()
    return p.json()


def post_carousel_and_stories_to_meta(image_urls, story_urls, caption):
    cfg = load_meta_config()
    page_id = cfg["page_id"]
    ig_id = cfg["ig_user_id"]
    user_token = cfg["page_access_token"]

    page_token = _get_page_token(page_id, user_token)

    print("    [meta] posting IG carousel")
    _ig_carousel_post(ig_id, user_token, image_urls, caption)

    print("    [meta] posting FB carousel")
    _fb_carousel_post(page_id, page_token, image_urls, caption)

    for story_url in story_urls:
        print(f"    [meta] posting FB story: {story_url}")
        photo = _fb_page_photo(page_id, page_token, story_url, "", published=False)
        _fb_story(page_id, page_token, photo["id"])

        print(f"    [meta] posting IG story: {story_url}")
        _ig_story_post(ig_id, user_token, story_url)

# ============================================================
# DESIGN TEST MAIN
# ============================================================

def load_logo_by_name(drive, logo_files, name):
    lf = find_logo_file(logo_files, name)

    if not lf:
        return None

    try:
        raw = download_file_bytes(drive, lf["id"])
        return Image.open(io.BytesIO(raw)).convert("RGBA")
    except Exception as e:
        print(f'  [logo] failed loading "{name}": {e}')
        return None


def collect_recent_md_pictures(data, current_row_idx):
    recent_names = []

    for idx in range(current_row_idx - 2, 0, -1):
        prev = data[idx]

        if len(prev) <= COL_MD_PICTURE:
            continue

        pic = clean_text(prev[COL_MD_PICTURE])

        if pic:
            recent_names.append(pic)

        if len(recent_names) >= RECENT_ROWS:
            break

    return list(reversed(recent_names))


def find_rows_for_date(lineups_ss, run_date):
    matches = []

    for team in OUR_TEAMS:
        try:
            ws = lineups_ss.worksheet(team)
        except Exception as e:
            print(f'  [lineups] missing tab "{team}": {e}')
            continue

        data = ws.get_all_values()

        if len(data) <= 1:
            continue

        for row_idx, row in enumerate(data[1:], start=2):
            match_date = parse_date(row[COL_MATCH_DATE]) if len(row) > COL_MATCH_DATE else None
            status = clean_text(row[COL_STATUS]) if len(row) > COL_STATUS else ""

            if not match_date or match_date != run_date:
                continue

            # Design test: do NOT skip sent rows.
            starters = split_names(row[COL_STARTERS]) if len(row) > COL_STARTERS else []
            subs = split_names(row[COL_SUBS]) if len(row) > COL_SUBS else []
            captain = clean_text(row[COL_CAPTAIN]) if len(row) > COL_CAPTAIN else ""
            main_coach = clean_text(row[COL_MAIN_COACH]) if len(row) > COL_MAIN_COACH else ""
            assistants = split_names(row[COL_ASSISTANTS]) if len(row) > COL_ASSISTANTS else []

            matches.append({
                "team": team,
                "worksheet": ws,
                "data": data,
                "row_idx": row_idx,
                "row": row,
                "match_date": match_date,
                "status": status,
                "starters": starters,
                "subs": subs,
                "captain": captain,
                "main_coach": main_coach,
                "assistants": assistants,
            })

    return matches

def basketball_output_paths(team, run_date):
    safe_team = re.sub(r"[^A-Za-z0-9]+", "_", team)
    date_str = run_date.strftime("%Y-%m-%d")

    matchday_out = os.path.join(
        OUTPUT_DIR,
        f"basketball_matchday_{safe_team}_{date_str}.png",
    )

    lineup_out = os.path.join(
        OUTPUT_DIR,
        f"basketball_lineup_{safe_team}_{date_str}.png",
    )

    return matchday_out, lineup_out

def build_one_basketball_design(
    client,
    drive,
    match,
    assets,
    logo_files,
):
    team = match["team"]
    run_date = match["match_date"]

    print(f"\n=== {team} | {run_date} ===")

    fixture = find_basketball_fixture(client, team, run_date)

    if not fixture:
        print(f'  [fixture] no fixture found for {team} on {run_date}')
        return None

    print(
        f'  [fixture] {fixture["home"]} vs {fixture["away"]} | '
        f'{fixture["time"]} | {fixture["location"]} | R{fixture["round"]}'
    )

    starters = match["starters"]
    subs = match["subs"]
    captain = match["captain"]
    main_coach = match["main_coach"]
    assistants = match["assistants"]
    all_players = starters + subs

    if not all_players:
        print("  [lineup] no players in row")
        return None

    number_map = assign_basketball_numbers(client, team, all_players)

    recent_md_names = collect_recent_md_pictures(match["data"], match["row_idx"])

    md_chosen_name, md_player_photo = pick_player_with_photo(
        drive,
        all_players,
        recent_md_names,
        exclude=[],
        photo_base="front",
    )

    if md_chosen_name:
        print(f"  [matchday] picture = {md_chosen_name}")
    else:
        print("  [matchday] no usable player photo")

    safe_team = re.sub(r"[^A-Za-z0-9]+", "_", team)
    date_str = run_date.strftime("%Y-%m-%d")

    matchday_out, lineup_out = basketball_output_paths(team, run_date)

    # Logos
    gal_logo = load_logo_by_name(drive, logo_files, "galaksia praha 23")
    opp_logo = load_logo_by_name(drive, logo_files, fixture["opponent"])

    if opp_logo is None:
        print(f'  [logo] no logo for "{fixture["opponent"]}", trying "no logo bb"')
        opp_logo = load_logo_by_name(drive, logo_files, "no logo bb")

    if fixture["we_are_home"]:
        logos = {
            "top": gal_logo,
            "bottom": opp_logo,
        }
        galaksia_logo_slot = "top"
    else:
        logos = {
            "top": opp_logo,
            "bottom": gal_logo,
        }
        galaksia_logo_slot = "bottom"

    # Match Day
    md_bg = assets["matchday_bg"][team]
    md_front = assets["matchday_front"]

    build_basketball_matchday_image(
        team=team,
        fixture=fixture,
        match_date=run_date,
        player_photo=md_player_photo,
        bg_img=md_bg,
        front_layer=md_front,
        logos=logos,
        font_spartan_path=assets["font_spartan"],
        font_benedict_path=assets["font_benedict"],
        out_path=matchday_out,
        galaksia_logo_slot=galaksia_logo_slot,
    )

    matchday_story = make_story_version(matchday_out)

    print(f"  saved {matchday_out}")
    print(f"  saved {matchday_story}")

    # Line Up
    build_basketball_lineup_image(
        team=team,
        starters=starters,
        subs=subs,
        captain=captain,
        main_coach=main_coach,
        assistants=assistants,
        number_map=number_map,
        lineup_bg=assets["lineup_bg"],
        font_horta_path=assets["font_horta"],
        font_benedict_path=assets["font_benedict"],
        out_path=lineup_out,
    )

    lineup_story = make_story_version(lineup_out)

    print(f"  saved {lineup_out}")
    print(f"  saved {lineup_story}")

    caption = build_basketball_caption(team, fixture, run_date)

    caption_path = os.path.join(
        OUTPUT_DIR,
        f"basketball_caption_{safe_team}_{date_str}.txt",
    )

    with open(caption_path, "w", encoding="utf-8") as f:
        f.write(caption)

    print(f"  saved {caption_path}")

    return {
        "team": team,
        "date": date_str,
        "matchday": matchday_out,
        "lineup": lineup_out,
        "matchday_story": matchday_story,
        "lineup_story": lineup_story,
        "caption": caption,
        "caption_path": caption_path,
        "md_picture": md_chosen_name,
    }


def load_design_assets(drive):
    print("Loading design assets...")

    assets = {
        "matchday_bg": {},
        "matchday_front": None,
        "lineup_bg": None,
        "font_horta": None,
        "font_benedict": None,
        "font_spartan": None,
    }

    for team, bg_name in MATCHDAY_BG_BY_TEAM.items():
        assets["matchday_bg"][team] = load_drive_image(
            drive,
            MATCHDAY_ASSETS_FOLDER_ID,
            bg_name,
        )
        print(f"  loaded {bg_name}")

    assets["matchday_front"] = load_drive_image(
        drive,
        MATCHDAY_ASSETS_FOLDER_ID,
        MATCHDAY_FRONT_LAYER_NAME,
    )
    assets["matchday_front"] = make_black_background_transparent(
        assets["matchday_front"],
        threshold=8,
    )
    print(f"  loaded {MATCHDAY_FRONT_LAYER_NAME}")

    assets["lineup_bg"] = load_drive_image(
        drive,
        LINEUP_ASSETS_FOLDER_ID,
        LINEUP_BG_NAME,
    )
    print(f"  loaded {LINEUP_BG_NAME}")

    assets["font_horta"] = download_font_to_file(drive, FONT_HORTA)
    assets["font_benedict"] = download_font_to_file(drive, FONT_BENEDICT)
    assets["font_spartan"] = download_font_to_file(drive, FONT_LEAGUE_SPARTAN)

    print("Design assets loaded.")

    return assets


def run_basketball_matchday_generator():
    args = parse_args()

    if not args.generate_only and not args.post_only:
        args.generate_only = True
        args.post_only = True

    os.makedirs(OUTPUT_DIR, exist_ok=True)

    run_date = get_run_date()

    print(f"Basketball Match Day date: {run_date}")

    client = get_gspread_client()
    drive = get_drive_service()

    lineups_ss = client.open_by_key(LINEUPS_SHEET_ID)

    matches = find_rows_for_date(lineups_ss, run_date)

    if not matches:
        print(f"No BB A / BB B lineup rows found for {run_date}.")
        return

    if args.generate_only:
        assets = load_design_assets(drive)
        logo_files = list_folder_files(drive, LOGOS_FOLDER_ID)

        for match in matches:
            status = clean_text(match.get("status", ""))

            if status:
                print(f'{match["team"]} row {match["row_idx"]}: already Sent, skipping generation.')
                continue

            result = build_one_basketball_design(
                client=client,
                drive=drive,
                match=match,
                assets=assets,
                logo_files=logo_files,
            )

            if result and result.get("md_picture"):
                match["worksheet"].update_cell(
                    match["row_idx"],
                    COL_MD_PICTURE + 1,
                    result["md_picture"],
                )
                print(f'{match["team"]} row {match["row_idx"]}: MD Picture = {result["md_picture"]}')

    if args.post_only:
        for match in matches:
            status = clean_text(match.get("status", ""))

            if status:
                print(f'{match["team"]} row {match["row_idx"]}: already Sent, skipping post.')
                continue

            team = match["team"]
            run_date = match["match_date"]

            fixture = find_basketball_fixture(client, team, run_date)

            if not fixture:
                print(f'{team} row {match["row_idx"]}: no fixture found, cannot post.')
                continue

            matchday_out, lineup_out = basketball_output_paths(team, run_date)
            matchday_story = matchday_out.replace(".png", "_story.png")
            lineup_story = lineup_out.replace(".png", "_story.png")

            required_files = [
                matchday_out,
                lineup_out,
                matchday_story,
                lineup_story,
            ]

            missing = [p for p in required_files if not os.path.exists(p)]

            if missing:
                print(f'{team} row {match["row_idx"]}: missing files, cannot post:')
                for p in missing:
                    print(f"  - {p}")
                continue

            image_urls = [
                github_raw_url(matchday_out),
                github_raw_url(lineup_out),
            ]

            story_urls = [
                github_raw_url(matchday_story),
                github_raw_url(lineup_story),
            ]

            for url in image_urls + story_urls:
                if not wait_for_url(url):
                    raise RuntimeError(f"Image URL not available: {url}")

            caption = build_basketball_caption(team, fixture, run_date)

            print(f'{team} row {match["row_idx"]}: posting carousel + stories')
            print(f"  carousel 1: {image_urls[0]}")
            print(f"  carousel 2: {image_urls[1]}")
            print(f"  story 1: {story_urls[0]}")
            print(f"  story 2: {story_urls[1]}")

            try:
                post_carousel_and_stories_to_meta(image_urls, story_urls, caption)

                match["worksheet"].update_cell(
                    match["row_idx"],
                    COL_STATUS + 1,
                    "Sent",
                )
                print(f'{team} row {match["row_idx"]}: Status = Sent')

            except Exception as e:
                print(f'{team} row {match["row_idx"]}: posting failed: {e}')
                raise

    print("Done.")


if __name__ == "__main__":
    run_basketball_matchday_generator()