# Setting up Kobo sync

> Status: the sync endpoints are implemented and authenticate correctly, but have
> not been validated against a physical device. Treat this as a guide to the
> intended flow, and expect to file bugs. See `trove/kobo/router.py` for what is
> and is not finished.

## 1. Set your external URL

The Kobo is told where to fetch books from, so `TROVE_EXTERNAL_URL` must be the
address the device can actually reach — not `localhost`.

```
TROVE_EXTERNAL_URL=https://trove.example.com
```

Restart Trove after changing it.

## 2. Register the device in Trove

Settings → Kobo devices → Register device. Copy the sync URL immediately; it
contains the device's only credential and is not shown again.

It looks like: `https://trove.example.com/kobo/8f3c...`

## 3. Point the Kobo at Trove

Connect the Kobo by USB. On the device's storage, edit:

```
.kobo/Kobo/Kobo eReader.conf
```

Find the `[OneStoreServices]` section and change `api_endpoint`:

```ini
[OneStoreServices]
api_endpoint=https://trove.example.com/kobo/8f3c...
```

Save, eject cleanly, then sync on the device.

## Reverting

Set `api_endpoint` back to `https://storeapi.kobo.com` to restore normal store
behaviour.

## Notes and caveats

- **Only EPUB syncs.** Kobo does not accept PDF or CBZ over this API. Audiobooks
  are not part of the Kobo protocol at all.
- **KEPUB conversion is not wired up yet.** Until it is, progress syncs per book
  rather than per chapter. The `kepubify` binary is already in the image.
- **Trove does not proxy the Kobo store.** Endpoints Trove does not implement are
  not currently forwarded upstream, so store browsing and firmware updates may
  not work while pointed at Trove. `TROVE_KOBO_PROXY_UPSTREAM` exists for this
  and is not yet implemented.
- Revoking a device in Settings invalidates its URL immediately.
