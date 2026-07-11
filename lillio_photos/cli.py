#!/usr/bin/env python3

import argparse
import getpass
import json
import re
from datetime import datetime, timezone
import io
import os
import sys
import time
from urllib.parse import urlparse
import piexif
from PIL import Image
import requests
from dotenv import load_dotenv

BASE_URL = "https://app.lillio.com"
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.5.2 Safari/605.1.15"


class LoginError(Exception):
    """Raised when Lillio rejects the supplied credentials"""


def main():
    """Runs lillio_photos cli"""
    # Load environment variables from .env file
    load_dotenv()

    parser = argparse.ArgumentParser(description="Download photos from Lillio")
    parser.add_argument(
        "--email",
        default=os.getenv("LILLIO_EMAIL"),
        help="email or username used for Lillio account (or set LILLIO_EMAIL in .env)"
    )
    parser.add_argument(
        "--password",
        default=os.getenv("LILLIO_PASSWORD"),
        help="password used for Lillio account (or set LILLIO_PASSWORD in .env)"
    )
    parser.add_argument(
        "--directory",
        default=os.getenv("LILLIO_DIRECTORY", "./photos"),
        help="directory in which to save the photos (or set LILLIO_DIRECTORY in .env)"
    )
    parser.add_argument(
        "--account-id",
        default=os.getenv("LILLIO_ACCOUNT_ID"),
        help="Lillio child account ID (or set LILLIO_ACCOUNT_ID in .env)"
    )
    parser.add_argument("--since", help="Skip any photos before a given YYYY-MM-DD")
    parser.add_argument("--before", help="Skip any photos after a given YYYY-MM-DD")
    parser.add_argument(
        "--skip-existing",
        action="store_true",
        help="Skip any existing photos or videos",
    )
    args = parser.parse_args()

    # Validate required credentials
    if not args.email:
        print("Error: Email is required. Provide via --email or LILLIO_EMAIL in .env", file=sys.stderr)
        sys.exit(1)
    if not args.password:
        args.password = getpass.getpass("Lillio password: ")
    if not args.password:
        print("Error: Password is required. Provide via --password, LILLIO_PASSWORD in .env, or the prompt", file=sys.stderr)
        sys.exit(1)
    if not args.directory:
        print("Error: Directory is required. Provide via --directory or LILLIO_DIRECTORY in .env", file=sys.stderr)
        sys.exit(1)

    os.makedirs(args.directory, exist_ok=True)
    with requests.Session() as s:
        try:
            login(s, args.email, args.password)
        except LoginError:
            print("Login failed", file=sys.stderr)
            sys.exit(1)

        # try to find the account (child) id if not provided
        account_id = args.account_id
        if not account_id:
            accounts = find_accounts(s)
            if len(accounts) > 1:
                print("Multiple children detected: pick one", file=sys.stderr)
                for acc_id, name in accounts.items():
                    print(f"{acc_id} {name}", file=sys.stderr)
                sys.exit(1)
            account_id = next(iter(accounts))

        # find and save all photos for the account
        try:
            with open(f"account-{account_id}-activities.jsonl", "w", encoding="utf-8") as raw_fh:
                for activity in find_activities(s, account_id, args.since):
                    json.dump(activity, raw_fh)
                    raw_fh.write("\n")
                    # Skip if less than since argument
                    if args.since:
                        event_date = activity_date(activity)
                        since = datetime.strptime(args.since, "%Y-%m-%d")
                        if event_date.replace(tzinfo=None) < since:
                            continue

                    # Skip if greater than before argument
                    if args.before:
                        event_date = activity_date(activity)
                        before = datetime.strptime(args.before, "%Y-%m-%d")
                        if event_date.replace(tzinfo=None) > before:
                            continue

                    if activity["image"] is not None and activity["image"].get("url"):
                        url = activity["image"]["url"]
                        path = filename_for(url, activity["activity_file_id"])
                        created_at = parse_activity_date(activity["created_at"])
                        if args.skip_existing is True and os.path.isfile(
                            f"{args.directory}/{path}"
                        ):
                            print(
                                f"skipping download of photo {created_at}, file exists already"
                            )
                            continue

                        # grab it
                        try:
                            content = fetch_with_retries(lambda url=url: get_bytes(s, url))
                        except requests.exceptions.RequestException as err:
                            print(
                                f"failed to download photo from {created_at}: {err}. Skipping.",
                                file=sys.stderr,
                            )
                            continue
                        image = Image.open(io.BytesIO(content))
                        comment = activity["description"]
                        exif = build_exif_bytes(image, created_at, comment)
                        image.save(
                            "{directory}/{path}".format(
                                directory=args.directory, path=path
                            ),
                            exif=exif,
                        )
                        print(f"downloaded photo from {created_at}")
                    elif activity["video"] is not None and activity["video"].get("url"):
                        url = activity["video"]["url"]
                        path = filename_for(url, activity["activity_file_id"], default_ext=".mp4")
                        created_at = parse_activity_date(activity["created_at"])
                        if args.skip_existing is True and os.path.isfile(
                            f"{args.directory}/{path}"
                        ):
                            print(
                                f"skipping download of video {created_at}, file exists already"
                            )
                            continue

                        dest = "{directory}/{path}".format(
                            directory=args.directory, path=path
                        )
                        try:
                            fetch_with_retries(lambda url=url, dest=dest: download_video(s, url, dest))
                        except requests.exceptions.RequestException as err:
                            print(
                                f"failed to download video from {created_at}: {err}. Skipping.",
                                file=sys.stderr,
                            )
                            continue
                        print(f"downloaded video from {created_at} from {url}")
        except KeyboardInterrupt:
            print("\nDownload interrupted by user. Exiting gracefully.", file=sys.stderr)
            sys.exit(130)  # Standard exit code for SIGINT


def login(s, email, password):
    """Login to Lillio and update the given requests session"""
    s.headers.update({"User-Agent": USER_AGENT})

    r = s.get(f"{BASE_URL}/login")
    r.raise_for_status()
    # Lillio serves pagespeed-minified HTML with unquoted attributes, so match
    # the csrf-token meta tag loosely rather than relying on quote characters.
    match = re.search(
        r'name=["\']?csrf-token["\']?\s+content=["\']?([^"\'\s/>]+)', r.text
    )
    if not match:
        raise RuntimeError("Could not find csrf-token on Lillio login page")
    authenticity_token = match.group(1)

    login_data = {
        "authenticity_token": authenticity_token,
        "user[login]": email,
        "user[password]": password,
        "commit": "Log in",
    }
    r = s.post(f"{BASE_URL}/login", data=login_data)
    r.raise_for_status()
    if "/login" in r.url:
        raise LoginError("Lillio rejected the supplied credentials")


def find_accounts(s):
    """Returns a dict of {account_id: full_name} for all children visible in the activity feed"""
    accounts = {}
    r = s.get(f"{BASE_URL}/all_activities_api", params={"page": 1}, headers={"Accept": "application/json"})
    r.raise_for_status()
    data = r.json()
    for entries in data["intervals"].values():
        for entry in entries:
            activity = entry["activity"]
            account = activity["account_user"]["account"]
            accounts[str(activity["account_id"])] = f"{account['fname']} {account['lname']}"
    return accounts


def find_activities(s, account_id, arg_since=None):
    """Generator that returns all activities for the given account (child), newest first"""
    since = datetime.strptime(arg_since, "%Y-%m-%d") if arg_since else None
    page = 1
    seen_ids = set()

    while True:
        r = s.get(
            f"{BASE_URL}/all_activities_api",
            params={"page": page},
            headers={"Accept": "application/json"},
        )
        r.raise_for_status()
        data = r.json()

        activities = []
        for entries in data["intervals"].values():
            for entry in entries:
                activity = entry["activity"]
                if activity["id"] in seen_ids:
                    continue
                seen_ids.add(activity["id"])
                activities.append(activity)

        if len(activities) <= 0:
            break

        activities.sort(key=activity_date, reverse=True)

        for activity in activities:
            if since:
                event_date = activity_date(activity).replace(tzinfo=None)
                if event_date < since:
                    return
            if str(activity["account_id"]) != str(account_id):
                continue
            yield activity
        page += 1


def fetch_with_retries(fetch, retries=3, backoff_seconds=2):
    """Calls fetch() with retries on transient network errors during bulk downloads"""
    for attempt in range(1, retries + 1):
        try:
            return fetch()
        except requests.exceptions.RequestException as err:
            if attempt == retries:
                raise
            print(
                f"  download error ({err}); retrying ({attempt}/{retries})...",
                file=sys.stderr,
            )
            time.sleep(backoff_seconds * attempt)
    return None


def get_bytes(s, url):
    """GETs a URL and returns its body, raising for non-2xx responses"""
    r = s.get(url)
    r.raise_for_status()
    return r.content


def download_video(s, url, dest):
    """Streams a video URL to dest, raising for non-2xx responses"""
    r = s.get(url, stream=True)
    r.raise_for_status()
    with open(dest, "wb") as f:
        for chunk in r.iter_content(chunk_size=8192):
            f.write(chunk)


def parse_activity_date(value):
    """Parses a Lillio ISO8601 timestamp with a colon-separated UTC offset"""
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%f%z")


def activity_date(activity):
    """Returns the best available timestamp for an activity.

    Some activities (e.g. milestones) have a null list_date, so fall back to
    created_at, which every observed activity has populated.
    """
    return parse_activity_date(activity["list_date"] or activity["created_at"])


def filename_for(url, activity_file_id, default_ext=".jpg"):
    """Builds a stable, collision-free filename from an activity's media URL"""
    path = urlparse(url).path
    _, ext = os.path.splitext(path)
    if not ext:
        ext = default_ext
    return f"{activity_file_id}{ext}"


def build_exif_bytes(image, created_date, comment):
    """Given an image, a created date, and a comment, builds EXIF byte buffer"""
    exif_date_utc_colons = created_date.astimezone(timezone.utc).strftime(
        "%Y:%m:%d %H:%M:%S"
    )
    exif_offset_utc = "+00:00"
    try:
        exif = piexif.load(image.info["exif"])
    except KeyError:
        exif = {"0th": {}, "Exif": {}}
    exif["0th"][piexif.ImageIFD.DateTime] = exif_date_utc_colons.encode("utf-8")
    exif["0th"][piexif.ImageIFD.TimeZoneOffset] = exif_offset_utc.encode("utf-8")
    exif["Exif"][piexif.ExifIFD.OffsetTime] = exif_offset_utc.encode("utf-8")

    exif["Exif"][piexif.ExifIFD.DateTimeOriginal] = exif_date_utc_colons.encode("utf-8")
    exif["Exif"][piexif.ExifIFD.OffsetTimeOriginal] = exif_offset_utc.encode("utf-8")

    exif["Exif"][piexif.ExifIFD.DateTimeDigitized] = exif_date_utc_colons.encode(
        "utf-8"
    )
    exif["Exif"][piexif.ExifIFD.OffsetTimeDigitized] = exif_offset_utc.encode("utf-8")

    if comment:
        exif["0th"][piexif.ImageIFD.ImageDescription] = comment.encode("utf-8")
    return piexif.dump(exif)


if __name__ == "__main__":
    main()
