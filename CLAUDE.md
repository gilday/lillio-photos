# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

This is a Python CLI tool for downloading photos and videos from Lillio (formerly HiMama), a daycare communication platform. The tool authenticates with Lillio's API, retrieves a child's activity feed, and saves media locally with proper EXIF metadata. It is a sibling project to `brightwheel-photos`, which does the same thing for the Brightwheel platform.

## Development Commands

### Package Management
This project uses `uv` for package management (with fallback to Poetry).

```bash
# Install dependencies
uv sync

# Run the CLI tool
uv run lillio-photos

# Run tests
uv run pytest

# Format code with black
uv run black lillio_photos tests

# Lint code
uv run pylint lillio_photos
```

### Poetry Alternative Commands
If using Poetry instead of uv:

```bash
poetry install
poetry run lillio-photos
poetry run pytest
poetry run black lillio_photos tests
poetry run pylint lillio_photos
```

## Architecture

### Core Components

1. **CLI Entry Point** (`lillio_photos/cli.py`):
   - Main entry point via `main()` function
   - Handles argument parsing and environment variable loading via python-dotenv
   - Manages authentication and orchestrates the photo/video download process

2. **Authentication Flow**:
   - `login()`: GETs the login page to extract the Rails `csrf-token` meta tag, then POSTs credentials as a standard Devise form submission (`user[login]`, `user[password]`). A successful login 302-redirects away from `/login`; landing back on `/login` means the credentials were rejected.
   - Lillio's HTML is served through mod_pagespeed/ngx_pagespeed, which strips quotes from attributes — the csrf-token regex intentionally tolerates both quoted and unquoted markup.
   - No 2FA flow has been observed for this account; unlike Brightwheel, Lillio's login form has no 2FA step to trigger.

3. **Data Retrieval**:
   - `find_accounts()`: Scans the first page of the activity feed to build a `{account_id: child name}` map, since `/all_activities_api` returns activities for *all* children in a household together, distinguished by `account_id` per activity — there's no separate per-child endpoint or session-based child switch to call.
   - `find_activities()`: Generator that paginates through `/all_activities_api?page=N`. Each page groups activities into time-bucket keys (`Today`, `Yesterday`, `Last 7 Days`, `This Month`, a rolling `<Month, Year>` bucket) rather than a flat chronological list, so activities from all buckets on a page are flattened, de-duplicated by `id` (buckets can overlap), and re-sorted by `list_date` descending before being yielded. Pagination ends when a page returns zero activities across all buckets.
   - Activities are saved as JSONL for debugging/archival purposes.

4. **Media Processing**:
   - Photos: `image.url` (and size variants `big`/`timeline`/`thumb`) point directly at an S3 object — sometimes a plain URL, sometimes presigned with `X-Amz-*` query params. Either way a plain unauthenticated GET works; no Lillio session/cookie is required for the S3 domain.
   - Videos: `video.url` is downloaded the same way. **Untested** — no video activity was available in the account used to reverse-engineer this API, so this path is implemented by analogy with the photo path and Brightwheel's video handling, not verified against real data.
   - `build_exif_bytes()`: Constructs EXIF data including timestamps and the activity's `description` field (used as the equivalent of Brightwheel's caption/note — it was empty on every sampled activity, so real-world caption behavior is unconfirmed).

### API Integration

The tool interfaces with Lillio's private API at `app.lillio.com` (Heroku-hosted, Rails app):
- Session-cookie authentication established via the Devise login form; no separate token exchange like Brightwheel's `X-CSRF-Token`/`X-Client-Version` header scheme.
- `X-CSRF-Token` is **not** required for the `GET /all_activities_api` calls this tool makes — Rails only enforces CSRF on unsafe HTTP methods, and this tool never issues any of those.
- Handles paginated, bucketed responses for the activity feed (see `find_activities()` above).

### Configuration

Credentials and settings can be provided via:
1. Environment variables in `.env` file (recommended)
2. Command-line arguments (override env vars)

Supported environment variables:
- `LILLIO_EMAIL`: Account email or username
- `LILLIO_PASSWORD`: Account password
- `LILLIO_DIRECTORY`: Download directory
- `LILLIO_ACCOUNT_ID`: Optional specific child account ID

### Dependencies

Key Python packages:
- `requests`: HTTP client for API interactions
- `Pillow` & `piexif`: Image processing and EXIF manipulation
- `python-dotenv`: Environment variable management
