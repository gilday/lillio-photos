# Lillio Photos

Python script for downloading a child's photos and videos from
[Lillio](https://app.lillio.com) (formerly HiMama).

My kid's daycare uses Lillio to communicate with parents and guardians. The
teachers sent plenty of photos using Lillio. This script downloads them all
so I can keep them.

Each photo's EXIF data includes the original creation date and any caption
attached to the photo as a comment.

## Installation

Install with [uv](https://docs.astral.sh/uv/):

```sh
uv tool install lillio-photos
```

Or with pipx:

```sh
pipx install lillio-photos
```

## Use

### Using Environment Variables (Recommended)

For better security and convenience, you can store your credentials in a `.env` file:

1. Copy the example environment file:
   ```sh
   cp .env.example .env
   ```

2. Edit `.env` and add your credentials:
   ```env
   LILLIO_EMAIL=your.email@example.com
   LILLIO_PASSWORD=your_password_here
   LILLIO_DIRECTORY=~/Photos/lillio
   # Optional: specify child account ID if you have multiple children
   # LILLIO_ACCOUNT_ID=account_id_here
   ```

3. Run the tool (it will automatically load credentials from `.env`):
   ```sh
   lillio-photos
   ```

### Using Command Line Arguments

Alternatively, you can provide credentials via command line:

```sh
lillio-photos --email <lillio-account-email> --password <lillio-account-password> --directory ~/Photos/lillio
```

Note: Command line arguments will override any values set in the `.env` file.

The program will exit when all the photos have been saved.

## Known limitations

Lillio's activity feed API did not return any video posts while this tool
was reverse-engineered, so video downloading is implemented by analogy with
photo downloading but hasn't been exercised against a real video activity.
If video downloads fail for you, please open an issue with the error output
(redacting any URLs that look like signed credentials).
