# Future add-ons

- **Fugue sequence CRDT** as an option next to RGA, plus a lab experiment that measures interleaving when two people
  type backwards at the same spot.
- **Rich text** (bold, links, headings as marks over ranges, Peritext-style) instead of Markdown source.
- **Garbage-collecting tombstones** once every known device has seen a delete (needs causal stability tracking).
- **Partial sync**: subscribe to some notebooks only; per-note sharing with separate keys.
- **Mobile companion** (Android) speaking the same protocol.
- **Relay server option** for devices on different networks (it would only ever see encrypted frames).
- **Attachments** (images, PDFs) stored by content hash and synced lazily.
- **Presence**: show where other devices' cursors are while both edit the same note.
- **Encrypted export/backup** of a whole workspace to a single file.
- **Per-device revocation**: rotate the workspace key and re-encrypt the log.
