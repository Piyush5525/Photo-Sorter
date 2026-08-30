# Image Sorting System

Python + Flask web app where users upload images and CLIP AI classifies each image into folders automatically.

## Categories
- animals
- landscapes
- people
- objects
- vehicles
- others (fallback when classification fails)
- person_match (images matching your uploaded reference person)
- duplicates (near-duplicate images)

## Features
- Professional, animated web UI (dark/light, mobile-friendly, respects `prefers-reduced-motion`)
- Multi-file upload support
- AI image classification using `openai/clip-vit-base-patch32`
- Automatic folder creation inside `sorted_images/`
- Interactive drag-and-drop UI with thumbnail previews
- Dashboard counters by category and recent sorted gallery
- Search/filter in latest results table
- Perceptual duplicate detection (similar images moved to `sorted_images/duplicates/`)
- Optional person reference matching (matching photos moved to `sorted_images/person_match/`)
- Safe file handling:
  - Allowed image extensions only (`.jpg`, `.jpeg`, `.png`, `.bmp`, `.gif`, `.webp`, `.tif`, `.tiff`)
  - Collision-safe filenames (no overwrite)
  - Invalid or unsupported files are skipped and shown in results
  - Large upload support (default `200 MB` per request, configurable)

## Project Structure
- `app.py`: Flask server + upload/sorting logic
- `model.py`: CLIP model loading and inference
- `templates/`: Jinja templates
  - `base.html`: shared shell (nav, flash toasts, footer)
  - `login.html` / `register.html`: split-screen auth pages
  - `upload.html`: workspace — drag-drop upload, stat tiles, results table, named people, recent gallery
  - `admin.html`: admin dashboard — metrics, account management, RBAC, audit log
- `static/css/style.css`: design system (dark/light, responsive, reduced-motion aware)
- `static/js/main.js`: dropzone previews, scroll reveals, count-up stats, table filters
- `uploads/`: Temporary uploaded files
- `sorted_images/`: Final categorized output folders

## Setup
1. Create virtual environment:
   `python -m venv venv`
2. Activate it (Windows):
   `venv\Scripts\activate`
3. Install dependencies:
   `pip install -r requirements.txt`
4. Run the app:
   `python app.py`
5. Open:
   `http://localhost:5000`

## Desktop App (No Browser)
1. Activate environment:
   `venv\Scripts\activate`
2. Run:
   `python desktop_app.py`
3. Click `Choose Images` and then `Sort Images`
4. Sorted files are saved in `sorted_images/<category>/`

## How It Works
1. User uploads one or more images.
2. (Optional) User uploads one reference person image.
3. Server saves each image temporarily in `uploads/`.
4. App checks if image is visually similar to previously sorted images.
5. If similar, image goes to `sorted_images/duplicates/`.
6. If not duplicate and reference is provided, app checks similarity with reference person.
7. If person match passes threshold, image goes to `sorted_images/person_match/`.
8. Otherwise, CLIP predicts best category and image goes to `sorted_images/<category>/`.
9. UI shows sorted/skipped status for each file.

## Troubleshooting
- If all files go to `sorted_images/others/`, the AI model was not downloaded yet.
- First run needs internet access to download CLIP model files from Hugging Face.
- After download, files will start going to `animals`, `people`, `vehicles`, etc.
- If you upload very large photos, adjust limits using environment variables:
  - `MAX_UPLOAD_MB` (default `200`) for total request size
  - `MAX_IMAGE_PIXELS` (default `178956970`) for very high-resolution images
