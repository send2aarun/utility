# keepaarun

A small private notes app for a household, inspired by Google Keep. It runs as one Node.js service and stores notes in a local JSON file, which makes it simple to host on a Synology NAS with Docker.

## Features

- Household sign-in
- Shared notes for all family members
- Note title, body, colors, labels, pinning, archive, and delete
- Checklist notes
- Search and label filtering
- Admin screen for adding family members
- Persistent storage in `data/keepaarun.json`

## First Login

The first admin account is created automatically:

- Username: `aarun`
- Password: the value of `KEEPAARUN_ADMIN_PASSWORD`

If you do not set `KEEPAARUN_ADMIN_PASSWORD`, the temporary password is `change-me-now`.

## Run Locally

```bash
npm run dev
```

Open `http://localhost:3000`.

## Run On Synology NAS With Docker

1. Install Docker / Container Manager on Synology.
2. Copy this folder to a shared folder on the NAS.
3. Edit `docker-compose.yml`:
   - Change `KEEPAARUN_SECRET` to a long random value.
   - Change `KEEPAARUN_ADMIN_PASSWORD` to your first admin password.
   - Change the left side of the volume if you want notes stored somewhere else.
4. Start it:

```bash
docker compose up -d --build
```

Then open:

```text
http://your-nas-ip:3000
```

## Important

This is intended for a trusted home network. If you expose it to the internet, put it behind HTTPS and a reverse proxy, and use strong passwords.
