#!/bin/bash
# tag_import_photos.sh file1 file2 ...
# Prompt for comma‑separated tags per grouped set, then import/tag in Photos.
# Future: ACTION can be extended beyond Photos import (currently only photos).
# Requires: Photos automation permission + Full Disk Access for Terminal (or your shell).

set -euo pipefail

if [ "$#" -lt 1 ]; then
  echo "Usage: $0 <files...>"
  exit 1
fi

ACTION="${ACTION:-photos}"
SUGGESTED_JSON=$(python3 "$HOME/Scripts/photo_tag_suggester.py" --json "$@" || true)

if [ -z "$SUGGESTED_JSON" ]; then
  # fallback: single prompt for all files
  read -p "Enter tags (comma-separated): " TAGS
  GROUP_LINES=$(python3 - <<'PY' "$TAGS" "$@"
import sys, json, os
tags = [t.strip() for t in sys.argv[1].split(",") if t.strip()]
files = [os.path.abspath(p) for p in sys.argv[2:]]
print(f"GROUP::manual")
print("TAGS::" + ",".join(tags))
for f in files:
    print("FILE::" + f)
print("ENDGROUP")
PY
  )
else
  GROUP_LINES=$(python3 - <<'PY' "$SUGGESTED_JSON"
import sys, json, os
data = json.loads(sys.argv[1])
for g in data:
    print(f"GROUP::{g.get('key','')}")
    print("TAGS::" + ",".join(g.get('tags', [])))
    for f in g.get('files', []):
        print("FILE::" + os.path.abspath(f))
    print("ENDGROUP")
PY
  )
fi

process_group() {
  local key="$1"; shift
  local suggested="$1"; shift
  local files=("$@")

  if [ "${#files[@]}" -eq 0 ]; then
    return
  fi

  if [ -z "$suggested" ]; then
    read -p "Enter tags for group [$key] (comma-separated): " TAGS
  else
    echo "Group: $key (${#files[@]} files)"
    echo "Suggested tags: $suggested"
    read -p "Use these tags? [Y/n/edit/skip]: " ANSWER
    case "$ANSWER" in
      [nN]*)
        read -p "Enter tags (comma-separated): " TAGS
        ;;
      [eE]*)
        read -p "Edit tags (comma-separated): " TAGS
        ;;
      [sS]*)
        echo "Skipping group $key"
        return
        ;;
      *)
        TAGS="$suggested"
        ;;
    esac
  fi

  if [ -z "$TAGS" ]; then
    echo "No tags provided for group $key, skipping."
    return
  fi

  if [ "$ACTION" != "photos" ]; then
    echo "Unsupported ACTION=$ACTION for now; only 'photos' is implemented. Skipping group $key."
    return
  fi

  # Import into Photos via AppleScript (POSIX file references) and apply Photos keywords
  osascript - "$TAGS" "${files[@]}" <<'APPLESCRIPT'
on splitText(t, delim)
  set astid to AppleScript's text item delimiters
  set AppleScript's text item delimiters to delim
  set outList to text items of t
  set AppleScript's text item delimiters to astid
  return outList
end splitText

on trimText(t)
  set astid to AppleScript's text item delimiters
  set AppleScript's text item delimiters to {space, tab, return, linefeed}
  set parts to text items of t
  set AppleScript's text item delimiters to ""
  set cleaned to parts as string
  set AppleScript's text item delimiters to astid
  return cleaned
end trimText

on filterTags(tagText)
  if tagText is "" then return {}
  set parts to splitText(tagText, ",")
  set cleaned to {}
  repeat with p in parts
    set t to trimText(p as text)
    if t is not "" then set end of cleaned to t
  end repeat
  return cleaned
end filterTags

on run argv
  if (count of argv) < 2 then return
  set tagText to item 1 of argv
  set fileArgs to items 2 thru -1 of argv
  set theFiles to {}
  set fileCount to (count of fileArgs)
  set idx to 0
  repeat with f in fileArgs
    try
      set idx to idx + 1
      log ("[Photos] Queueing " & idx & "/" & fileCount & ": " & f)
      set end of theFiles to POSIX file f
    on error errMsg
      log ("skip file: " & f & " err: " & errMsg)
    end try
  end repeat
  
  set kwList to filterTags(tagText)

  tell application "Photos"
    activate
    try
      set importedItems to import theFiles skip check duplicates true
      if kwList is not {} then
        set idx to 0
        repeat with anItem in importedItems
          try
            set idx to idx + 1
            log ("[Photos] Tagging " & idx & "/" & (count of importedItems))
            set keywords of anItem to kwList
          end try
        end repeat
      end if
    on error errMsg
      log ("Photos import error: " & errMsg)
    end try
  end tell
end run
APPLESCRIPT

  # Update kernel photo_tags usage counts
  python3 - "$TAGS" <<'PY'
import os, sys, sqlite3
from datetime import datetime
tags = [t.strip() for t in (sys.argv[1].split(",") if len(sys.argv) > 1 else []) if t.strip()]
if not tags:
    sys.exit(0)
db_path = os.path.expanduser("~/Vaults/flatline-codex/_project/kernel.db")
if not os.path.exists(db_path):
    sys.exit(0)
conn = sqlite3.connect(db_path)
cur = conn.cursor()
cur.execute("CREATE TABLE IF NOT EXISTS photo_tags (tag TEXT PRIMARY KEY, usage_count INTEGER DEFAULT 0, last_used TIMESTAMP DEFAULT CURRENT_TIMESTAMP, source TEXT, notes TEXT)")
cur.execute("CREATE INDEX IF NOT EXISTS idx_photo_tags_usage ON photo_tags(usage_count)")
now = datetime.utcnow().isoformat(timespec="seconds")
for t in tags:
    cur.execute(
        """
        INSERT INTO photo_tags (tag, usage_count, last_used, source)
        VALUES (?, 1, ?, 'photos-import')
        ON CONFLICT(tag) DO UPDATE SET usage_count = usage_count + 1, last_used = excluded.last_used
        """,
        (t, now),
    )
conn.commit()
conn.close()
PY
}

current_group=""
current_tags=""
current_files=()

while IFS= read -r line; do
  case "$line" in
    GROUP::*)
      current_group="${line#GROUP::}"
      current_tags=""
      current_files=()
      ;;
    TAGS::*)
      current_tags="${line#TAGS::}"
      ;;
    FILE::*)
      f="${line#FILE::}"
      if [ -f "$f" ]; then
        current_files+=("$f")
      fi
      ;;
    ENDGROUP)
      process_group "$current_group" "$current_tags" "${current_files[@]}"
      current_group=""
      current_tags=""
      current_files=()
      ;;
  esac
done <<< "$GROUP_LINES"
