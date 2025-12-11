# Photo Tag Helper

Lightweight tools for tagging and importing batches of images into macOS Photos.

Features:
- Suggests tags from filenames and EXIF (keywords/descriptions), with stopword filtering and style bias.
- Optionally biases toward existing tags in a SQLite `photo_tags` table.
- Groups similar filenames to prompt/confirm tags per group.
- Imports into Photos via AppleScript and applies keywords; tracks tag usage in the DB.
- Configurable min/max tags (cap at 10); JSON output available for other workflows.

## Requirements
- macOS with Photos
- Python 3 (stdlib only); optional `exiftool` for pulling embedded keywords.
- Photos automation permission + Full Disk Access for your shell/terminal to allow import/tagging.

## Usage

Suggest tags (text output):
```bash
python3 photo_tag_suggester.py --min-tags 3 --max-tags 6 /path/to/images/*
```

Suggest with JSON output:
```bash
python3 photo_tag_suggester.py --json /path/to/images/*
```

Group-prompt import into Photos:
```bash
# Prompts per grouped set of similar filenames, then imports and applies keywords.
./tag_import_photos.sh /path/to/images/*
```
- For each group, you'll be asked to accept/edit/enter tags before importing to Photos.
- Set `ACTION=photos` (default). Future actions can be added.

## Configurable options
- `--min-tags` / `--max-tags` (photo_tag_suggester.py): control how many tags to emit (max capped at 10).
- `--kernel-db`: path to a SQLite DB with an optional `photo_tags(tag, usage_count, last_used, source, notes)` table; used to bias tag selection and updated on import.
- Stopwords/style words are defined in the script; adjust as needed.

## Notes
- The importer uses AppleScript to call Photos and set keywords. Ensure your terminal app is allowed in System Settings → Privacy & Security → Automation and Full Disk Access.
- Only immediate image files in provided directories are processed; supported extensions: png, jpg/jpeg, webp, tif/tiff, heic/heif, bmp.

## License
MIT
