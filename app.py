import functools
import hashlib
import json
import os
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple

from flask import Flask, abort, flash, g, redirect, render_template, request, send_from_directory, session, url_for
from werkzeug.exceptions import RequestEntityTooLarge
from PIL import Image
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from model import (
    CATEGORIES,
    DEFAULT_CATEGORY,
    classify_image,
    compare_with_reference,
    get_image_embedding,
    get_model_error,
    is_model_ready,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "image-sorter-dev-key")
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("SESSION_COOKIE_SECURE", "0") == "1"
MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "200"))
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_MB * 1024 * 1024
app.config["MAX_FORM_MEMORY_SIZE"] = MAX_UPLOAD_MB * 1024 * 1024
Image.MAX_IMAGE_PIXELS = int(os.environ.get("MAX_IMAGE_PIXELS", "178956970"))

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_FOLDER = BASE_DIR / "uploads"
SORTED_FOLDER = BASE_DIR / "sorted_images"
USERS_PATH = BASE_DIR / "users.json"
AUDIT_LOG_PATH = BASE_DIR / "audit_log.json"
PERSON_PROFILES_PATH = BASE_DIR / "person_profiles.json"
NAMED_PEOPLE_FOLDER = SORTED_FOLDER / "_named_people"
PERSON_MATCH_CATEGORY = "person_match"
DUPLICATE_CATEGORY = "duplicates"
DUPLICATE_DISTANCE_THRESHOLD = 6
PERSON_MATCH_THRESHOLD = float(os.environ.get("PERSON_MATCH_THRESHOLD", "0.78"))
NAMED_PERSON_THRESHOLD = float(os.environ.get("NAMED_PERSON_THRESHOLD", "0.79"))
CATEGORY_ORDER = [*CATEGORIES, DEFAULT_CATEGORY, PERSON_MATCH_CATEGORY, DUPLICATE_CATEGORY]
DEFAULT_ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
DEFAULT_ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123")

try:
    from pillow_heif import register_heif_opener

    register_heif_opener()
except Exception:
    pass

BASE_ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp", ".tif", ".tiff", ".heic", ".heif"}
PIL_SUPPORTED_EXTENSIONS = {suffix.lower() for suffix in Image.registered_extensions()}
ALLOWED_EXTENSIONS = BASE_ALLOWED_EXTENSIONS & PIL_SUPPORTED_EXTENSIONS


def ensure_directories() -> None:
    UPLOAD_FOLDER.mkdir(parents=True, exist_ok=True)
    SORTED_FOLDER.mkdir(parents=True, exist_ok=True)
    NAMED_PEOPLE_FOLDER.mkdir(parents=True, exist_ok=True)
    for category in CATEGORY_ORDER:
        (SORTED_FOLDER / category).mkdir(parents=True, exist_ok=True)


def load_users() -> list[dict]:
    if not USERS_PATH.exists():
        return []
    try:
        data = json.loads(USERS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return []
    if not isinstance(data, list):
        return []
    return [user for user in data if isinstance(user, dict)]


def save_users(users: list[dict]) -> None:
    USERS_PATH.write_text(json.dumps(users, indent=2), encoding="utf-8")


def load_audit_logs() -> list[dict]:
    if not AUDIT_LOG_PATH.exists():
        return []
    try:
        data = json.loads(AUDIT_LOG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return []
    if not isinstance(data, list):
        return []
    return [entry for entry in data if isinstance(entry, dict)]


def save_audit_logs(entries: list[dict]) -> None:
    AUDIT_LOG_PATH.write_text(json.dumps(entries, indent=2), encoding="utf-8")


def load_person_profiles() -> list[dict]:
    if not PERSON_PROFILES_PATH.exists():
        return []
    try:
        data = json.loads(PERSON_PROFILES_PATH.read_text(encoding="utf-8"))
    except Exception:
        return []
    if not isinstance(data, list):
        return []
    return [entry for entry in data if isinstance(entry, dict)]


def save_person_profiles(entries: list[dict]) -> None:
    PERSON_PROFILES_PATH.write_text(json.dumps(entries, indent=2), encoding="utf-8")


def init_db() -> None:
    if not USERS_PATH.exists():
        save_users([])
    if not AUDIT_LOG_PATH.exists():
        save_audit_logs([])
    if not PERSON_PROFILES_PATH.exists():
        save_person_profiles([])


def ensure_default_admin() -> None:
    users = load_users()
    if any(user.get("role") == "admin" for user in users):
        return
    next_id = max((int(user.get("id", 0)) for user in users), default=0) + 1
    users.append(
        {
            "id": next_id,
            "username": DEFAULT_ADMIN_USERNAME,
            "password_hash": generate_password_hash(DEFAULT_ADMIN_PASSWORD),
            "role": "admin",
            "created_at": datetime.utcnow().isoformat(timespec="seconds"),
        }
    )
    save_users(users)


def get_user_by_username(username: str) -> Optional[dict]:
    for user in load_users():
        if user.get("username") == username:
            return user
    return None


def get_user_by_id(user_id: int) -> Optional[dict]:
    for user in load_users():
        if int(user.get("id", 0)) == user_id:
            return user
    return None


def create_user(username: str, password: str, role: str = "user") -> bool:
    users = load_users()
    if any(user.get("username") == username for user in users):
        return False
    next_id = max((int(user.get("id", 0)) for user in users), default=0) + 1
    users.append(
        {
            "id": next_id,
            "username": username,
            "password_hash": generate_password_hash(password),
            "role": role,
            "created_at": datetime.utcnow().isoformat(timespec="seconds"),
        }
    )
    save_users(users)
    return True


def append_audit_log(action: str, actor: str, target: str = "", details: str = "") -> None:
    logs = load_audit_logs()
    next_id = max((int(entry.get("id", 0)) for entry in logs), default=0) + 1
    logs.append(
        {
            "id": next_id,
            "timestamp": datetime.utcnow().isoformat(timespec="seconds"),
            "action": action,
            "actor": actor,
            "target": target,
            "details": details,
        }
    )
    save_audit_logs(logs[-300:])


def get_user_counts() -> dict:
    accounts = load_users()
    total = len(accounts)
    admins = sum(1 for user in accounts if user.get("role") == "admin")
    users = sum(1 for user in accounts if user.get("role") == "user")
    return {"total": total, "admins": admins, "users": users}


def list_users() -> list[dict]:
    return sorted(load_users(), key=lambda item: (item.get("role") != "admin", item.get("username", "").lower()))


def filter_users(query: str = "", role: str = "all") -> list[dict]:
    users = list_users()
    normalized_query = query.strip().lower()
    filtered = []
    for user in users:
        if role != "all" and user.get("role") != role:
            continue
        haystack = f"{user.get('username', '')} {user.get('role', '')} {user.get('created_at', '')}".lower()
        if normalized_query and normalized_query not in haystack:
            continue
        filtered.append(user)
    return filtered


def get_rbac_summary() -> list[dict]:
    return [
        {
            "role": "admin",
            "scope": "Full platform control",
            "permissions": "Create accounts, review logs, monitor content, open all files",
        },
        {
            "role": "user",
            "scope": "Sorting workspace access",
            "permissions": "Upload images, view sorted results, access personal workflow pages",
        },
    ]


def get_admin_metrics() -> dict:
    counts, recent_images, total_images = get_dashboard_data(limit=8)
    recent_logs = sorted(load_audit_logs(), key=lambda entry: entry.get("timestamp", ""), reverse=True)
    uploads = [entry for entry in recent_logs if entry.get("action") == "upload_batch"]
    logins = [entry for entry in recent_logs if entry.get("action") == "login"]
    duplicate_count = next((item["count"] for item in counts if item["category"] == DUPLICATE_CATEGORY), 0)
    person_match_count = next((item["count"] for item in counts if item["category"] == PERSON_MATCH_CATEGORY), 0)
    top_category = max(counts, key=lambda item: item["count"], default={"category": "-", "count": 0})
    return {
        "counts": counts,
        "recent_images": recent_images,
        "total_images": total_images,
        "uploads_last_20": len(uploads[:20]),
        "logins_last_20": len(logins[:20]),
        "duplicate_count": duplicate_count,
        "person_match_count": person_match_count,
        "top_category": top_category,
    }


def get_category_breakdown() -> list[dict]:
    counts, _, total_images = get_dashboard_data(limit=0)
    breakdown = []
    for item in counts:
        percent = round((item["count"] / total_images) * 100) if total_images else 0
        breakdown.append({**item, "percent": percent})
    return breakdown


def filter_audit_logs(query: str = "", action: str = "all", limit: int = 40) -> list[dict]:
    logs = sorted(load_audit_logs(), key=lambda entry: entry.get("timestamp", ""), reverse=True)
    normalized_query = query.strip().lower()
    filtered = []
    for entry in logs:
        if action != "all" and entry.get("action") != action:
            continue
        haystack = " ".join(
            str(entry.get(key, "")) for key in ("timestamp", "action", "actor", "target", "details")
        ).lower()
        if normalized_query and normalized_query not in haystack:
            continue
        filtered.append(entry)
        if len(filtered) >= limit:
            break
    return filtered


def get_audit_actions() -> list[str]:
    actions = {entry.get("action", "") for entry in load_audit_logs() if entry.get("action")}
    return sorted(actions)


def slugify_name(value: str) -> str:
    cleaned = secure_filename(value).strip("._-").lower()
    return cleaned or f"person-{uuid.uuid4().hex[:6]}"


def get_named_person_dir(owner_username: str, person_slug: str) -> Path:
    return NAMED_PEOPLE_FOLDER / owner_username / person_slug


def list_person_profiles(owner_username: Optional[str] = None) -> list[dict]:
    profiles = load_person_profiles()
    if owner_username is not None:
        profiles = [profile for profile in profiles if profile.get("owner_username") == owner_username]
    return sorted(profiles, key=lambda item: (item.get("owner_username", ""), item.get("person_name", "").lower()))


def build_named_person_recent_item(profile: dict, image_path: Path) -> Optional[dict]:
    try:
        path_stat = image_path.stat()
        return {
            "mtime": path_stat.st_mtime,
            "name": image_path.name,
            "category": f"person:{profile.get('person_name', 'unknown')}",
            "size_kb": max(1, round(path_stat.st_size / 1024)),
            "url": url_for(
                "named_person_file",
                owner_username=profile["owner_username"],
                person_slug=profile["person_slug"],
                filename=image_path.name,
            ),
        }
    except Exception:
        return None


def get_user_named_person_data(owner_username: str, limit: int = 8) -> tuple[list[dict], list[dict], int]:
    profiles = list_person_profiles(owner_username)
    summary = []
    recent = []
    total = 0

    for profile in profiles:
        person_dir = get_named_person_dir(owner_username, profile["person_slug"])
        image_files = []
        try:
            files = [path for path in person_dir.iterdir() if path.is_file()]
            image_files = [
                path for path in files if path.suffix.lower() in ALLOWED_EXTENSIONS and not path.name.startswith("_reference_")
            ]
        except Exception:
            image_files = []

        image_count = len(image_files)
        total += image_count
        profile["image_count"] = image_count
        summary.append(profile)

        for image_path in image_files:
            item = build_named_person_recent_item(profile, image_path)
            if item is not None:
                recent.append(item)

    recent.sort(key=lambda item: item["mtime"], reverse=True)
    return summary, recent[:limit], total


def create_person_profile(owner_username: str, person_name: str, reference_file) -> tuple[bool, str]:
    safe_name = secure_filename(reference_file.filename or "")
    if not person_name.strip():
        return False, "Please enter a person name."
    if not safe_name or not is_allowed_file(safe_name):
        return False, "Please upload a supported reference image."

    temp_path = unique_path(UPLOAD_FOLDER, f"profile_{uuid.uuid4().hex[:8]}_{safe_name}")
    profiles = load_person_profiles()
    existing_slugs = {
        profile["person_slug"] for profile in profiles if profile.get("owner_username") == owner_username
    }
    person_slug = slugify_name(person_name)
    while person_slug in existing_slugs:
        person_slug = f"{person_slug}-{uuid.uuid4().hex[:4]}"

    try:
        reference_file.save(temp_path)
        embedding = get_image_embedding(str(temp_path))
        if embedding is None:
            return False, "Reference image could not be processed."

        destination_dir = get_named_person_dir(owner_username, person_slug)
        destination_dir.mkdir(parents=True, exist_ok=True)
        reference_path = unique_path(destination_dir, f"_reference_{safe_name}")
        shutil.copyfile(temp_path, reference_path)

        profiles.append(
            {
                "id": uuid.uuid4().hex,
                "owner_username": owner_username,
                "person_name": person_name.strip(),
                "person_slug": person_slug,
                "reference_path": str(reference_path.relative_to(BASE_DIR)),
                "embedding": [float(value) for value in embedding.tolist()],
                "created_at": datetime.utcnow().isoformat(timespec="seconds"),
            }
        )
        save_person_profiles(profiles)
        return True, f"Named person '{person_name.strip()}' saved for {owner_username}."
    finally:
        if temp_path.exists():
            try:
                temp_path.unlink()
            except Exception:
                pass


def find_named_person_match(image_path: Path, owner_username: str) -> Optional[tuple[dict, float]]:
    best_match: Optional[tuple[dict, float]] = None
    for profile in list_person_profiles(owner_username):
        embedding_values = profile.get("embedding")
        if not isinstance(embedding_values, list) or not embedding_values:
            continue
        try:
            import torch

            reference_embedding = torch.tensor(embedding_values, dtype=torch.float32)
        except Exception:
            continue

        score = compare_with_reference(str(image_path), reference_embedding)
        if score is None or score < NAMED_PERSON_THRESHOLD:
            continue
        if best_match is None or score > best_match[1]:
            best_match = (profile, float(score))
    return best_match


def current_user() -> Optional[dict]:
    user_id = session.get("user_id")
    if not user_id:
        return None
    return get_user_by_id(int(user_id))


def login_required(view):
    @functools.wraps(view)
    def wrapped_view(*args, **kwargs):
        if g.user is None:
            flash("Please log in to continue.")
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped_view


def admin_required(view):
    @functools.wraps(view)
    @login_required
    def wrapped_view(*args, **kwargs):
        if g.user["role"] != "admin":
            flash("Admin access is required for that page.")
            return redirect(url_for("dashboard"))
        return view(*args, **kwargs)

    return wrapped_view


def is_allowed_file(filename: str) -> bool:
    return Path(filename).suffix.lower() in ALLOWED_EXTENSIONS


def get_unsupported_file_reason(filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix in BASE_ALLOWED_EXTENSIONS and suffix not in ALLOWED_EXTENSIONS:
        return f"{suffix or 'That'} format is not available in this runtime"
    return "Unsupported file type"


def unique_path(directory: Path, filename: str) -> Path:
    path = directory / filename
    if not path.exists():
        return path

    stem = path.stem
    suffix = path.suffix
    while True:
        candidate = directory / f"{stem}_{uuid.uuid4().hex[:8]}{suffix}"
        if not candidate.exists():
            return candidate


def compute_dhash(image_path: Path, hash_size: int = 8) -> Optional[int]:
    try:
        with Image.open(image_path) as img:
            grayscale = img.convert("L").resize((hash_size + 1, hash_size))
            pixels = list(grayscale.getdata())

        difference_bits = 0
        for row in range(hash_size):
            row_offset = row * (hash_size + 1)
            for col in range(hash_size):
                left_pixel = pixels[row_offset + col]
                right_pixel = pixels[row_offset + col + 1]
                difference_bits = (difference_bits << 1) | (1 if left_pixel > right_pixel else 0)
        return difference_bits
    except Exception:
        return None


def compute_file_hash(image_path: Path, chunk_size: int = 1024 * 1024) -> Optional[str]:
    try:
        digest = hashlib.sha256()
        with image_path.open("rb") as file_obj:
            while True:
                chunk = file_obj.read(chunk_size)
                if not chunk:
                    break
                digest.update(chunk)
        return digest.hexdigest()
    except Exception:
        return None


def hamming_distance(hash_a: int, hash_b: int) -> int:
    xor_value = int(hash_a) ^ int(hash_b)
    return bin(xor_value).count("1")


def build_existing_hash_index() -> Tuple[List[Tuple[int, str]], List[Tuple[str, str]]]:
    perceptual_hashes: List[Tuple[int, str]] = []
    file_hashes: List[Tuple[str, str]] = []
    search_dirs = [SORTED_FOLDER / category for category in CATEGORY_ORDER]
    search_dirs.append(NAMED_PEOPLE_FOLDER)

    for root_dir in search_dirs:
        if not root_dir.exists():
            continue
        for path in root_dir.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in ALLOWED_EXTENSIONS:
                continue
            if path.name.startswith("_reference_"):
                continue
            relative_path = str(path.relative_to(BASE_DIR))
            file_hash = compute_file_hash(path)
            if file_hash is not None:
                file_hashes.append((file_hash, relative_path))
            image_hash = compute_dhash(path)
            if image_hash is None:
                continue
            perceptual_hashes.append((image_hash, relative_path))
    return perceptual_hashes, file_hashes


def find_duplicate_target(
    candidate_hash: Optional[int],
    candidate_file_hash: Optional[str],
    known_hashes: List[Tuple[int, str]],
    known_file_hashes: List[Tuple[str, str]],
) -> Optional[Tuple[str, str]]:
    if candidate_file_hash is not None:
        for existing_file_hash, existing_path in known_file_hashes:
            if candidate_file_hash == existing_file_hash:
                return existing_path, "Exact duplicate"

    if candidate_hash is None:
        return None

    for existing_hash, existing_path in known_hashes:
        if hamming_distance(candidate_hash, existing_hash) <= DUPLICATE_DISTANCE_THRESHOLD:
            return existing_path, "Similar image"
    return None


def get_dashboard_data(limit: int = 10) -> tuple[list[dict], list[dict], int]:
    counts = []
    recent = []
    total_images = 0

    for category in CATEGORY_ORDER:
        category_dir = SORTED_FOLDER / category
        image_files = []
        try:
            files = [path for path in category_dir.iterdir() if path.is_file()]
            image_files = [path for path in files if path.suffix.lower() in ALLOWED_EXTENSIONS]
        except Exception:
            image_files = []

        image_count = len(image_files)
        total_images += image_count
        counts.append({"category": category, "count": image_count})

        for path in image_files:
            try:
                path_stat = path.stat()
                recent.append(
                    {
                        "mtime": path_stat.st_mtime,
                        "name": path.name,
                        "category": category,
                        "size_kb": max(1, round(path_stat.st_size / 1024)),
                        "url": url_for("sorted_file", category=category, filename=path.name),
                    }
                )
            except Exception:
                continue

    recent.sort(key=lambda item: item["mtime"], reverse=True)
    return counts, recent[:limit], total_images


def build_batch_summary(results: list[dict]) -> dict:
    processed_items = [item for item in results if item.get("status") != "skipped"]
    skipped_items = [item for item in results if item.get("status") == "skipped"]

    per_category = {category: 0 for category in CATEGORY_ORDER}
    for item in processed_items:
        category = item.get("category", DEFAULT_CATEGORY)
        per_category[category] = per_category.get(category, 0) + 1

    return {
        "sorted_count": len(processed_items),
        "skipped_count": len(skipped_items),
        "total_count": len(results),
        "per_category": per_category,
    }


ensure_directories()
init_db()
ensure_default_admin()


@app.before_request
def load_logged_in_user() -> None:
    g.user = current_user()


@app.context_processor
def inject_auth_context() -> dict:
    return {"current_user": g.get("user"), "current_year": datetime.utcnow().year}


@app.errorhandler(RequestEntityTooLarge)
def handle_file_too_large(_error):
    flash(f"Upload too large. Max total upload size is {MAX_UPLOAD_MB} MB per request.")
    if g.get("user") is None:
        return redirect(url_for("login"))
    return redirect(url_for("dashboard"))


@app.route("/")
def index():
    if g.user is None:
        return redirect(url_for("login"))
    return redirect(url_for("admin_dashboard" if g.user["role"] == "admin" else "dashboard"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user is not None:
        return redirect(url_for("admin_dashboard" if g.user["role"] == "admin" else "dashboard"))

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        user = get_user_by_username(username)

        if not username or not password:
            flash("Please enter both username and password.")
        elif user is None or not check_password_hash(user["password_hash"], password):
            flash("Invalid login ID or password.")
        else:
            session.clear()
            session["user_id"] = int(user["id"])
            append_audit_log("login", actor=user["username"], target=user["role"], details="Successful login")
            flash(f"Welcome back, {user['username']}.")
            next_url = request.args.get("next")
            if next_url and next_url.startswith("/"):
                return redirect(next_url)
            return redirect(url_for("admin_dashboard" if user["role"] == "admin" else "dashboard"))

    return render_template(
        "login.html",
        default_admin_username=DEFAULT_ADMIN_USERNAME,
        default_admin_password=DEFAULT_ADMIN_PASSWORD,
    )


@app.route("/register", methods=["GET", "POST"])
def register():
    if g.user is not None:
        return redirect(url_for("admin_dashboard" if g.user["role"] == "admin" else "dashboard"))

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        if len(username) < 3:
            flash("Username must be at least 3 characters long.")
        elif len(password) < 6:
            flash("Password must be at least 6 characters long.")
        elif password != confirm_password:
            flash("Passwords do not match.")
        elif not create_user(username, password, role="user"):
            flash("That login ID is already in use.")
        else:
            append_audit_log("register_user", actor=username, target="user", details="Self-service account created")
            flash("Account created successfully. Please log in.")
            return redirect(url_for("login"))

    return render_template("register.html")


@app.route("/logout")
@login_required
def logout():
    username = g.user["username"]
    session.clear()
    append_audit_log("logout", actor=username, details="User logged out")
    flash("You have been logged out.")
    return redirect(url_for("login"))


@app.route("/dashboard")
@login_required
def dashboard():
    counts, recent_images, total_images = get_dashboard_data()
    named_profiles, named_recent_images, named_total_images = get_user_named_person_data(g.user["username"])
    return render_template(
        "upload.html",
        dashboard_counts=counts,
        recent_images=recent_images,
        total_images=total_images,
        named_profiles=named_profiles,
        named_recent_images=named_recent_images,
        named_total_images=named_total_images,
        named_person_threshold=NAMED_PERSON_THRESHOLD,
        model_ready=is_model_ready(),
        max_upload_mb=MAX_UPLOAD_MB,
        person_match_threshold=PERSON_MATCH_THRESHOLD,
        reference_image_name="",
    )


@app.route("/people/add", methods=["POST"])
@login_required
def add_person_profile():
    person_name = (request.form.get("person_name") or "").strip()
    target_username = (request.form.get("target_username") or g.user["username"]).strip()
    reference_file = request.files.get("person_profile_reference")

    if g.user["role"] != "admin":
        target_username = g.user["username"]

    if get_user_by_username(target_username) is None:
        flash("Selected login ID does not exist.")
        return redirect(url_for("admin_dashboard" if g.user["role"] == "admin" else "dashboard"))

    if reference_file is None or not (reference_file.filename or "").strip():
        flash("Please upload a reference image for the named person.")
        return redirect(url_for("admin_dashboard" if g.user["role"] == "admin" else "dashboard"))

    ok, message = create_person_profile(target_username, person_name, reference_file)
    if ok:
        append_audit_log(
            "create_person_profile",
            actor=g.user["username"],
            target=target_username,
            details=person_name,
        )
        flash(message)
    else:
        flash(message)

    return redirect(url_for("admin_dashboard" if g.user["role"] == "admin" else "dashboard"))


@app.route("/admin", methods=["GET", "POST"])
@admin_required
def admin_dashboard():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        role = (request.form.get("role") or "user").strip().lower()

        if role not in {"admin", "user"}:
            flash("Invalid role selected.")
        elif len(username) < 3:
            flash("Username must be at least 3 characters long.")
        elif len(password) < 6:
            flash("Password must be at least 6 characters long.")
        elif not create_user(username, password, role=role):
            flash("That login ID is already in use.")
        else:
            append_audit_log(
                "create_user",
                actor=g.user["username"],
                target=username,
                details=f"Created {role} account",
            )
            flash(f"{role.title()} account created for {username}.")
            return redirect(url_for("admin_dashboard"))

    user_query = (request.args.get("user_search") or "").strip()
    user_role = (request.args.get("user_role") or "all").strip().lower()
    audit_query = (request.args.get("audit_search") or "").strip()
    audit_action = (request.args.get("audit_action") or "all").strip().lower()
    metrics = get_admin_metrics()
    return render_template(
        "admin.html",
        user_counts=get_user_counts(),
        users=filter_users(user_query, user_role),
        all_users=list_users(),
        user_query=user_query,
        user_role=user_role,
        dashboard_counts=metrics["counts"],
        recent_images=metrics["recent_images"],
        total_images=metrics["total_images"],
        admin_metrics=metrics,
        category_breakdown=get_category_breakdown(),
        rbac_summary=get_rbac_summary(),
        audit_logs=filter_audit_logs(audit_query, audit_action),
        audit_query=audit_query,
        audit_action=audit_action,
        audit_actions=get_audit_actions(),
        person_profiles=list_person_profiles(),
        named_person_threshold=NAMED_PERSON_THRESHOLD,
        default_admin_username=DEFAULT_ADMIN_USERNAME,
    )


@app.route("/sorted/<category>/<path:filename>")
@login_required
def sorted_file(category: str, filename: str):
    if category not in CATEGORY_ORDER:
        abort(404)
    return send_from_directory(SORTED_FOLDER / category, filename)


@app.route("/named-person/<owner_username>/<person_slug>/<path:filename>")
@login_required
def named_person_file(owner_username: str, person_slug: str, filename: str):
    if g.user["role"] != "admin" and g.user["username"] != owner_username:
        abort(403)
    directory = get_named_person_dir(owner_username, person_slug)
    if not directory.exists():
        abort(404)
    return send_from_directory(directory, filename)


@app.route("/upload", methods=["POST"])
@login_required
def upload():
    model_ready = is_model_ready()
    if not model_ready:
        error_text = get_model_error()
        if error_text:
            flash(f"AI model not loaded: {error_text}")
        else:
            flash("AI model is not loaded. Files will be saved in 'others' until model download succeeds.")

    files = request.files.getlist("files")
    if not files:
        flash("Please select at least one image.")
        return redirect(url_for("dashboard"))

    reference_embedding = None
    reference_image_name = ""
    reference_file = request.files.get("person_reference")
    if reference_file and (reference_file.filename or "").strip():
        reference_image_name = secure_filename(reference_file.filename)
        if reference_image_name and is_allowed_file(reference_image_name):
            reference_tmp_path = unique_path(UPLOAD_FOLDER, f"ref_{uuid.uuid4().hex[:8]}_{reference_image_name}")
            try:
                reference_file.save(reference_tmp_path)
                reference_embedding = get_image_embedding(str(reference_tmp_path))
                if reference_embedding is None:
                    flash("Reference person image could not be processed. Person matching was skipped.")
            finally:
                if reference_tmp_path.exists():
                    try:
                        reference_tmp_path.unlink()
                    except Exception:
                        pass
        else:
            flash(f"Reference person image could not be used: {get_unsupported_file_reason(reference_image_name)}. Person matching was skipped.")

    known_hashes, known_file_hashes = build_existing_hash_index()
    results = []
    for file in files:
        original_name = file.filename or ""
        if not original_name.strip():
            continue

        safe_name = secure_filename(original_name)
        if not safe_name:
            results.append({"name": original_name, "status": "skipped", "reason": "Invalid filename"})
            continue

        if not is_allowed_file(safe_name):
            results.append({"name": safe_name, "status": "skipped", "reason": get_unsupported_file_reason(safe_name)})
            continue

        upload_path = None
        try:
            upload_path = unique_path(UPLOAD_FOLDER, safe_name)
            file.save(upload_path)

            image_hash = compute_dhash(upload_path)
            file_hash = compute_file_hash(upload_path)
            duplicate_match = None
            reason = ""
            if image_hash is not None or file_hash is not None:
                duplicate_match = find_duplicate_target(image_hash, file_hash, known_hashes, known_file_hashes)

            if duplicate_match:
                duplicate_of, duplicate_kind = duplicate_match
                category = DUPLICATE_CATEGORY
                status = "duplicate"
                reason = f"{duplicate_kind}: {duplicate_of}"
                destination_dir = SORTED_FOLDER / category
            else:
                named_person_match = find_named_person_match(upload_path, g.user["username"])
                if named_person_match is not None:
                    matched_profile, similarity_score = named_person_match
                    category = f"person:{matched_profile['person_name']}"
                    status = "person-match"
                    reason = f"Named person match score: {similarity_score:.3f}"
                    destination_dir = get_named_person_dir(g.user["username"], matched_profile["person_slug"])
                elif reference_embedding is not None:
                    similarity_score = compare_with_reference(str(upload_path), reference_embedding)
                    if similarity_score is not None and similarity_score >= PERSON_MATCH_THRESHOLD:
                        category = PERSON_MATCH_CATEGORY
                        status = "person-match"
                        reason = f"Reference match score: {similarity_score:.3f}"
                        destination_dir = SORTED_FOLDER / category
                    else:
                        category = classify_image(str(upload_path))
                        status = "sorted"
                        destination_dir = SORTED_FOLDER / category
                else:
                    category = classify_image(str(upload_path))
                    status = "sorted"
                    destination_dir = SORTED_FOLDER / category

            destination_dir.mkdir(parents=True, exist_ok=True)
            destination_path = unique_path(destination_dir, safe_name)
            upload_path.replace(destination_path)

            if image_hash is not None:
                known_hashes.append((image_hash, str(destination_path.relative_to(BASE_DIR))))
            if file_hash is not None:
                known_file_hashes.append((file_hash, str(destination_path.relative_to(BASE_DIR))))

            results.append(
                {
                    "name": safe_name,
                    "status": status,
                    "category": category,
                    "path": str(destination_path.relative_to(BASE_DIR)),
                    "reason": reason,
                }
            )
        except Exception as exc:
            if upload_path and upload_path.exists():
                try:
                    upload_path.unlink()
                except Exception:
                    pass

            results.append(
                {
                    "name": safe_name,
                    "status": "skipped",
                    "category": "-",
                    "path": "",
                    "reason": f"Processing failed: {str(exc)}",
                }
            )

    if not results:
        flash("No valid files were uploaded.")
        return redirect(url_for("dashboard"))

    batch_summary = build_batch_summary(results)
    append_audit_log(
        "upload_batch",
        actor=g.user["username"],
        target=f"{len(results)} file(s)",
        details=(
            f"sorted={batch_summary['sorted_count']}, "
            f"skipped={batch_summary['skipped_count']}, "
            f"reference={'yes' if reference_embedding is not None else 'no'}"
        ),
    )
    counts, recent_images, total_images = get_dashboard_data()
    named_profiles, named_recent_images, named_total_images = get_user_named_person_data(g.user["username"])

    return render_template(
        "upload.html",
        results=results,
        batch_summary=batch_summary,
        dashboard_counts=counts,
        recent_images=recent_images,
        total_images=total_images,
        named_profiles=named_profiles,
        named_recent_images=named_recent_images,
        named_total_images=named_total_images,
        named_person_threshold=NAMED_PERSON_THRESHOLD,
        model_ready=model_ready,
        max_upload_mb=MAX_UPLOAD_MB,
        person_match_threshold=PERSON_MATCH_THRESHOLD,
        reference_image_name=reference_image_name,
    )


if __name__ == "__main__":
    ensure_directories()
    app.run(debug=True)
