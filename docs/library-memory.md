# Library Time Machine and Sleeve Notes

Available in Audarr 0.9.21 and later. These library features are also available in Library Only mode.

## Library Time Machine

Open **System → Library Time Machine**, or an album’s **Time Machine** tab.

New organization/rename operations, custom cover changes and artwork embedded into existing tracks are recorded. Renames include accompanying non-audio files moved by Organize. File paths and library links can be restored. Cover replacements and embedded-tag updates keep byte-exact original files, preserving the existing tags and audio when restored.

Choose **Review undo** to see the affected files. Audarr checks current content hashes, library links, configured roots, original filenames and snapshot integrity. The final button rechecks that plan. A changed file, occupied name or missing snapshot blocks the undo before it starts. If a later I/O failure interrupts undo, completed items stay recorded and the remaining items can be reviewed again; durable intents also recover interrupted file/DB commits.

Recording defaults to on with a **2 GB snapshot limit**. Change the limit or disable future recording on the System page. Renames need no audio copy; replacements consume the original file’s size. If a snapshot cannot be saved, that file is kept unchanged. Audarr does not silently discard old snapshots to make room. **Forget history** removes only that operation’s records and snapshots, never current music.

This records changes made from this update onward; it cannot undo earlier work, deleted songs, imports that replaced music, or changes made by other programs. It does not replace a music backup. Undo can be blocked by later Audarr changes too: undo the newer change first when appropriate.

Snapshots live in the persistent configuration volume at `TimeMachine/`. **Standard configuration ZIP backups exclude these potentially large audio copies.** Back up that directory separately to retain undo history after a disk failure. Snapshot originals remain until you explicitly forget their history, including after a successful undo.

## Sleeve Notes

Open any album and choose **Sleeve Notes**. Save personal notes, credits, pressing details or stories as plain text. Attach up to 16 JPEG/PNG/WebP images or PDF booklets per album, up to 8 MB per uploaded file. Images are normalized to JPEG, limited to 1600 pixels per side and stripped of uploaded metadata. Click an image to open it larger; PDFs download as their original files.

Unsaved notes must be saved or discarded before leaving the tab or closing the album. Concurrent edits are rejected rather than silently overwriting another window. Attachment changes use the saved note revision; uploads temporarily disable editing.

Notes and attachments stay under `SleeveNotes/` in the persistent configuration volume, outside your music folders. They are private to this instance and are not automatically shared with buddies. They are included in Audarr’s normal configuration backups and restored alongside its database. Total attachment storage is limited to 256 MB. Removing an attachment removes Audarr’s stored copy; your original uploaded file and music are kept.
